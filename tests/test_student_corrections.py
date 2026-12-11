"""FIT/dev separation, real prefix reuse, action/observation integrity and handoff."""
from copy import deepcopy
from itertools import product
from pathlib import Path
from types import SimpleNamespace

import pytest

from harness_self_evo.artifacts import export_package, inspection_rows, verify_package
from harness_self_evo.contracts import (Candidate, SKELETONS, REVIEWS, CONTEXTS, STYLES,
    canonical, digest, file_sha, read, validate_contract, write)
from harness_self_evo.controller import Controller
from harness_self_evo.corrections import run_correction, validate_correction_trace
from harness_self_evo.demo import (diagnostics_fixture, failure_bank_fixture, feedback_fixture, model_fixture,
    prepare_repair_candidate, proposal_fixture, repair_contract_fixture, run_repair_demo)
from harness_self_evo.failure_states import build_bank, transcripts_to_fit_episodes, validate_bank


def reseal(bank):
    bank.pop("bank_sha256", None)
    bank["bank_sha256"] = digest(bank)
    return bank


@pytest.fixture
def setup():
    bank, episodes = failure_bank_fixture()
    return bank, episodes, repair_contract_fixture(bank)


def rebuild(bank, episodes):
    return build_bank(episodes, bank["tasks"], bank["collector"], records_sha256=digest(episodes), synthetic=True)


def verify_ok(*_):
    return {"status": "pass", "structural_pass": True, "scope": "synthetic_only"}


def correction(bank, contract, candidate=None, model=model_fixture, verifier=verify_ok, **kw):
    return run_correction(candidate or Candidate(), bank, bank["states"][0]["state_id"], {}, model, verifier, contract, **kw)


def test_bank_reuses_actual_next_request_and_keeps_checkpoint_frozen(setup):
    bank, episodes, c = setup
    assert validate_bank(bank, c) is bank
    state = bank["states"][0]
    assert state["student_messages"] == episodes[0]["attempts"][1]["messages"]
    assert state["used_calls"] == 1 and state["remaining_calls"] == 2
    assert state["used_output_tokens"] == 20 and state["remaining_output_tokens"] == 236
    assert bank["collector"]["checkpoint_sha256"] != c["initial_checkpoint_sha256"]
    assert bank["statistics"]["excluded_attempts"] == {"not_failed": 1}
    assert bank["source"]["reused_rollouts"] is True
    assert bank["source"]["inference_cost"]["gpu_hours"] is None


@pytest.mark.parametrize("mutation", ["dev_role", "sealed_id", "wrong_public", "private", "embedded_private",
    "credential", "code_hash", "wrong_executed_code", "history_rewritten", "feedback_missing", "invented_action",
    "conflicting_prefix", "unknown_field", "wrong_usage", "over_calls", "inconsistent_observation", "duplicate_episode"])
def test_bank_rejects_bad_provenance_and_rewritten_history(setup, mutation):
    bank, episodes, _ = setup
    e, a = episodes[0], episodes[0]["attempts"][0]
    if mutation == "dev_role": e["data_role"] = "search_development"
    elif mutation == "sealed_id": e["task_id"] = "ose:sealed-120"
    elif mutation == "wrong_public": e["public_input"] = {"description": "other task"}
    elif mutation == "private": a["observation"]["reference_answer"] = "hidden"
    elif mutation == "embedded_private": a["messages"][0]["content"] = canonical({"hidden_tests": [1]})
    elif mutation == "credential": a["messages"][0]["content"] = "sk-" + "X" * 24
    elif mutation == "code_hash": a["code_sha256"] = "f" * 64
    elif mutation == "wrong_executed_code": a["output_text"] = '{"code":"other code"}'
    elif mutation == "history_rewritten": a["next_messages"][0]["content"] = "fabricated system"
    elif mutation == "feedback_missing": a["next_messages"][-1]["content"] = "unrelated feedback"
    elif mutation == "invented_action": a["next_messages"].append({"role": "assistant", "content": "invented"})
    elif mutation == "conflicting_prefix": e["attempts"][1]["messages"] = deepcopy(a["next_messages"]) + [{"role": "user", "content": "new prompt"}]
    elif mutation == "unknown_field": a["reasoning_content"] = "private"
    elif mutation == "wrong_usage": a["output_tokens"] = 129
    elif mutation == "over_calls": e["attempts"] *= 2
    elif mutation == "inconsistent_observation": a["observation"]["structural_pass"] = True
    elif mutation == "duplicate_episode": episodes.append(deepcopy(e))
    with pytest.raises(ValueError):
        rebuild(bank, episodes)


@pytest.mark.parametrize("mutation", ["unknown_tokens", "not_executed", "final_no_prefix", "infrastructure", "already_success", "exhausted"])
def test_ineligible_source_is_not_turned_into_fake_training_state(setup, mutation):
    bank, episodes, _ = setup
    a = episodes[0]["attempts"][0]
    episodes[0]["attempts"] = [a]
    if mutation == "unknown_tokens": a["output_tokens"] = None
    elif mutation == "not_executed": a["code_source"] = "extracted"
    elif mutation == "final_no_prefix": a["next_messages"] = None
    elif mutation == "infrastructure": a["observation"].update(status="infrastructure_error", structural_pass=None)
    elif mutation == "already_success": a["observation"].update(status="pass", structural_pass=True)
    elif mutation == "exhausted": bank["collector"]["limits"]["calls"] = 1
    with pytest.raises(ValueError, match="No eligible"):
        rebuild(bank, episodes)


@pytest.mark.parametrize("key,value", [("student_model", "another model"), ("student_revision", "other revision"),
    ("runtime_sha256", "f" * 64), ("split_manifest_sha256", "f" * 64), ("tokenizer_sha256", "f" * 64),
    ("native_format", "raw_code"), ("limits", {"calls": 3, "per_call_tokens": 127, "task_tokens": 256})])
def test_frozen_bank_collector_cannot_drift(setup, key, value):
    bank, _, c = setup
    bank["collector"][key] = value
    reseal(bank)
    c["failure_bank_sha256"] = bank["bank_sha256"]
    with pytest.raises(ValueError):
        validate_bank(bank, c)


def test_no_numeric_id_only_binding_and_no_silent_prefix_truncation(setup):
    bank, episodes, c = setup
    for a in episodes[0]["attempts"]:
        a["messages"][1]["content"] = "Task number 1"
        if a["next_messages"]:
            a["next_messages"][1]["content"] = "Task number 1"
    with pytest.raises(ValueError, match="binding"):
        rebuild(bank, episodes)
    c["repair_policy"]["max_prefix_bytes"] = 10
    with pytest.raises(ValueError, match="prefix exceeds"):
        validate_bank(bank, c)


def test_chat_adapter_uses_observed_next_request_and_drops_private_reasoning(setup):
    bank, episodes, _ = setup
    e = episodes[0]
    messages = deepcopy(e["attempts"][1]["messages"]) + [{"role": "assistant", "content": e["attempts"][1]["output_text"], "reasoning_content": "PRIVATE_CHAIN"}]
    record = {k: v for k, v in e.items() if k != "attempts"}
    record.update(messages=messages, observations=[a["observation"] for a in e["attempts"]],
                  executed_codes=[a["code"] for a in e["attempts"]],
                  usage_by_turn=[{k: a[k] for k in ("input_tokens", "output_tokens", "finish_reason")} for a in e["attempts"]])
    result = transcripts_to_fit_episodes([record])
    assert "PRIVATE_CHAIN" not in canonical(result)
    assert rebuild(bank, result)["states"] == bank["states"]
    record["messages"][-1]["tool_calls"] = []
    with pytest.raises(ValueError, match="Unsupported"):
        transcripts_to_fit_episodes([record])


@pytest.mark.parametrize("skeleton,review,context,style", list(product(SKELETONS, REVIEWS, CONTEXTS, STYLES)))
def test_all_teacher_profiles_correct_the_same_state_with_one_student_target(setup, skeleton, review, context, style):
    bank, _, c = setup
    candidate = Candidate(skeleton, review, context, style)
    t = correction(bank, c, candidate)
    validate_correction_trace(t, bank, c)
    assert t["usage"]["model_calls"] == 4 and t["usage"]["verifier_calls"] <= 3
    rows = inspection_rows(t)
    assert len(rows) == 1 and rows[0]["stage"] == "F4" and rows[0]["role"] == "revise"
    assert rows[0]["messages"][:-1] == bank["states"][0]["student_messages"]
    assert rows[0]["private_teacher_context_excluded"] is True
    assert rows[0]["eligibility"] == "structurally_eligible"
    assert "collection_policy" not in canonical(rows[0]["messages"])


@pytest.mark.parametrize("fmt", ["json_code", "python_fence", "raw_code"])
def test_native_format_changes_envelope_and_preserves_actually_verified_code(setup, fmt):
    from harness_self_evo.diagnostics import extract_code
    bank, _, c = setup
    bank["collector"]["native_format"] = fmt
    reseal(bank)
    c["failure_bank_sha256"] = bank["bank_sha256"]
    c["repair_policy"]["native_format"] = fmt
    verified = []
    def verifier(tid, code):
        verified.append(code)
        return verify_ok()
    t = correction(bank, c, verifier=verifier)
    row = inspection_rows(t)[0]
    assert extract_code(row["messages"][-1]["content"]) == verified[-1]
    assert row["student_prefix_sha256"] == digest(bank["states"][0]["student_messages"])


def test_teacher_final_failure_cannot_use_an_earlier_success(setup):
    bank, _, c = setup
    calls = []
    def verifier(*_):
        calls.append(1)
        return {"status": "pass" if len(calls) == 1 else "fail", "structural_pass": len(calls) == 1, "scope": "fixture"}
    t = correction(bank, c, verifier=verifier)
    assert inspection_rows(t)[0]["eligibility"] == "code_rejected_or_unverified"
    assert t["terminal"]["final_pass"] is False


@pytest.mark.parametrize("result", [
    {"status": "pass", "structural_pass": True, "scope": "fixture", "task_acceptance": {"task_gate": {"status": "fail"}}},
    {"status": "pass", "structural_pass": True, "scope": "fixture", "task_acceptance": {"accepted": False}},
    {"status": "unverified", "structural_pass": True, "scope": "fixture"},
])
def test_bounded_quality_filters_are_applied_before_curation(setup, result):
    bank, _, c = setup
    t = correction(bank, c, verifier=lambda *_: result)
    assert inspection_rows(t)[0]["eligibility"] == "code_rejected_or_unverified"


def test_attempt_saved_before_transport_and_never_retried(setup):
    bank, _, c = setup
    snapshots, calls = [], []
    def failed(stage, request):
        calls.append(stage)
        raise TimeoutError("private details")
    t = correction(bank, c, model=failed, on_event=snapshots.append)
    assert snapshots[0]["events"][0]["status"] == "attempting"
    assert snapshots[0]["student_state"] == bank["states"][0]
    assert calls == ["P1"] and t["terminal"]["status"] == "ambiguous_execution"
    assert inspection_rows(t) == [] and "private details" not in canonical(t)
    validate_correction_trace(t, bank, c)


def test_final_teacher_output_cap_obeys_remaining_student_budget(setup):
    bank, episodes, _ = setup
    bank["collector"]["limits"]["task_tokens"] = 25
    episodes[0]["attempts"] = episodes[0]["attempts"][:1]
    bank = rebuild(bank, episodes)
    c = repair_contract_fixture(bank)
    c["student_eval_limits"]["task_tokens"] = 25
    t = correction(bank, c)
    final = next(e for e in t["events"] if e["id"] == "F4")
    assert final["request"]["max_tokens"] == 5
    assert t["terminal"]["status"] == "output_budget_exceeded"
    assert inspection_rows(t)[0]["eligibility"] == "code_rejected_or_unverified"


@pytest.mark.parametrize("mutation", ["old_observation", "student_prefix", "teacher_prompt", "fake_terminal", "wrong_bank", "wrong_code_receipt"])
def test_correction_export_rejects_spliced_actions_or_private_prefixes(setup, tmp_path, mutation):
    bank, _, c = setup
    t = correction(bank, c)
    if mutation == "old_observation": next(e for e in t["events"] if e["id"] == "V4")["code_sha256"] = "f" * 64
    elif mutation == "student_prefix": t["student_state"]["student_messages"][0]["content"] = "private harness"
    elif mutation == "teacher_prompt":
        event = next(e for e in t["events"] if e["id"] == "F4")
        event["request"]["messages"][0]["content"] = "another policy"
        event["request_sha256"] = digest(event["request"])
    elif mutation == "fake_terminal": t["terminal"]["final_pass"] = False
    elif mutation == "wrong_bank": t["failure_bank_sha256"] = "f" * 64
    elif mutation == "wrong_code_receipt": next(e for e in t["events"] if e["id"] == "V4")["content"]["code_sha256"] = "f" * 64
    with pytest.raises(ValueError):
        export_package([t], tmp_path / "bad", c, bank)


def test_packaging_requires_all_state_repeat_slots_even_if_rejected(setup, tmp_path):
    bank, _, c = setup
    c["fit_repeats"] = 2
    t0 = correction(bank, c)
    with pytest.raises(ValueError, match="slots"):
        export_package([t0], tmp_path / "missing", c, bank)
    t1 = correction(bank, c, repeat=1)
    manifest = export_package([t0, t1], tmp_path / "all", c, bank)
    assert manifest["collection_slots"] == 2 and manifest["unique_inspection_samples"] == 1
    assert manifest["collection_usage"]["model_calls"] == 8
    verify_package(tmp_path / "all", c)


def test_package_is_order_independent_for_multiple_states_and_repeats(setup, tmp_path):
    bank, episodes, _ = setup
    another = deepcopy(episodes[0])
    another["episode_id"] = "another-source-episode"
    bank = rebuild(bank, episodes + [another])
    c = repair_contract_fixture(bank)
    c["fit_repeats"] = 2
    traces = [run_correction(Candidate(), bank, s["state_id"], {}, model_fixture, verify_ok, c, repeat=r)
              for r in range(2) for s in reversed(bank["states"])]
    m = export_package(list(reversed(traces)), tmp_path / "many", c, bank)
    assert m["collection_slots"] == 4 and m["unique_inspection_samples"] == 1
    verify_package(tmp_path / "many", c)


def test_private_verifier_payload_is_not_exposed_to_teacher(setup):
    bank, _, c = setup
    def verifier(*_):
        return dict(verify_ok(), reference_answer="SECRET_REFERENCE")
    t = correction(bank, c, verifier=verifier)
    assert t["terminal"]["status"] == "infrastructure_error"
    assert "SECRET_REFERENCE" not in canonical(t) and inspection_rows(t) == []


def test_cli_does_not_launch_paid_collection_without_execute(capsys):
    from harness_self_evo.__main__ import main
    args = ["collect-corrections", "--contract", "absent.json", "--failure-bank", "absent-bank.json",
            "--catalog", "absent-catalog.json", "--candidate", "absent-candidate.json", "--image", "not-used",
            "--max-calls", "4", "--output", "not-created"]
    assert main(args) == 2 and "--execute" in capsys.readouterr().err


@pytest.fixture
def controller(setup, tmp_path):
    bank, _, contract = setup
    c = Controller(tmp_path / "search", contract)
    assert c.advance()["action"] == "attach_failure_bank"
    c.attach_failure_bank(bank)
    assert c.advance()["action"] == "collect_corrections_and_attach_package"
    prepare_repair_candidate(c, Candidate())
    yield c, bank
    c.close()


def curation_receipt(c):
    return {k: v for k, v in c._get("curation", Candidate().id).items() if k not in {"feasibility", "curation_sha256"}}


@pytest.mark.parametrize("mutation", ["wrong_bank", "private_context", "wrong_tokenizer", "missing_audit", "target_budget",
    "context_budget", "mask", "failed_assistant_target", "prefix_unmasked", "private_stage", "duplicate_sample", "invented_tokens", "dev_coverage", "unreviewed_process"])
def test_training_handoff_requires_real_student_token_mask_audit(controller, mutation):
    c, _ = controller
    r = deepcopy(curation_receipt(c))
    if mutation == "wrong_bank": r["failure_bank_sha256"] = "f" * 64
    elif mutation == "private_context": r["private_teacher_context_excluded"] = False
    elif mutation == "wrong_tokenizer": r["tokenizer_sha256"] = "f" * 64
    elif mutation == "missing_audit": r.pop("sample_token_counts")
    elif mutation == "target_budget": r["sample_token_counts"][0]["target_tokens"] = 129
    elif mutation == "context_budget": r["sample_token_counts"][0]["prefix_tokens"] = 4096
    elif mutation == "mask": r["sample_token_counts"][0]["assistant_target_only"] = False
    elif mutation == "failed_assistant_target": r["sample_token_counts"][0]["target_message_index"] = 2
    elif mutation == "prefix_unmasked": r["sample_token_counts"][0]["prefix_masked"] = False
    elif mutation == "private_stage": r["sample_token_counts"][0]["sample_id"] = digest("P1 private plan")
    elif mutation == "duplicate_sample": r["sample_token_counts"] *= 2
    elif mutation == "invented_tokens": r["unique_supervised_tokens"] += 1
    elif mutation == "dev_coverage": r["coverage"] = ["ose:demo-0"]
    elif mutation == "unreviewed_process": r["supervised_tokens_by_role"] = {"review": r["unique_supervised_tokens"]}
    with pytest.raises(ValueError):
        c.import_curation(r)


def test_correction_handoff_links_to_existing_teach_aware_without_extra_training(controller):
    c, bank = controller
    q = c.request_training(Candidate().id)
    assert q["failure_bank_sha256"] == bank["bank_sha256"] and q["collection_mode"] == "student_repair"
    assert q["initial_checkpoint_sha256"] == c.contract["initial_checkpoint_sha256"]
    r = feedback_fixture(q, 2)
    c.import_feedback(r)
    assert c.advance()["action"] == "await_student_diagnostics"
    c.import_diagnostics(diagnostics_fixture(q, r))
    assert c.advance()["action"] == "propose"
    slot = c.reserve_slot()
    context = c.proposer_context(slot["slot"])
    assert context["student_evidence"] and context["fit_evidence"]
    assert context["collection_contract"]["target_policy"] == "final_correction_only"
    result = c.finish_slot(slot["slot"], proposal_fixture(context))
    assert result["status"] in {"validated", "review_pending"}
    assert c.status()["requests"] == 1


def test_bank_is_immutable_and_dev_diagnostics_cannot_replace_it(controller):
    c, bank = controller
    wrong = deepcopy(bank)
    wrong["collector"]["checkpoint_sha256"] = "f" * 64
    reseal(wrong)
    with pytest.raises(ValueError, match="bank"):
        c.attach_failure_bank(wrong)
    write(c.folder / "failure-bank.json", wrong)
    with pytest.raises(ValueError):
        c.advance()


def test_zero_selected_corrections_are_recorded_infeasible_without_sft(controller):
    c, _ = controller
    r = deepcopy(curation_receipt(c))
    r.update(unique_supervised_tokens=0, supervised_tokens_by_role={"revise": 0}, coverage=[], sample_token_counts=[],
             dataset_sha256=digest([]), dataset_uri="fixture://empty-curated-dataset")
    with c.db:
        c.db.execute("DELETE FROM records WHERE kind='curation'")
    assert c.import_curation(r)["feasibility"] == "infeasible"
    assert c.advance()["action"] == "infeasible"
    with pytest.raises(ValueError, match="feasible"):
        c.request_training(Candidate().id)
    assert c.status()["requests"] == 0


def test_verified_package_detects_even_rehashed_private_inspection(controller):
    c, _ = controller
    folder = Path(c._get("package", Candidate().id)["path"])
    manifest = read(folder / "package.json")
    from harness_self_evo.contracts import loads
    row = loads((folder / "inspection.jsonl").read_text(encoding="utf-8").splitlines()[0])
    row["messages"][0]["content"] = "TEACHER PRIVATE CONTEXT"
    (folder / "inspection.jsonl").write_text(canonical(row) + "\n", encoding="utf-8")
    manifest["files"]["inspection.jsonl"] = file_sha(folder / "inspection.jsonl")
    manifest.pop("package_sha256")
    manifest["package_sha256"] = digest(manifest)
    write(folder / "package.json", manifest)
    with pytest.raises(ValueError, match="inspection"):
        verify_package(folder, c.contract)


def test_cli_builds_bank_offline_and_refuses_development_source(setup, tmp_path, capsys):
    from harness_self_evo.__main__ import main
    bank, episodes, _ = setup
    records, tasks, collector, out = [tmp_path / name for name in ("records.json", "fit.json", "collector.json", "bank.json")]
    write(records, {"data_role": "fit", "episodes": episodes})
    write(tasks, {"data_role": "fit", "tasks": bank["tasks"]})
    write(collector, bank["collector"])
    args = ["build-failure-bank", "--records", str(records), "--tasks", str(tasks), "--collector", str(collector), "--output", str(out), "--synthetic"]
    assert main(args) == 0
    assert read(out)["states"] == bank["states"]
    assert '"model_calls": 0' in capsys.readouterr().out
    records2 = tmp_path / "dev.json"
    write(records2, {"data_role": "search_development", "episodes": episodes})
    args[args.index(str(records))] = str(records2)
    args[args.index(str(out))] = str(tmp_path / "rejected.json")
    assert main(args) == 2 and not (tmp_path / "rejected.json").exists()


def test_live_correction_preflight_uses_existing_backends_with_bounded_calls(setup, tmp_path, monkeypatch):
    from harness_self_evo.__main__ import collect_corrections
    bank, _, c = setup
    bank["synthetic"] = False
    reseal(bank)
    c.update(synthetic=False, failure_bank_sha256=bank["bank_sha256"], student_model="actual-fixture-model", student_revision="actual-fixture-revision")
    bank["collector"].update(student_model=c["student_model"], student_revision=c["student_revision"])
    reseal(bank)
    c["failure_bank_sha256"] = bank["bank_sha256"]
    paths = {k: tmp_path / (k + ".json") for k in ("contract", "failure_bank", "catalog", "candidate")}
    for key, value in (("contract", c), ("failure_bank", bank), ("catalog", {}), ("candidate", Candidate().to_dict())):
        write(paths[key], value)
    class Model:
        def __init__(self, output, **kwargs):
            assert kwargs["max_calls"] == 4
            self.calls, self.remaining = 0, kwargs["total_output_tokens"]
        def __call__(self, stage, request):
            self.calls += 1
            self.remaining -= 10
            return dict(model_fixture(stage, request), served_model="deepseek-flash")
    class Verifier:
        def __init__(self, output, image): self.image = image
        def __call__(self, tid, code): return dict(verify_ok(), image=self.image)
    monkeypatch.setattr("harness_self_evo.backends.DeepSeek", Model)
    monkeypatch.setattr("harness_self_evo.backends.DockerVerifier", Verifier)
    a = SimpleNamespace(**{k: str(v) for k, v in paths.items()}, execute=True, max_calls=4,
                        image=c["verifier_image"], output=str(tmp_path / "live-mock"), key_env="NO_KEY_USED", credential_file=None)
    result = collect_corrections(a)
    assert result["status"] == "completed" and result["api_calls"] == 4
    assert result["student_inference_calls"] == result["training_runs"] == 0
    traces = [read(path) for path in (Path(a.output) / "traces").glob("*.json")]
    export_package(traces, tmp_path / "mock-package", c, bank)


def test_repair_demo_is_explicitly_synthetic_and_old_runs_need_frozen_source(tmp_path, setup):
    result = run_repair_demo(tmp_path / "demo")
    assert result["synthetic"] is True and result["api_calls"] == result["training_runs"] == 0
    assert result["promotion"]["status"] == "promoted"
    _, _, c = setup
    c["version"] = "pcb-self-evo-1.2"
    with pytest.raises(ValueError, match="version"):
        validate_contract(c)


@pytest.mark.parametrize("feedback_mode", ["student_aware", "blind"])
def test_three_round_repair_search_keeps_common_bank_and_feedback_permissions(setup, tmp_path, feedback_mode):
    bank, _, contract = setup
    contract["feedback_mode"] = feedback_mode
    c = Controller(tmp_path / "repair-loop", contract)
    try:
        for _ in range(160):
            action = c.advance()
            kind = action["action"]
            if kind == "search_complete_freeze_finalists":
                break
            if kind == "attach_failure_bank":
                c.attach_failure_bank(bank)
            elif kind == "collect_corrections_and_attach_package":
                assert action["failure_bank_sha256"] == bank["bank_sha256"]
                prepare_repair_candidate(c, Candidate.from_dict(c._get("candidate", action["candidate_id"])["genome"]))
            elif kind == "await_student_feedback":
                q = action["request"]
                assert q["failure_bank_sha256"] == bank["bank_sha256"]
                passed = 2 if q["candidate_id"] == Candidate().id else 2 + int(q["candidate_id"][:2], 16) % 4
                c.import_feedback(feedback_fixture(q, passed))
            elif kind == "await_student_diagnostics":
                assert feedback_mode == "student_aware"
                q = c._get("request", action["request_id"])
                c.import_diagnostics(diagnostics_fixture(q, c._get("feedback", q["request_id"])))
            elif kind == "propose":
                slot = c.reserve_slot()
                context = c.proposer_context(slot["slot"])
                assert context["collection_contract"]["failure_bank_sha256"] == bank["bank_sha256"]
                assert bool(context["student_evidence"]) is (feedback_mode == "student_aware")
                assert c.finish_slot(slot["slot"], proposal_fixture(context))["status"] in {"validated", "duplicate"}
            else:
                pytest.fail("Unexpected repair-loop action " + str(action))
        else:
            pytest.fail("Repair search stalled")
        assert len(c.status()["slots"]) == 9 and not c.status()["pending_requests"]
        assert c.failure_bank() == bank
        assert bool(c.status()["diagnostic_bundles"]) is (feedback_mode == "student_aware")
    finally:
        c.close()
