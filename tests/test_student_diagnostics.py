"""Student-aware proposals: identity, public-data boundary, reuse, and causality metadata."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from harness_self_evo.backends import proposal_request, propose
from harness_self_evo.contracts import Candidate, PROPOSER_INPUT_BYTES, canonical, digest, read, validate_contract, write
from harness_self_evo.controller import Controller
from harness_self_evo.demo import (diagnostics_fixture, example_contract, feedback_fixture,
                                  prepare_candidate, proposal_fixture, search_tasks)
from harness_self_evo.diagnostics import (make_bundle, profile, seal_bundle, task_hash,
                                        transcripts_to_episodes, validate_bundle)


@pytest.fixture
def aware(tmp_path):
    c = Controller(tmp_path / "aware", example_contract())
    prepare_candidate(c, Candidate())
    q = c.request_training(Candidate().id)
    r = feedback_fixture(q, 2)
    c.import_feedback(r)
    yield c, q, r, diagnostics_fixture(q, r)
    c.close()


def test_aware_is_default_and_waits_without_retraining(aware):
    c, q, r, d = aware
    assert c.contract["feedback_mode"] == "student_aware"
    a = c.advance()
    assert a["action"] == "await_student_diagnostics" and a["request_id"] == q["request_id"]
    assert c.status()["slots"] == [] and c.status()["requests"] == 1
    with pytest.raises(ValueError, match="pending actions"):
        c.reserve_slot()
    c.import_diagnostics(d)
    assert c.advance()["action"] == "propose"
    assert c.status()["requests"] == 1


@pytest.mark.parametrize("key,value", [
    ("candidate_id", "bad"), ("request_id", "bad"), ("request_sha256", "f" * 64),
    ("checkpoint_sha256", "f" * 64), ("seed", 99), ("tier", "short"),
    ("supervised_tokens", 100), ("eval_contract_sha256", "f" * 64),
    ("split_manifest_sha256", "f" * 64), ("contract_sha256", "f" * 64),
    ("package_sha256", "f" * 64), ("synthetic", False), ("data_role", "test"),
    ("public_only", False), ("version", "pcb-self-evo-1.1"),
])
def test_wrong_diagnostic_identity_rejected(aware, key, value):
    c, _, _, d = aware
    d[key] = value
    with pytest.raises(ValueError):
        c.import_diagnostics(seal_bundle(d))
    assert c.status()["diagnostic_bundles"] == 0


@pytest.mark.parametrize("mutation", ["test_id", "duplicate_id", "public_drift", "family_drift", "code_hash", "prefix",
    "budget", "too_many_calls", "endpoint", "private_field", "reference_field", "credential_text", "raw_metadata",
    "unknown_header", "unknown_scope_result", "source_not_reused", "unknown_token_count", "infrastructure_zero"])
def test_malformed_or_private_diagnostic_rejected(aware, mutation):
    c, _, _, d = aware
    e = d["episodes"][-1]
    a = e["attempts"][0]
    if mutation == "test_id": e["task_id"] = "ose:sealed-120"
    elif mutation == "duplicate_id": e["task_id"] = d["episodes"][0]["task_id"]
    elif mutation == "public_drift": e["public_input"] = {"Task": "Another circuit"}
    elif mutation == "family_drift": e["family"] = "another-family"
    elif mutation == "code_hash": a["code_sha256"] = "f" * 64
    elif mutation == "prefix": a["messages"] = []
    elif mutation == "budget": a["output_tokens"] = 129
    elif mutation == "too_many_calls": e["attempts"] *= 3
    elif mutation == "endpoint":
        e["attempts"][-1]["observation"].update(status="pass", structural_pass=True)
    elif mutation == "private_field": a["messages"][0]["authorization"] = "redacted"
    elif mutation == "reference_field": e["public_input"]["ground_truth"] = "must not be exposed"
    elif mutation == "credential_text": a["output_text"] = "sk-" + "x" * 30
    elif mutation == "raw_metadata": a["reasoning_content"] = "private supplier trace"
    elif mutation == "unknown_header": d["test_results"] = []
    elif mutation == "unknown_scope_result": a["observation"]["reference_answer"] = "hidden"
    elif mutation == "source_not_reused": d["source"]["reused_evaluation"] = False
    elif mutation == "unknown_token_count": a["output_tokens"] = -1
    elif mutation == "infrastructure_zero": a["observation"].update(status="infrastructure_error", structural_pass=False)
    with pytest.raises(ValueError):
        c.import_diagnostics(seal_bundle(d))


def test_completed_feedback_is_required(aware):
    c, q, r, d = aware
    with c.db:
        c._put("feedback", q["request_id"], dict(r, status="incomplete"))
    with pytest.raises(ValueError, match="completed"):
        c.import_diagnostics(d)


def test_duplicate_and_evidence_drift_are_not_silently_replaced(aware):
    c, q, _, d = aware
    assert not c.import_diagnostics(d)["duplicate"]
    assert c.import_diagnostics(d)["duplicate"]
    changed = deepcopy(d)
    changed["episodes"][-1]["attempts"][0]["observation"]["public_feedback"] = "Changed observation"
    with pytest.raises(ValueError, match="Conflicting"):
        c.import_diagnostics(seal_bundle(changed))
    stored = c.folder / "diagnostics" / (q["request_id"] + ".json")
    write(stored, changed)
    with pytest.raises(ValueError, match="checksum|drift"):
        c.student_report(Candidate().id)


def test_profile_proposes_directions_without_claiming_causes(aware):
    c, _, _, d = aware
    c.import_diagnostics(d)
    report = c.student_report(Candidate().id)
    p = next(p for p in report["patterns"] if p["category"] == "unchanged_after_feedback")
    assert p["support_tasks"] == 6 and p["support_families"] == 2
    assert p["causal_status"] == "hypothesis_required"
    assert "notes.revise" in p["candidate_scopes"]
    assert report["tier"] == "full" and report["failed_tasks"] == 6


def test_paired_parent_regressions_are_identified(aware):
    c, _, r, d = aware
    comparison = deepcopy(r)
    comparison["outcomes"] = [{**o, "final_pass": True} for o in r["outcomes"]]
    report = profile(d, r, comparison)
    assert next(p for p in report["patterns"] if p["category"] == "new_regression")["support_tasks"] == 6


def test_blind_cannot_read_student_case_even_when_imported(tmp_path, monkeypatch):
    c = Controller(tmp_path / "blind", example_contract(feedback_mode="blind"))
    try:
        prepare_candidate(c, Candidate())
        q = c.request_training(Candidate().id)
        r = feedback_fixture(q, 2)
        c.import_feedback(r)
        d = diagnostics_fixture(q, r)
        d["episodes"][-1]["attempts"][0]["observation"]["public_feedback"] = "UNIQUE_STUDENT_SECRET_CASE"
        c.import_diagnostics(seal_bundle(d))
        monkeypatch.setattr(c, "student_report", lambda *a, **k: pytest.fail("Blind proposer read student diagnostics"))
        assert c.advance()["action"] == "propose"
        slot = c.reserve_slot()
        ctx = c.proposer_context(slot["slot"])
        req = proposal_request(ctx)
        assert not ctx["student_evidence"] and not ctx["failure_patterns"] and ctx["supervision_composition"] is None
        assert "UNIQUE_STUDENT_SECRET_CASE" not in canonical(req)
        assert req["max_tokens"] == 2048
        assert c.finish_slot(slot["slot"], proposal_fixture(ctx))["status"] in {"validated", "duplicate"}
    finally:
        c.close()


def test_aware_prompt_and_hypothesis_are_grounded_in_exposed_evidence(aware):
    c, _, _, d = aware
    c.import_diagnostics(d)
    slot = c.reserve_slot()
    ctx = c.proposer_context(slot["slot"])
    request = proposal_request(ctx)
    assert len(canonical(request).encode()) <= PROPOSER_INPUT_BYTES
    assert ctx["student_evidence"] and ctx["failure_patterns"]
    assert any(r["final_pass"] for r in ctx["student_evidence"])  # success controls
    assert all(r["tier"] == "full" for r in ctx["student_evidence"])
    generated = propose(ctx, lambda stage, request: {"content": canonical(proposal_fixture(ctx)), "output_tokens": 100})
    result = c.finish_slot(slot["slot"], generated)
    assert result["status"] in {"validated", "duplicate"}
    assert result["proposal"]["competing_explanations"]
    assert c.status()["evidence_exposures"][0]["student_evidence_ids"]


@pytest.mark.parametrize("bad", ["no_student", "unknown_ref", "wrong_pattern", "no_alternatives", "no_prediction", "no_validation", "budget_override"])
def test_unsupported_hypotheses_consume_slot_without_registering(aware, bad):
    c, _, _, d = aware
    c.import_diagnostics(d)
    slot = c.reserve_slot()
    ctx = c.proposer_context(slot["slot"])
    p = proposal_fixture(ctx)
    if bad == "no_student": p["evidence_ids"] = [ctx["fit_evidence"][0]["evidence_id"]]
    elif bad == "unknown_ref": p["evidence_ids"] = ["student:not-exposed"]
    elif bad == "wrong_pattern": p["failure_pattern"] = "invented_behavior"
    elif bad == "no_alternatives": p["competing_explanations"] = []
    elif bad == "no_prediction": p.pop("predicted_effect")
    elif bad == "no_validation": p.pop("validation_plan")
    elif bad == "budget_override": p["budget_tokens"] = 999999
    before = c.status()["candidates"]
    assert c.finish_slot(slot["slot"], p)["status"] == "invalid_or_abstain"
    assert c.status()["candidates"] == before and len(c.status()["slots"]) == 1


def test_no_failures_abstains_instead_of_inventing_a_cause(aware):
    c, q, _, _ = aware
    r = feedback_fixture(q, 8)
    with c.db:
        c._put("feedback", q["request_id"], r)
    c.import_diagnostics(diagnostics_fixture(q, r))
    slot = c.reserve_slot()
    p = proposal_fixture(c.proposer_context(slot["slot"]))
    assert p["abstain"]
    assert c.finish_slot(slot["slot"], p)["status"] == "invalid_or_abstain"


def chat_records(bundle):
    records = []
    for e in bundle["episodes"]:
        last = e["attempts"][-1]
        messages = deepcopy(last["messages"]) + [{"role": "assistant", "content": last["output_text"],
                    "reasoning_content": "PRIVATE_SUPPLIER_TRACE"},
                    {"role": "tool", "content": last["observation"]["public_feedback"]}]
        records.append({"task_id": e["task_id"], "split": "validation", "messages": messages})
    return records


def test_transcripts_are_reused_without_fabricating_missing_usage(aware):
    c, q, r, d = aware
    records = chat_records(d)
    episodes = transcripts_to_episodes(records, search_tasks(), r)
    rebuilt = make_bundle(q, r, episodes, records_sha256=digest(records), source_format="chat_transcript_v1")
    validate_bundle(rebuilt, q, r, c.contract)
    assert episodes[-1]["attempts"][0]["input_tokens"] is None
    assert episodes[-1]["attempts"][0]["output_tokens"] is None
    assert episodes[-1]["attempts"][0]["messages"] == d["episodes"][-1]["attempts"][0]["messages"]
    assert "PRIVATE_SUPPLIER_TRACE" not in canonical(rebuilt)
    assert episodes[-1]["attempts"][0]["observation"]["scope"] == "reported_structural_endpoint"


@pytest.mark.parametrize("bad", ["test", "sealed_id", "different_public"])
def test_transcript_adapter_rejects_sealed_and_mismatched_records(aware, bad):
    _, _, r, d = aware
    records = chat_records(d)
    if bad == "test": records[0]["split"] = "test"
    elif bad == "sealed_id": records[0]["task_id"] = "ose:held-out-secret"
    else: records[0]["public_input"] = "Wrong task"
    with pytest.raises(ValueError):
        transcripts_to_episodes(records, search_tasks(), r)


def test_convert_import_diagnose_and_propose_cli_reuse(aware, tmp_path, capsys):
    from harness_self_evo.__main__ import main
    c, q, r, d = aware
    for name, value in (("contract", c.contract), ("request", q), ("feedback", r), ("tasks", search_tasks()), ("records", chat_records(d))):
        write(tmp_path / (name + ".json"), value)
    out = tmp_path / "diagnostics.json"
    assert main(["convert-diagnostics", "--contract", str(tmp_path / "contract.json"), "--request", str(tmp_path / "request.json"),
                 "--feedback", str(tmp_path / "feedback.json"), "--records", str(tmp_path / "records.json"), "--format", "chat",
                 "--tasks", str(tmp_path / "tasks.json"), "--output", str(out)]) == 0
    assert json.loads(capsys.readouterr().out)["model_calls"] == 0
    run = c.folder
    c.close()
    assert main(["import-diagnostics", "--run", str(run), "--input", str(out)]) == 0
    capsys.readouterr()
    assert main(["diagnose", "--run", str(run), "--candidate", Candidate().id, "--output", str(tmp_path / "report.json")]) == 0
    assert "rows" not in json.loads(capsys.readouterr().out)
    assert main(["propose-packet", "--run", str(run)]) == 0
    packet = json.loads(capsys.readouterr().out)
    write(tmp_path / "proposal.json", proposal_fixture(packet["context"]))
    assert main(["submit-proposal", "--run", str(run), "--slot", str(packet["slot"]["slot"]), "--input", str(tmp_path / "proposal.json")]) == 0
    assert json.loads(capsys.readouterr().out)["status"] in {"validated", "duplicate"}


def test_public_task_hashes_and_feedback_mode_are_frozen():
    c = example_contract()
    assert validate_contract(c)["feedback_mode"] == "student_aware"
    for key in ("search_task_sha256", "feedback_mode", "student_eval_limits", "development_feedback"):
        broken = deepcopy(c)
        broken.pop(key)
        with pytest.raises(ValueError):
            validate_contract(broken)
    with pytest.raises(ValueError):
        validate_contract(dict(c, objective="solve"))
    assert validate_contract(dict(c, objective="solve", feedback_mode="blind"))


def test_teach_aware_three_round_feedback_loop(tmp_path):
    c = Controller(tmp_path / "loop", example_contract())
    saw_diagnostic_wait = False
    try:
        for _ in range(160):
            action = c.advance()
            if action["action"] == "search_complete_freeze_finalists":
                break
            if action["action"] == "collect_fit_and_attach_package":
                prepare_candidate(c, Candidate.from_dict(c._get("candidate", action["candidate_id"])["genome"]))
            elif action["action"] == "await_student_feedback":
                q = action["request"]
                n = 2 if q["candidate_id"] == Candidate().id else 2 + int(q["candidate_id"][:2], 16) % 4
                c.import_feedback(feedback_fixture(q, n))
            elif action["action"] == "await_student_diagnostics":
                saw_diagnostic_wait = True
                q = c._get("request", action["request_id"])
                c.import_diagnostics(diagnostics_fixture(q, c._get("feedback", q["request_id"])))
            elif action["action"] == "propose":
                slot = c.reserve_slot()
                result = c.finish_slot(slot["slot"], proposal_fixture(c.proposer_context(slot["slot"])))
                assert result["status"] in {"validated", "duplicate"}
            else:
                pytest.fail("Unexpected aware-loop action " + str(action))
        else:
            pytest.fail("Aware search stalled")
        assert saw_diagnostic_wait and len(c.status()["slots"]) == 9
        assert all(e["student_evidence_ids"] for e in c.status()["evidence_exposures"])
        assert not c.status()["pending_requests"]
    finally:
        c.close()


def test_short_diagnostics_never_substitute_for_full_parent(tmp_path):
    c = Controller(tmp_path / "tiers", dict(example_contract(), fidelity="calibrate"))
    try:
        prepare_candidate(c, Candidate())
        q = c.request_training(Candidate().id, "short")
        r = feedback_fixture(q, 2)
        c.import_feedback(r)
        c.import_diagnostics(diagnostics_fixture(q, r))
        full = c.request_training(Candidate().id)
        final = feedback_fixture(full, 2)
        c.import_feedback(final)
        assert c.advance()["request_id"] == full["request_id"]
        c.import_diagnostics(diagnostics_fixture(full, final))
        slot = c.reserve_slot()
        ctx = c.proposer_context(slot["slot"])
        assert all(x["tier"] == "full" and x["supervised_tokens"] == 800 for x in ctx["student_evidence"])
    finally:
        c.close()


def test_unexposed_student_case_cannot_be_cited(aware):
    c, q, _, _ = aware
    r = feedback_fixture(q, 0)
    with c.db:
        c._put("feedback", q["request_id"], r)
    c.import_diagnostics(diagnostics_fixture(q, r))
    slot = c.reserve_slot()
    ctx = c.proposer_context(slot["slot"])
    all_ids = {x["evidence_id"] for x in c.student_report(Candidate().id)["rows"]}
    shown = {x["evidence_id"] for x in ctx["student_evidence"]}
    assert all_ids - shown
    p = proposal_fixture(ctx)
    p["evidence_ids"] = [next(iter(all_ids - shown))]
    assert c.finish_slot(slot["slot"], p)["status"] == "invalid_or_abstain"


def test_multibyte_evidence_is_explicitly_elided_under_common_budget(aware):
    c, _, _, d = aware
    for e in d["episodes"]:
        for a in e["attempts"]:
            a["observation"]["public_feedback"] += "中文反馈" * 10000
            a["messages"][0]["content"] += "公开上下文" * 10000
    c.import_diagnostics(seal_bundle(d))
    slot = c.reserve_slot()
    ctx = c.proposer_context(slot["slot"])
    assert len(canonical(proposal_request(ctx)).encode()) <= PROPOSER_INPUT_BYTES
    assert any(a["input_excerpt"]["elided"] for r in ctx["student_evidence"] for a in r["attempts"])
    assert all(p["exposed_support_tasks"] == len(p["evidence_ids"]) for p in ctx["failure_patterns"])


def test_parent_measurements_with_different_budget_are_not_paired(aware):
    _, _, r, d = aware
    with pytest.raises(ValueError, match="Incomparable"):
        profile(d, r, dict(r, supervised_tokens=100))


def test_normalized_jsonl_conversion_is_offline(aware, tmp_path, monkeypatch, capsys):
    from harness_self_evo.__main__ import main
    from harness_self_evo.contracts import file_sha
    c, q, r, d = aware
    monkeypatch.setattr("urllib.request.build_opener", lambda *_: pytest.fail("Conversion must not use a network/model"))
    for name, obj in (("contract", c.contract), ("request", q), ("feedback", r)):
        write(tmp_path / (name + ".json"), obj)
    records = tmp_path / "episodes.jsonl"
    records.write_text("".join(canonical(e) + "\n" for e in d["episodes"]), encoding="utf-8")
    out = tmp_path / "bundle.json"
    assert main(["convert-diagnostics", "--contract", str(tmp_path / "contract.json"), "--request", str(tmp_path / "request.json"),
                 "--feedback", str(tmp_path / "feedback.json"), "--records", str(records), "--output", str(out)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["model_calls"] == result["training_runs"] == 0
    assert read(out)["source"]["records_sha256"] == file_sha(records)


def test_live_proposal_cli_uses_aware_packet_and_shared_caps_without_real_api(aware, tmp_path, monkeypatch, capsys):
    from harness_self_evo.__main__ import main
    c, _, _, d = aware
    c.import_diagnostics(d)
    run = c.folder
    c.close()
    calls = []
    class FixtureModel:
        def __call__(self, stage, request):
            calls.append(request)
            ctx = json.loads(request["messages"][1]["content"])["frozen_context"]
            assert ctx["feedback_mode"] == "student_aware" and ctx["student_evidence"]
            return {"content": canonical(proposal_fixture(ctx)), "output_tokens": 50}
    monkeypatch.setattr("harness_self_evo.backends.DeepSeek", lambda *args, **kwargs: FixtureModel())
    out = tmp_path / "live-interface-fixture"
    assert main(["propose-live", "--run", str(run), "--output", str(out), "--execute"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] in {"validated", "duplicate"}
    assert len(calls) == 1 and calls[0]["max_tokens"] == 2048
    assert read(out / "context.json")["student_evidence"]
    assert read(out / "protocol.json")["feedback_mode"] == "student_aware"


def test_frozen_runtime_snapshots_are_caught_outside_default_run_directory(tmp_path):
    import importlib.util
    module_path = Path(__file__).parents[1] / "scripts/audit_self_evo_git.py"
    spec = importlib.util.spec_from_file_location("aware_git_audit", module_path)
    audit_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit_module)
    run = tmp_path / "custom-run"
    run.mkdir()
    write(run / "frozen-contract.json", {"version": "fixture"})
    assert audit_module.runtime_path("custom-run/source/harness_self_evo/controller.py", repo=tmp_path)
    assert not audit_module.runtime_path("harness_self_evo/controller.py", repo=tmp_path)
    assert audit_module.runtime_path("custom/diagnostics/evidence.py")


@pytest.mark.parametrize("key", ["executed_codes", "observations", "usage_by_turn"])
def test_transcript_turn_metadata_must_be_explicit_lists(aware, key):
    _, _, r, d = aware
    records = chat_records(d)
    records[0][key] = "not-a-turn-list"
    with pytest.raises(ValueError, match="source metadata"):
        transcripts_to_episodes(records, search_tasks(), r)


@pytest.mark.parametrize("conflict", [False, True])
def test_diagnostic_commit_recovery_never_overwrites_different_evidence(aware, conflict):
    c, q, _, d = aware
    path = c.folder / "diagnostics" / (q["request_id"] + ".json")
    write(path, d)  # Simulate process interruption after file write, before SQLite commit.
    other = deepcopy(d)
    if conflict:
        other["episodes"][-1]["attempts"][0]["observation"]["public_feedback"] = "Different public observation"
        with pytest.raises(ValueError, match="Uncommitted"):
            c.import_diagnostics(seal_bundle(other))
        assert read(path) == d
    else:
        assert c.import_diagnostics(other)["accepted"]


def test_unknown_contract_extensions_cannot_smuggle_test_data():
    with pytest.raises(ValueError, match="Unexpected search contract"):
        validate_contract(dict(example_contract(), sealed_test_results={"hidden": True}))


def test_private_json_embedded_in_tool_text_is_not_exposed(aware):
    c, _, _, d = aware
    d["episodes"][-1]["attempts"][0]["observation"]["public_feedback"] = canonical({"test_results": ["sealed"]})
    with pytest.raises(ValueError, match="Private/reference"):
        c.import_diagnostics(seal_bundle(d))


def test_transcript_id_alone_cannot_relabel_a_different_task(aware):
    _, _, r, d = aware
    records = chat_records(d)
    records[0]["messages"][1]["content"] = canonical({"Task": "A different private task with reused numeric ID"})
    with pytest.raises(ValueError, match="task binding"):
        transcripts_to_episodes(records, search_tasks(), r)


def test_text_adapter_does_not_silently_drop_native_tool_fields(aware):
    _, _, r, d = aware
    records = chat_records(d)
    records[0]["messages"][-1]["tool_call_id"] = "native-tool-call"
    with pytest.raises(ValueError, match="native tool-call"):
        transcripts_to_episodes(records, search_tasks(), r)
