from copy import deepcopy
from itertools import product
import json

import pytest

from harness_self_evo.artifacts import export_package, inspection_rows, verify_package
from harness_self_evo.contracts import Candidate, SKELETONS, REVIEWS, CONTEXTS, STYLES, digest, read, write
from harness_self_evo.controller import Controller
from harness_self_evo.demo import example_contract, feedback_fixture, model_fixture, prepare_candidate, proposal_fixture, run_demo
from harness_self_evo.workflow import code_from, run_episode


@pytest.mark.parametrize("skeleton,review,context,style", list(product(SKELETONS, REVIEWS, CONTEXTS, STYLES)))
def test_all_profiles_visibility_endpoint(skeleton, review, context, style):
    c = Candidate(skeleton, review, context, style)
    t = run_episode(c, {"task_id": "pcbb:demo", "public": {"Task": "public"}}, {}, model_fixture,
                    lambda *_: {"status": "pass", "structural_pass": True, "scope": "synthetic_only"}, synthetic=True)
    assert t["usage"]["model_calls"] == 4
    assert t["usage"]["verifier_calls"] <= 3
    assert t["terminal"]["final_stage"] == "F4"
    seen = set()
    for e in t["events"]:
        assert set(e["parents"]) <= seen
        if skeleton == "independent_candidates" and e["id"] == "G2":
            assert e["parents"] == []
            assert not any("provided_artifacts" in m["content"] for m in e["request"]["messages"])
        if context == "focused_artifacts" and e["id"] == "F4":
            assert "P1" not in e["parents"]
            if skeleton == "independent_candidates":
                assert "G1" not in e["parents"] and "V1" not in e["parents"]
        seen.add(e["id"])


def test_final_failure_never_returns_earlier_success():
    count = 0
    def verify(*_):
        nonlocal count
        count += 1
        return {"status": "pass" if count == 1 else "fail", "structural_pass": count == 1, "scope": "fixture"}
    t = run_episode(Candidate(), {"task_id": "pcbb:demo", "public": {}}, {}, model_fixture, verify, synthetic=True)
    assert t["terminal"]["final_pass"] is False


def test_malformed_code_is_feedback_not_free_retry():
    def model(stage, request):
        if stage == "G2":
            return {"content": '{"code":"x","extra":true}', "output_tokens": 3}
        return model_fixture(stage, request)
    t = run_episode(Candidate(), {"task_id": "pcbb:demo", "public": {}}, {}, model,
                    lambda *_: {"status": "pass", "structural_pass": True, "scope": "fixture"}, synthetic=True)
    assert t["usage"]["model_calls"] == 4
    assert next(e for e in t["events"] if e["id"] == "V2")["content"]["status"] == "format_error"


def test_transport_failure_persisted_no_resample():
    snapshots = []
    def fail(*_):
        raise TimeoutError("potential private error")
    t = run_episode(Candidate(), {"task_id": "pcbb:demo", "public": {}}, {}, fail, None,
                    synthetic=True, on_event=snapshots.append)
    assert snapshots[0]["events"][0]["status"] == "attempting"
    assert t["terminal"]["status"] == "ambiguous_execution"
    assert t["usage"]["model_calls"] == 1
    assert "potential private" not in json.dumps(t)


@pytest.mark.parametrize("role", ["test", "audit", "unknown"])
def test_no_test_collection(role):
    with pytest.raises(ValueError):
        run_episode(Candidate(), {"task_id": "ose:demo", "public": {}}, {}, None, None, data_role=role)


def test_budget_and_byte_caps():
    t = run_episode(Candidate(), {"task_id": "pcbb:demo", "public": {}}, {}, model_fixture, None,
                    episode_tokens=1, per_call_tokens=1, synthetic=True)
    assert t["terminal"]["status"] == "output_budget_exceeded"
    t = run_episode(Candidate(), {"task_id": "pcbb:demo", "public": "x" * 262145}, {}, model_fixture, None, synthetic=True)
    assert t["usage"]["model_calls"] == 0 and t["terminal"]["status"] == "request_budget_exceeded"


@pytest.fixture
def ctrl(tmp_path):
    c = Controller(tmp_path / "run", example_contract(feedback_mode="blind"))
    yield c
    c.close()


def complete(c, candidate, passed, seed=None, tier="full"):
    q = c.request_training(candidate.id, tier, seed)
    r = feedback_fixture(q, passed)
    c.import_feedback(r)
    return q, r


def test_bundle_integrity_split_and_mode(ctrl, tmp_path):
    t = prepare_candidate(ctrl, Candidate())
    p = ctrl._get("package", Candidate().id)
    verify_package(p["path"], ctrl.contract)
    bad = deepcopy(t)
    bad["data_role"] = "search"
    with pytest.raises(ValueError, match="fit"):
        export_package([bad], tmp_path / "bad", ctrl.contract)
    bad = deepcopy(t)
    bad["synthetic"] = False
    with pytest.raises(ValueError, match="Synthetic"):
        export_package([bad], tmp_path / "bad2", ctrl.contract)
    path = next((ctrl.folder / "packages" / Candidate().id / "traces").glob("*.json"))
    path.write_text("{}")
    with pytest.raises(ValueError, match="drift"):
        ctrl.request_training(Candidate().id)


@pytest.mark.parametrize("field,value", [("candidate_id", "bad"), ("dataset_sha256", "bad"), ("seed", 999),
    ("synthetic", False), ("initial_checkpoint_sha256", "bad"), ("eval_contract_sha256", "bad"),
    ("supervised_tokens", 1), ("fresh_initialization", False), ("lr_horizon_tokens", 1)])
def test_reject_mismatched_feedback(ctrl, field, value):
    prepare_candidate(ctrl, Candidate())
    q = ctrl.request_training(Candidate().id)
    r = feedback_fixture(q, 4)
    r[field] = value
    with pytest.raises(ValueError):
        ctrl.import_feedback(r)
    assert ctrl.score(Candidate().id) is None


def test_feedback_duplicate_incomplete_resume_and_persistence(ctrl):
    prepare_candidate(ctrl, Candidate())
    q = ctrl.request_training(Candidate().id)
    r = feedback_fixture(q, 4)
    progress = dict(r, status="incomplete", supervised_tokens=100, processed_tokens=200, outcomes=[])
    ctrl.import_feedback(progress)
    assert ctrl.score(Candidate().id) is None
    assert ctrl.request_training(Candidate().id) == q
    ctrl.import_feedback(r)
    assert ctrl.import_feedback(r)["duplicate"]
    conflict = deepcopy(r)
    conflict["outcomes"][0]["final_pass"] = False
    with pytest.raises(ValueError, match="Conflicting"):
        ctrl.import_feedback(conflict)
    ctrl.close()
    with ControllerHandle(ctrl.folder) as other:
        assert other.score(Candidate().id)["outcomes"] == r["outcomes"]


class ControllerHandle:
    def __init__(self, folder):
        self.ctrl = Controller(folder)
    def __enter__(self):
        return self.ctrl
    def __exit__(self, *_):
        self.ctrl.close()


def test_short_checkpoint_is_not_full_score_and_resume_strict(tmp_path):
    contract = dict(example_contract(feedback_mode="blind"), fidelity="calibrate")
    c = Controller(tmp_path / "calibrate", contract)
    try:
        prepare_candidate(c, Candidate())
        short, _ = complete(c, Candidate(), 4, tier="short")
        assert c.score(Candidate().id) is None
        with pytest.raises(ValueError):
            c.bootstrap(Candidate().id)
        full = c.request_training(Candidate().id)
        assert full["resume_from_request"] == short["request_id"]
        r = feedback_fixture(full, 5)
        r["restored_state"]["rng"] = False
        with pytest.raises(ValueError, match="resume"):
            c.import_feedback(r)
        r["restored_state"]["rng"] = True
        c.import_feedback(r)
    finally:
        c.close()


@pytest.mark.parametrize("second_gain,promoted", [(-1, False), (0, False), (1, False), (2, True)])
def test_promotion_two_seed_thresholds(ctrl, second_gain, promoted):
    a, b = Candidate(), Candidate(context="focused_artifacts")
    for x in (a, b):
        prepare_candidate(ctrl, x)
    complete(ctrl, a, 3)
    complete(ctrl, b, 5)
    ctrl.bootstrap(a.id)
    assert ctrl.challenge(b.id)["status"] == "confirmation_pending"
    complete(ctrl, a, 3, 12)
    complete(ctrl, b, 3 + second_gain, 12)
    decision = ctrl.challenge(b.id)
    assert (decision["status"] == "promoted") is promoted
    assert ctrl.challenge(b.id) == decision


def test_infeasible_and_bad_masks_never_scored(ctrl):
    prepare_candidate(ctrl, Candidate())
    c = ctrl._get("curation", Candidate().id)
    raw = {k: v for k, v in c.items() if k not in {"feasibility", "curation_sha256"}}
    raw["observations_as_targets"] = True
    with pytest.raises(ValueError):
        ctrl.import_curation(raw)
    raw["observations_as_targets"] = False
    raw["supervised_tokens_by_role"] = {"review": 200}
    with pytest.raises(ValueError, match="process"):
        ctrl.import_curation(raw)


def test_single_field_edits_and_no_test_evidence(ctrl):
    prepare_candidate(ctrl, Candidate())
    complete(ctrl, Candidate(), 2)
    ctrl.bootstrap(Candidate().id)
    slot = ctrl.reserve_slot()
    result = ctrl.finish_slot(slot["slot"], {"value": "something", "hypothesis": "h", "evidence_ids": ["ose:test"]})
    assert result["status"] == "invalid_or_abstain"
    assert len(ctrl.status()["slots"]) == 1
    with pytest.raises(ValueError):
        ctrl.register(Candidate(context="focused_artifacts", review="narrative"), Candidate().id, "context")


def test_calibration_gates_and_all_ties_retained(tmp_path):
    c = Controller(tmp_path / "screen", dict(example_contract(feedback_mode="blind"), fidelity="screen"))
    try:
        ids = []
        for i in range(6):
            x = Candidate(SKELETONS[i // 2], REVIEWS[i % 2], CONTEXTS[(i // 2) % 2], STYLES[i % 2])
            prepare_candidate(c, x)
            ids.append(x.id)
            for seed in (11, 12):
                for tier in ("short", "medium", "full"):
                    complete(c, x, i + 1, seed, tier)
        with pytest.raises(ValueError, match="Calibrated"):
            c.shortlist(ids[:3], "short", 1)
        cert = c.calibrate(ids)
        assert cert["winner_retention"] == 1
        selected = c.shortlist(ids[:3], "short", 1)
        assert len(selected["retained"]) == 2  # one-task margin protects near ties
        # A badly inverted short ranking must not receive a certificate.
        for r in c._all("feedback"):
            if r["tier"] == "short":
                n = 8 - c._count(r)
                r["outcomes"] = [{**o, "final_pass": i < n} for i, o in enumerate(r["outcomes"])]
                with c.db:
                    c._put("feedback", r["request_id"], r)
        with pytest.raises(ValueError, match="calibration failed"):
            c.calibrate(ids)
    finally:
        c.close()


def test_demo_and_end_to_end_cli(tmp_path):
    result = run_demo(tmp_path / "demo")
    assert result["synthetic"] and result["training_runs"] == result["api_calls"] == 0
    assert result["promotion"]["status"] == "promoted"
    assert result["student_aware_proposal"]["status"] == "validated"
    from harness_self_evo.__main__ import main
    assert main(["status", "--run", str(tmp_path / "demo")]) == 0
    assert main(["export-candidate", "--run", str(tmp_path / "demo"), "--candidate", Candidate().id,
                 "--output", str(tmp_path / "genome.json")]) == 0
    assert Candidate.from_dict(read(tmp_path / "genome.json")).id == Candidate().id
    assert main(["demo", "--output", str(tmp_path / "demo")]) == 2


def test_three_round_ask_tell_loop_completes(ctrl):
    from harness_self_evo.contracts import SKELETONS, REVIEWS, CONTEXTS, STYLES
    choices = {"skeleton": SKELETONS, "review": REVIEWS, "context": CONTEXTS, "teaching_style": STYLES}
    for _ in range(100):
        action = ctrl.advance()
        if action["action"] == "search_complete_freeze_finalists":
            break
        if action["action"] == "collect_fit_and_attach_package":
            c = Candidate.from_dict(ctrl._get("candidate", action["candidate_id"])["genome"])
            prepare_candidate(ctrl, c)
        elif action["action"] == "await_student_feedback":
            q = action["request"]
            ctrl.import_feedback(feedback_fixture(q, 2 if q["candidate_id"] == Candidate().id else 6))
        elif action["action"] == "propose":
            slot = ctrl.reserve_slot()
            parent = Candidate.from_dict(ctrl._get("candidate", slot["parent_id"])["genome"])
            scope = slot["scope"]
            if scope.startswith("notes."):
                value = "Preserve verified correct connections and explain concrete repairs."
            else:
                values = choices[scope]
                value = values[(values.index(parent.to_dict()[scope]) + 1) % len(values)]
            ctrl.finish_slot(slot["slot"], proposal_fixture(ctrl.proposer_context(slot["slot"]), value))
        else:
            pytest.fail("Unexpected loop action " + str(action))
    else:
        pytest.fail("Search did not terminate")
    assert len(ctrl.status()["slots"]) == 9
    assert action["action"] == "search_complete_freeze_finalists"
    assert not ctrl.status()["pending_requests"]


def test_single_coordinator_prevents_duplicate_dispatch(ctrl):
    with pytest.raises(ValueError, match="coordinator"):
        Controller(ctrl.folder)


def test_search_ids_and_quality_drift_rejected(ctrl):
    prepare_candidate(ctrl, Candidate())
    q = ctrl.request_training(Candidate().id)
    r = feedback_fixture(q, 3)
    r["outcomes"][0]["task_id"] = "ose:sealed-test"
    with pytest.raises(ValueError, match="task IDs"):
        ctrl.import_feedback(r)


def test_objectives_are_isolated(ctrl):
    prepare_candidate(ctrl, Candidate())
    complete(ctrl, Candidate(), 2)
    r = {"candidate_id": Candidate().id, "contract_sha256": digest(ctrl.contract), "synthetic": True,
         "seed": 11, "collection_sha256": digest("teacher"),
         "outcomes": [{"task_id": tid, "status": "completed", "first_pass": True, "final_pass": True}
                      for tid in ctrl.contract["search_task_ids"]]}
    ctrl.import_work(r)
    assert ctrl._count(ctrl.score(Candidate().id)) == 2
    assert ctrl._count(ctrl.score(Candidate().id, objective="solve")) == 8


def test_audit_suspends_bad_proxy(ctrl):
    a, b = Candidate(), Candidate(context="focused_artifacts")
    for c, n in ((a, 2), (b, 5)):
        prepare_candidate(ctrl, c)
        complete(ctrl, c, n)
    result = ctrl.audit([b.id], [a.id], 0)
    assert result["screening_suspended"]


def test_calibration_anchors_are_not_parents(ctrl):
    prepare_candidate(ctrl, Candidate())
    complete(ctrl, Candidate(), 2)
    ctrl.bootstrap(Candidate().id)
    anchors = ctrl.init_calibration()
    assert len(anchors) == 6 and len({x["genome"]["skeleton"] for x in anchors}) == 3
    anchor = Candidate.from_dict(anchors[0]["genome"])
    # Build a package without converting calibration purpose into search purpose.
    saved = ctrl._get("candidate", anchor.id)
    prepare_candidate(ctrl, anchor)
    with ctrl.db:
        ctrl._put("candidate", anchor.id, saved)
    complete(ctrl, anchor, 8)
    assert ctrl.pool() == [Candidate().id]
    r = ctrl.register(anchor)
    assert r["cached_calibration_artifacts"] and not r["duplicate"]
    assert anchor.id in ctrl.pool()


def test_live_backend_caps_and_redaction(tmp_path, monkeypatch):
    from io import BytesIO
    from harness_self_evo.backends import DeepSeek
    class FakeOpener:
        def open(self, req, timeout):
            return BytesIO(json.dumps({"model": "deepseek-flash", "id": "fixture-request", "usage": {
                "completion_tokens": 2, "prompt_tokens": 5}, "choices": [{"message": {
                "content": '{"ok":true}', "reasoning_content": "PRIVATE_DO_NOT_SAVE"}, "finish_reason": "stop"}]}).encode())
    monkeypatch.setenv("TEST_SELF_EVO_KEY", "SECRET_DO_NOT_SAVE")
    monkeypatch.setattr("urllib.request.build_opener", lambda *_: FakeOpener())
    model = DeepSeek(tmp_path, key_env="TEST_SELF_EVO_KEY", max_calls=1, total_output_tokens=2)
    response = model("fixture", {"messages": [], "max_tokens": 10})
    assert response["output_tokens"] == 2
    with pytest.raises(ValueError, match="budget"):
        model("fixture", {"messages": [], "max_tokens": 10})
    raw = (tmp_path / "call-0001.json").read_text()
    assert "SECRET_DO_NOT_SAVE" not in raw and "PRIVATE_DO_NOT_SAVE" not in raw


def test_git_artifact_classifier():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("audit_self_evo_git", Path(__file__).parents[1] / "scripts/audit_self_evo_git.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.runtime_path("harness_self_evo/run.json")
    assert module.runtime_path("experiments/example/source/a.py")
    assert module.runtime_path("models/adapter.safetensors")
    assert not module.runtime_path("harness_self_evo/contracts.py")


def test_run_source_cannot_drift(ctrl, monkeypatch):
    folder = ctrl.folder
    assert (folder / "source/harness_self_evo/__main__.py").is_file()
    assert read(folder / "frozen-contract.json") == ctrl.contract
    ctrl.close()
    monkeypatch.setattr("harness_self_evo.controller.source_fingerprint", lambda: "f" * 64)
    with pytest.raises(ValueError, match="source drift"):
        Controller(folder)


def test_native_inspection_masks_and_stage_quality(ctrl):
    trace = prepare_candidate(ctrl, Candidate())
    rows = inspection_rows(trace)
    assert len(rows) == 4
    for row in rows:
        event = next(e for e in trace["events"] if e["id"] == row["stage"])
        assert row["messages"][:-1] == event["request"]["messages"]
        assert row["messages"][-1] == {"role": "assistant", "content": event["content"]}
        if row["role"] in {"plan", "review"}:
            assert row["eligibility"] == "needs_independent_review"
        else:
            assert row["eligibility"] == "structurally_eligible"
    next(e for e in trace["events"] if e["id"] == "V2")["content"]["structural_pass"] = False
    rows = inspection_rows(trace)
    assert next(r for r in rows if r["stage"] == "G2")["eligibility"] == "code_rejected_or_unverified"
    assert next(r for r in rows if r["stage"] == "F4")["eligibility"] == "structurally_eligible"


def test_screen_three_round_loop_after_anchor_calibration(tmp_path):
    from harness_self_evo.contracts import SKELETONS, REVIEWS, CONTEXTS, STYLES
    c = Controller(tmp_path / "screen_loop", dict(example_contract(feedback_mode="blind"), fidelity="screen"))
    try:
        prepare_candidate(c, Candidate())
        complete(c, Candidate(), 2)
        c.bootstrap(Candidate().id)
        ids = []
        for i, row in enumerate(c.init_calibration()):
            anchor = Candidate.from_dict(row["genome"])
            saved = c._get("candidate", anchor.id)
            prepare_candidate(c, anchor)
            with c.db:
                c._put("candidate", anchor.id, saved)
            ids.append(anchor.id)
            for seed in (11, 12):
                for tier in ("short", "medium", "full"):
                    complete(c, anchor, i + 1, seed, tier)
        c.calibrate(ids)
        choices = {"skeleton": SKELETONS, "review": REVIEWS, "context": CONTEXTS, "teaching_style": STYLES}
        for _ in range(150):
            a = c.advance()
            if a["action"] == "search_complete_freeze_finalists":
                break
            if a["action"] == "collect_fit_and_attach_package":
                prepare_candidate(c, Candidate.from_dict(c._get("candidate", a["candidate_id"])["genome"]))
            elif a["action"] == "await_student_feedback":
                q = a["request"]
                passed = 2 if q["candidate_id"] == Candidate().id else 2 + int(q["candidate_id"][:2], 16) % 6
                c.import_feedback(feedback_fixture(q, passed))
            elif a["action"] == "propose":
                slot = c.reserve_slot()
                parent = c._get("candidate", slot["parent_id"])["genome"]
                scope = slot["scope"]
                value = ("Preserve verified connections." if scope.startswith("notes.") else
                         choices[scope][(choices[scope].index(parent[scope]) + 1) % len(choices[scope])])
                c.finish_slot(slot["slot"], proposal_fixture(c.proposer_context(slot["slot"]), value))
            else:
                pytest.fail("Unexpected screen action " + str(a))
        else:
            pytest.fail("Screening loop stalled")
        assert len(c.status()["slots"]) == 9
        assert c.status()["calibrated"]
        assert not c.status()["pending_requests"]
    finally:
        c.close()


def test_hidden_test_feedback_extension_is_rejected(ctrl):
    prepare_candidate(ctrl, Candidate())
    q = ctrl.request_training(Candidate().id)
    r = feedback_fixture(q, 3)
    r["test_accuracy"] = 1.0
    with pytest.raises(ValueError, match="Unexpected feedback"):
        ctrl.import_feedback(r)
