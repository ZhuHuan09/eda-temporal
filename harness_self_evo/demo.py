"""Synthetic protocol demonstration. No scientific model results."""
from copy import deepcopy
from pathlib import Path

from .artifacts import export_package
from .contracts import Candidate, VERSION, canonical, digest, write
from .controller import Controller
from .diagnostics import ROLE, code_hash, make_bundle, task_hash
from .workflow import run_episode


def search_tasks():
    return [{"task_id": f"ose:demo-{i}", "public": {"Task": f"Public synthetic circuit requirement {i}"},
             "family": "fixture-family-" + str(i % 2)} for i in range(8)]


def example_contract(feedback_mode="student_aware"):
    return {"version": VERSION, "synthetic": True, "student_model": "DEMO-NO-MODEL", "student_revision": "fixture-only",
            **{k: digest("demo-" + k) for k in ("initial_checkpoint_sha256", "train_recipe_sha256", "curation_policy_sha256",
                "eval_contract_sha256", "split_manifest_sha256", "mask_template_sha256")},
            "budget_tokens": 800, "seeds": [11, 12, 13], "fit_task_ids": ["pcbb:demo"],
            "catalog_sha256": digest({}), "verifier_image": "sha256:" + "0" * 64,
            "fit_repeats": 1,
            "fit_task_sha256": {"pcbb:demo": digest({"task_id": "pcbb:demo", "public": {"description": "fixture only"}})},
            "fit_limits": {"pcbb:demo": {"per_call_tokens": 16384, "episode_tokens": 24576}},
            "search_task_ids": [f"ose:demo-{i}" for i in range(8)], "objective": "teach",
            "search_task_sha256": {t["task_id"]: task_hash(t["task_id"], t["public"], t["family"]) for t in search_tasks()},
            "feedback_mode": feedback_mode, "development_feedback": True,
            "student_eval_limits": {"calls": 3, "per_call_tokens": 128, "task_tokens": 256},
            "fidelity": "full", "resume_supported": True, "search_seed": 42,
            "collection_mode": "autonomous", "failure_bank_sha256": None, "repair_policy": None}


def model_fixture(stage, request):
    from .contracts import canonical
    if stage == "P1":
        obj = {"requirements": [{"claim": "fixture requirement", "evidence": "task:description"}]}
    elif stage == "C3":
        obj = {"base_candidate_id": "G2", "findings": [], "unresolved": []}
    else:
        obj = {"code": "from skidl import *\n# synthetic fixture, not a circuit"}
    return {"content": canonical(obj), "output_tokens": 10, "finish_reason": "stop"}


def prepare_candidate(ctrl, candidate):
    ctrl.register(candidate)
    trace = run_episode(candidate, {"task_id": "pcbb:demo", "public": {"description": "fixture only"}}, {},
                        model_fixture, lambda *_: {"status": "pass", "structural_pass": True, "scope": "synthetic_only"},
                        data_role="fit", synthetic=True)
    folder = ctrl.folder / "packages" / candidate.id
    manifest = export_package([trace], folder, ctrl.contract)
    ctrl.attach_package(folder)
    c = {"candidate_id": candidate.id, "package_sha256": manifest["package_sha256"], "synthetic": True,
         "contract_sha256": digest(ctrl.contract), "curation_policy_sha256": ctrl.contract["curation_policy_sha256"],
         "mask_template_sha256": ctrl.contract["mask_template_sha256"], "dataset_sha256": digest(candidate.id + "dataset"),
         "dataset_uri": "fixture://no-training", "unique_supervised_tokens": 200,
         "supervised_tokens_by_role": {"design": 80, "revise": 120}, "coverage": ["pcbb:demo"],
         "process_review": "excluded", "observations_as_targets": False, "prefix_preserved": True}
    ctrl.import_curation(c)
    return trace


def feedback_fixture(q, passed):
    r = {k: q[k] for k in ("request_id", "request_sha256", "candidate_id", "package_sha256", "contract_sha256",
         "dataset_sha256", "initial_checkpoint_sha256", "train_recipe_sha256", "eval_contract_sha256",
         "split_manifest_sha256", "tier", "seed", "synthetic")}
    r.update(status="completed", supervised_tokens=q["budget_tokens"], processed_tokens=q["budget_tokens"] * 2,
             cost={"gpu_hours": 0}, dataset_passes=q["budget_tokens"] / q["unique_supervised_tokens"],
             lr_horizon_tokens=q["full_budget_tokens"], resume_from_request=q["resume_from_request"],
             fresh_initialization=q["resume_from_request"] is None,
             restored_state={x: True for x in ("optimizer", "scheduler", "rng", "data_cursor", "token_counter", "gradient_accumulation")},
             loaded_checkpoint_sha256=q["resume_checkpoint"]["sha256"] if q["resume_checkpoint"] else None,
             checkpoint={"uri": "fixture://no-weights", "sha256": digest([q["request_id"], "weights"]),
                         "state_sha256": digest([q["request_id"], "state"])},
             outcomes=[{"task_id": tid, "status": "completed", "first_pass": i < passed,
                        "final_pass": i < passed} for i, tid in enumerate(q["search_task_ids"])])
    return r


def diagnostics_fixture(q, r):
    """Synthetic public rollouts, never an actual student evaluation."""
    tasks = {t["task_id"]: t for t in search_tasks()}
    episodes = []
    for i, outcome in enumerate(r["outcomes"]):
        task = tasks[outcome["task_id"]]
        code = "from skidl import *\n# synthetic fixture " + str(i)
        text = canonical({"code": code})
        messages = [{"role": "system", "content": "Synthetic fixed student runtime"},
                    {"role": "user", "content": canonical(task["public"])}]
        attempts = []
        for turn in range(1 if outcome["final_pass"] else 2):
            passed = outcome["first_pass"] if turn == 0 else outcome["final_pass"]
            feedback = "Synthetic public structural pass" if passed else "Synthetic checker: missing required connection"
            attempts.append({"messages": list(messages), "output_text": text, "code": code, "code_sha256": code_hash(code),
                "code_source": "executed", "observation": {"status": "pass" if passed else "fail", "structural_pass": passed,
                    "public_feedback": feedback, "scope": "synthetic_only"},
                "input_tokens": 10 + turn * 20, "output_tokens": 20, "finish_reason": "stop"})
            messages = messages + [{"role": "assistant", "content": text}, {"role": "tool", "content": feedback}]
        episodes.append({"task_id": task["task_id"], "public_input": task["public"], "family": task["family"],
                         "status": "completed", "attempts": attempts})
    return make_bundle(q, r, episodes, records_sha256=digest(episodes))


def proposal_fixture(context, value=None):
    from .contracts import SKELETONS, REVIEWS, CONTEXTS, STYLES
    scope = context["scope"]
    choices = {"skeleton": SKELETONS, "review": REVIEWS, "context": CONTEXTS, "teaching_style": STYLES}
    if value is None:
        value = ("Preserve verified connections and make evidence-backed repairs." if scope.startswith("notes.") else
                 choices[scope][(choices[scope].index(context["parent"][scope]) + 1) % len(choices[scope])])
    if context["feedback_mode"] == "student_aware":
        pattern = next((p for p in context["failure_patterns"] if scope in p["candidate_scopes"] and p["category"] != "infrastructure"), None)
        if not pattern:
            return {"abstain": True, "reason": "No supported pattern for this scope"}
        category, evidence = pattern["category"], [pattern["evidence_ids"][0]]
    else:
        category, evidence = "teacher_fit_failure", [context["fit_evidence"][0]["evidence_id"]]
    return {"value": value, "failure_pattern": category, "evidence_ids": evidence,
            "hypothesis": "Concrete evidence-to-action correspondence may improve transfer of repair behavior.",
            "competing_explanations": ["Coverage or representation differences may explain the failures."],
            "predicted_effect": "Improve repair success without increasing regressions.",
            "regression_risk": "A narrower context could omit a necessary constraint.",
            "validation_plan": "Compare paired full-budget development outcomes under the same fixed student runtime and confirmation seed."}


def failure_bank_fixture():
    """Synthetic FIT transcripts, not a replay of an actual student model."""
    from .failure_states import build_bank
    c = example_contract()
    task = {"task_id": "pcbb:demo", "public": {"description": "fixture only"}}
    collector = {"student_model": c["student_model"], "student_revision": c["student_revision"],
        "checkpoint_sha256": digest("frozen-diagnostic-student"), "runtime_sha256": c["eval_contract_sha256"],
        "split_manifest_sha256": c["split_manifest_sha256"], "tokenizer_sha256": digest("fixture-tokenizer"),
        "native_format": "json_code", "limits": c["student_eval_limits"], "seed": 7}
    messages = [{"role": "system", "content": "Synthetic fixed student runtime"},
                {"role": "user", "content": canonical(task["public"])}]
    attempts = []
    for i in range(2):
        code = "from skidl import *\n# synthetic student " + str(i)
        text = canonical({"code": code})
        obs = {"status": "fail" if i == 0 else "pass", "structural_pass": i != 0,
               "public_feedback": "Synthetic missing connection" if i == 0 else "Synthetic pass", "scope": "synthetic_only"}
        following = messages + [{"role": "assistant", "content": text}, {"role": "tool", "content": obs["public_feedback"]}]
        attempts.append({"messages": deepcopy(messages), "output_text": text, "code": code, "code_sha256": code_hash(code),
                         "code_source": "executed", "observation": obs, "input_tokens": 20, "output_tokens": 20,
                         "finish_reason": "stop", "next_messages": deepcopy(following) if i == 0 else None})
        messages = following
    episodes = [{"data_role": "fit", "episode_id": "synthetic-fit-episode", "task_id": task["task_id"],
                 "public_input": task["public"], "status": "completed", "attempts": attempts}]
    bank = build_bank(episodes, [task], collector, records_sha256=digest(episodes), synthetic=True)
    return bank, episodes


def repair_contract_fixture(bank):
    c = example_contract()
    c.update(collection_mode="student_repair", failure_bank_sha256=bank["bank_sha256"], budget_tokens=80,
             repair_policy={"kind": "post_failure_continuation_v1", "max_prefix_bytes": 196608,
                            "max_context_tokens": 4096, "native_format": bank["collector"]["native_format"],
                            "tokenizer_sha256": bank["collector"]["tokenizer_sha256"]})
    return c


def prepare_repair_candidate(ctrl, candidate):
    from .artifacts import inspection_rows
    from .corrections import run_correction
    bank = ctrl.failure_bank()
    ctrl.register(candidate)
    traces = [run_correction(candidate, bank, s["state_id"], {}, model_fixture,
                lambda *_: {"status": "pass", "structural_pass": True, "scope": "synthetic_only"},
                ctrl.contract, repeat=r) for r in range(ctrl.contract["fit_repeats"]) for s in bank["states"]]
    folder = ctrl.folder / "packages" / candidate.id
    manifest = export_package(traces, folder, ctrl.contract, bank)
    ctrl.attach_package(folder)
    samples = {r["sample_id"]: r for t in traces for r in inspection_rows(t)}
    total = 20 * len(samples)
    ctrl.import_curation({"candidate_id": candidate.id, "package_sha256": manifest["package_sha256"], "synthetic": True,
         "contract_sha256": digest(ctrl.contract), "curation_policy_sha256": ctrl.contract["curation_policy_sha256"],
         "mask_template_sha256": ctrl.contract["mask_template_sha256"], "dataset_sha256": digest([candidate.id, "repair-dataset"]),
         "dataset_uri": "fixture://no-training", "unique_supervised_tokens": total,
         "supervised_tokens_by_role": {"revise": total}, "coverage": sorted({r["task_id"] for r in samples.values()}),
         "process_review": "excluded", "observations_as_targets": False, "prefix_preserved": True,
         "failure_bank_sha256": bank["bank_sha256"], "private_teacher_context_excluded": True,
         "tokenizer_sha256": bank["collector"]["tokenizer_sha256"],
         "sample_token_counts": [{"sample_id": sid, "prefix_tokens": 100, "target_tokens": 20, "assistant_target_only": True,
                                  "target_message_index": row["loss_mask"]["target_message_index"], "prefix_masked": True}
                                 for sid, row in samples.items()]})
    return traces


def run_repair_demo(output):
    return run_demo(output, repair=True)


def run_demo(output, repair=False):
    bank = failure_bank_fixture()[0] if repair else None
    ctrl = Controller(output, repair_contract_fixture(bank) if repair else example_contract())
    try:
        if bank:
            ctrl.attach_failure_bank(bank)
        h0, child = Candidate(), Candidate(context="focused_artifacts", teaching_style="diagnostic")
        for candidate, passed in ((h0, 2), (child, 6)):
            (prepare_repair_candidate if repair else prepare_candidate)(ctrl, candidate)
            for seed in ctrl.contract["seeds"][:2]:
                q = ctrl.request_training(candidate.id, seed=seed)
                write(ctrl.folder / "handoff" / (q["request_id"] + ".json"), q)
                r = feedback_fixture(q, passed)
                write(ctrl.folder / "feedback" / (q["request_id"] + ".json"), r)
                ctrl.import_feedback(r)
                d = diagnostics_fixture(q, r)
                write(ctrl.folder / "diagnostic-handoff" / (q["request_id"] + ".json"), d)
                ctrl.import_diagnostics(d)
        ctrl.bootstrap(h0.id)
        promotion = ctrl.challenge(child.id)
        slot = ctrl.reserve_slot()
        context = ctrl.proposer_context(slot["slot"])
        write(ctrl.folder / "example-proposer-context.json", context)
        proposal = proposal_fixture(context)
        result = {"synthetic": True, "api_calls": 0, "training_runs": 0, "promotion": promotion,
                  "student_aware_proposal": ctrl.finish_slot(slot["slot"], proposal),
                  "parents": ctrl.pool(), "status": ctrl.status()}
        write(ctrl.folder / "demo-summary.json", result)
        return result
    finally:
        ctrl.close()
