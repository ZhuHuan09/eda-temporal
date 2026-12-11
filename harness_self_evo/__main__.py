"""python -m harness_self_evo --help"""
import argparse
import json
from pathlib import Path
import shutil
import sys

from .contracts import (Candidate, VERSION, PROPOSER_OUTPUT_TOKENS, canonical,
                        digest, file_sha, loads, read, require, teacher_provider, validate_contract, write)
from .controller import Controller


def provider_for(args, contract=None):
    supplied = teacher_provider(read(args.teacher_provider)) if args.teacher_provider else None
    if contract is None:
        return supplied or teacher_provider()
    expected = teacher_provider(contract.get("teacher_provider"))
    require(supplied is None or supplied == expected, "Teacher provider differs from the frozen search contract")
    return expected


def main(argv=None):
    p = argparse.ArgumentParser(description="PCB self-evolving harness; student training is owned by your collaborator")
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("status", "advance", "pool", "propose-packet"):
        sub.add_parser(name).add_argument("--run", required=True)
    for name in ("init", "demo", "demo-repair"):
        q = sub.add_parser(name)
        q.add_argument("--output", required=True)
        if name == "init":
            q.add_argument("--contract", required=True)
    sub.add_parser("contract-template").add_argument("--teacher-provider", help="JSON teacher API profile")
    q = sub.add_parser("candidate")
    q.add_argument("--output", required=True)
    q = sub.add_parser("build-failure-bank", help="Reuse FIT rollouts only; zero inference/training")
    for name in ("records", "tasks", "collector", "output"):
        q.add_argument("--" + name, required=True)
    q.add_argument("--format", choices=("normalized", "chat"), default="normalized")
    q.add_argument("--synthetic", action="store_true")
    q.add_argument("--source-cost")
    q = sub.add_parser("check-failure-bank")
    q.add_argument("--input", required=True)
    q.add_argument("--contract")
    q = sub.add_parser("attach-failure-bank")
    q.add_argument("--run", required=True)
    q.add_argument("--input", required=True)
    for name in ("attach-package", "import-curation", "import-feedback", "import-work", "import-diagnostics", "submit-proposal"):
        q = sub.add_parser(name)
        q.add_argument("--run", required=True)
        q.add_argument("--input", required=True)
        if name == "submit-proposal":
            q.add_argument("--slot", required=True, type=int)
    q = sub.add_parser("review-note")
    q.add_argument("--run", required=True)
    q.add_argument("--slot", required=True, type=int)
    q.add_argument("--reviewer", required=True)
    q.add_argument("--accept", action="store_true")
    q = sub.add_parser("diagnose")
    q.add_argument("--run", required=True)
    q.add_argument("--candidate", required=True)
    q.add_argument("--tier", choices=("short", "medium", "full"), default="full")
    q.add_argument("--seed", type=int)
    q.add_argument("--output")
    q = sub.add_parser("convert-diagnostics", help="Package existing rollouts; no generation/evaluation")
    for name in ("request", "feedback", "contract", "records", "output"):
        q.add_argument("--" + name, required=True)
    q.add_argument("--format", choices=("normalized", "chat"), default="normalized")
    q.add_argument("--tasks", help="Frozen public development tasks, required for chat transcript reuse")
    for name in ("request", "challenge", "bootstrap", "export-candidate"):
        q = sub.add_parser(name)
        q.add_argument("--run", required=True)
        q.add_argument("--candidate", required=True)
        if name == "request":
            q.add_argument("--tier", choices=("short", "medium", "full"), default="full")
            q.add_argument("--seed", type=int)
            q.add_argument("--output", required=True)
        elif name == "export-candidate":
            q.add_argument("--output", required=True)
    q = sub.add_parser("calibrate")
    q.add_argument("--run", required=True)
    q.add_argument("--anchors", nargs="+", required=True)
    q = sub.add_parser("init-calibration")
    q.add_argument("--run", required=True)
    q.add_argument("--output", required=True)
    q = sub.add_parser("bundle")
    q.add_argument("--contract", required=True)
    q.add_argument("--traces", nargs="+", required=True)
    q.add_argument("--output", required=True)
    q.add_argument("--failure-bank")
    for name in ("propose-live", "live-smoke", "collect", "collect-corrections"):
        q = sub.add_parser(name)
        q.add_argument("--output", required=True)
        q.add_argument("--credential-file")
        q.add_argument("--teacher-provider", help="JSON teacher API profile, matching the contract for a formal run")
        q.add_argument("--key-env", default="DEEPSEEK_API_KEY")
        q.add_argument("--execute", action="store_true")
        if name == "propose-live":
            q.add_argument("--run", required=True)
        elif name == "collect-corrections":
            for field in ("contract", "failure-bank", "catalog", "candidate", "image"):
                q.add_argument("--" + field, required=True)
            q.add_argument("--max-calls", required=True, type=int)
        else:
            q.add_argument("--task", required=True, help="Smoke: public task object. Collection: role/tasks manifest")
            q.add_argument("--catalog", required=True)
            q.add_argument("--image", required=True)
            q.add_argument("--candidate")
            q.add_argument("--per-call-tokens", type=int, default=2048)
            q.add_argument("--episode-tokens", type=int, default=6144)
            if name == "collect":
                q.add_argument("--max-calls", required=True, type=int)
                q.add_argument("--repeats", type=int, default=1)
                q.add_argument("--contract", help="Required for production fit; freezes task/catalog/budget/verifier")
    a = p.parse_args(argv)
    ctrl = None
    try:
        if a.command == "contract-template":
            from .demo import example_contract
            c = example_contract()
            c.update(synthetic=False, student_model="Qwen3.5-9B: fill exact model ID", student_revision="FILL_ME",
                     fit_task_ids=[], search_task_ids=[], fit_task_sha256={}, fit_limits={}, verifier_image=None,
                     search_task_sha256={}, student_eval_limits={"calls": 3, "per_call_tokens": 32768, "task_tokens": 49152},
                     fit_repeats=3, budget_tokens=393216, seeds=[20261107, 20261108, 20261109])
            c.update(collection_mode="student_repair", failure_bank_sha256=None,
                     repair_policy={"kind": "post_failure_continuation_v1", "max_prefix_bytes": 196608,
                                    "max_context_tokens": None, "native_format": None, "tokenizer_sha256": None})
            for k in list(c):
                if k.endswith("sha256") and k not in {"fit_task_sha256", "search_task_sha256"}:
                    c[k] = None
            if a.teacher_provider:
                c["teacher_provider"] = provider_for(a)
            result = c
        elif a.command == "candidate":
            require(not Path(a.output).exists(), "Output exists")
            write(a.output, Candidate().to_dict())
            result = {"candidate_id": Candidate().id}
        elif a.command == "demo":
            from .demo import run_demo
            result = run_demo(a.output)
        elif a.command == "demo-repair":
            from .demo import run_repair_demo
            result = run_repair_demo(a.output)
        elif a.command == "build-failure-bank":
            result = build_failure_bank(a)
        elif a.command == "check-failure-bank":
            from .failure_states import validate_bank
            bank = validate_bank(read(a.input), validate_contract(read(a.contract)) if a.contract else None)
            result = {"bank_sha256": bank["bank_sha256"], "statistics": bank["statistics"], "valid": True}
        elif a.command == "bundle":
            from .artifacts import export_package
            from .contracts import validate_contract
            result = export_package([read(x) for x in a.traces], a.output, validate_contract(read(a.contract)),
                                    read(a.failure_bank) if a.failure_bank else None)
        elif a.command == "convert-diagnostics":
            result = convert_diagnostics(a)
        elif a.command in {"collect", "live-smoke"}:
            result = collect(a)
        elif a.command == "collect-corrections":
            result = collect_corrections(a)
        else:
            ctrl = Controller(a.output, read(a.contract)) if a.command == "init" else Controller(a.run)
            if a.command == "init":
                ctrl.register(Candidate())
                result = ctrl.status()
            elif a.command in {"status", "advance", "pool"}:
                result = getattr(ctrl, a.command)()
            elif a.command.startswith("import-"):
                if a.command == "import-diagnostics":
                    require(Path(a.input).stat().st_size <= 134217728, "Export a public diagnostic bundle <=128 MiB")
                result = getattr(ctrl, a.command.replace("-", "_"))(read(a.input))
            elif a.command == "attach-package":
                result = ctrl.attach_package(a.input)
            elif a.command == "attach-failure-bank":
                result = ctrl.attach_failure_bank(read(a.input))
            elif a.command == "request":
                result = ctrl.request_training(a.candidate, a.tier, a.seed)
                require(not Path(a.output).exists() or read(a.output) == result, "Existing different request file")
                write(a.output, result)
            elif a.command == "export-candidate":
                record = ctrl._get("candidate", a.candidate)
                require(record is not None and not Path(a.output).exists(), "Unknown candidate or existing output")
                write(a.output, record["genome"])
                result = {"candidate_id": a.candidate, "output": a.output}
            elif a.command in {"challenge", "bootstrap"}:
                result = getattr(ctrl, a.command)(a.candidate)
            elif a.command == "calibrate":
                result = ctrl.calibrate(a.anchors)
            elif a.command == "init-calibration":
                out = Path(a.output)
                out.mkdir(parents=True, exist_ok=False)
                result = ctrl.init_calibration()
                for row in result:
                    write(out / (row["candidate_id"] + ".json"), row["genome"])
            elif a.command == "submit-proposal":
                result = ctrl.finish_slot(a.slot, read(a.input))
            elif a.command == "review-note":
                result = ctrl.review_note(a.slot, a.accept, a.reviewer)
            elif a.command == "diagnose":
                report = ctrl.student_report(a.candidate, a.tier, a.seed)
                if a.output:
                    require(not Path(a.output).exists(), "Fresh diagnostic report output required")
                    write(a.output, report)
                result = {k: v for k, v in report.items() if k != "rows"}
            elif a.command in {"propose-packet", "propose-live"}:
                if a.command == "propose-live":
                    require(a.execute, "Use --execute for live API calls")
                    require(not Path(a.output).exists(), "Fresh output required")
                    provider = provider_for(a, ctrl.contract)
                action = ctrl.advance()
                require(action["action"] == "propose", "Complete pending controller action first: " + action["action"])
                slot = ctrl.reserve_slot()
                context = ctrl.proposer_context(slot["slot"])
                result = {"slot": slot, "context": context}
                if a.command == "propose-live":
                    from .backends import DeepSeek, propose
                    out = Path(a.output)
                    out.mkdir(parents=True, exist_ok=False)
                    snapshot_run(out, {"status": "ready", "kind": "one_proposal_smoke", "max_calls": 1,
                                      "output_tokens": PROPOSER_OUTPUT_TOKENS, "feedback_mode": context["feedback_mode"],
                                      "context_sha256": context["context_sha256"], "teacher_provider": provider})
                    write(out / "context.json", context)
                    try:
                        response = propose(context, DeepSeek(out / "transport",
                            key_env=a.key_env, credential_file=a.credential_file, provider=provider,
                            max_calls=1, total_output_tokens=PROPOSER_OUTPUT_TOKENS))
                        write(out / "proposal.json", response)
                        result = ctrl.finish_slot(slot["slot"], response)
                    except Exception:
                        ctrl.finish_slot(slot["slot"], {"abstain": True})
                        raise
                    write(out / "result.json", result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, KeyError, TypeError, RuntimeError) as exc:
        print(json.dumps({"error": type(exc).__name__, "detail": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    finally:
        if ctrl:
            ctrl.close()


def read_records(path, key):
    path = Path(path)
    require(path.stat().st_size <= 134217728, "Diagnostic source exceeds 128 MiB; export public rollouts only")
    if path.suffix.lower() == ".jsonl":
        return [loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    obj = read(path)
    if isinstance(obj, dict):
        from .diagnostics import ROLE
        require(set(obj) == {"data_role", key} and obj["data_role"] == ROLE, "Only explicitly public development sources are accepted")
        obj = obj[key]
    require(isinstance(obj, list), "Expected a list/JSONL of public development records")
    return obj


def convert_diagnostics(a):
    from .diagnostics import make_bundle, task_hash, transcripts_to_episodes, validate_bundle
    require(not Path(a.output).exists(), "Fresh diagnostic output required")
    c, q, r = validate_contract(read(a.contract)), read(a.request), read(a.feedback)
    require(q.get("contract_sha256") == digest(c), "Request/contract mismatch")
    records = read_records(a.records, "episodes" if a.format == "normalized" else "records")
    if a.format == "chat":
        require(a.tasks, "Chat adapter needs frozen public development --tasks")
        tasks = read_records(a.tasks, "tasks")
        require(len(tasks) == len(c["search_task_ids"]) and {t["task_id"] for t in tasks} == set(c["search_task_ids"]), "Wrong/duplicate development task manifest")
        for t in tasks:
            require(set(t) == {"task_id", "public", "family"} and task_hash(t["task_id"], t["public"], t["family"]) == c["search_task_sha256"][t["task_id"]], "Public development input drift")
        records = transcripts_to_episodes(records, tasks, r)
    bundle = make_bundle(q, r, records, records_sha256=file_sha(a.records),
                         source_format="chat_transcript_v1" if a.format == "chat" else "normalized_episodes_v1")
    validate_bundle(bundle, q, r, c)
    write(a.output, bundle)
    return {"output": a.output, "diagnostics_sha256": bundle["diagnostics_sha256"], "episodes": len(records),
            "reused_evaluation": True, "model_calls": 0, "training_runs": 0}


def snapshot_run(out, protocol):
    source = out / "source" / "harness_self_evo"
    source.mkdir(parents=True)
    for p in Path(__file__).parent.glob("*.py"):
        shutil.copy2(p, source / p.name)
    from .artifacts import source_fingerprint
    write(out / "protocol.json", dict(protocol, version=VERSION, source_sha256=source_fingerprint()))
    (out / "EXP.md").write_text("# Bounded self-evo interface smoke\nNo SFT/GPU. One transport attempt per call. Raw public artifacts retained; no credential copies.\n", encoding="utf-8")


def collect(a):
    from .backends import DeepSeek, DockerVerifier
    from .workflow import run_episode
    require(a.execute, "Use --execute for live API calls")
    task_data = read(a.task)
    if a.command == "live-smoke":
        tasks, role, max_calls, repeats = [task_data], "calibration", 4, 1
        require(0 < a.per_call_tokens <= 2048 and 0 < a.episode_tokens <= 6144, "Smoke caps: <=2048/call and <=6144 total")
    else:
        tasks, role, max_calls, repeats = task_data["tasks"], task_data["data_role"], a.max_calls, a.repeats
        require(role in {"fit", "calibration", "search"} and tasks and repeats > 0
                and 4 * len(tasks) * repeats <= max_calls, "Task role/call budget mismatch")
    require(len({t["task_id"] for t in tasks}) == len(tasks), "Duplicate task IDs")
    require(all(t["task_id"].startswith("pcbb:") for t in tasks), "Bundled Docker verifier supports PCBBench only; use Python verifier injection for OSE")
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=False)
    candidate = Candidate.from_dict(read(a.candidate)) if a.candidate else Candidate()
    catalog = read(a.catalog)
    contract = None
    if role == "fit":
        from .contracts import validate_contract
        require(a.contract, "Production fit collection requires a frozen run --contract")
        contract = validate_contract(read(a.contract))
        require(contract["collection_mode"] == "autonomous", "Repair mode uses collect-corrections with its frozen bank")
        require(contract["synthetic"] is False and digest(catalog) == contract["catalog_sha256"]
                and a.image == contract["verifier_image"], "Collection contract mode/catalog/verifier mismatch")
        require(repeats == contract["fit_repeats"], "Fit repeats differ from frozen contract")
        for task in tasks:
            require(contract["fit_task_sha256"].get(task["task_id"]) == digest(task), "Wrong fit task/input")
    provider = provider_for(a, contract)
    limits = [contract["fit_limits"][t["task_id"]] if contract else
              {"per_call_tokens": a.per_call_tokens, "episode_tokens": a.episode_tokens} for t in tasks]
    protocol = {"status": "ready", "stage": "calibration_smoke" if role == "calibration" else "explicit_collection",
                "data_role": role, "candidate_id": candidate.id, "image": a.image,
                "max_calls": max_calls, "per_call_tokens": a.per_call_tokens, "episode_tokens": a.episode_tokens,
                "repeats": repeats, "task_limits": limits, "max_total_output_tokens": repeats * sum(x["episode_tokens"] for x in limits), "task_manifest_sha256": digest(task_data),
                "catalog_sha256": digest(catalog), "teacher_provider": provider,
                "automatic_retries": 0, "training": False}
    snapshot_run(out, protocol)
    try:
        verifier = DockerVerifier(out / "verifier", a.image)
        model = DeepSeek(out / "transport", key_env=a.key_env, credential_file=a.credential_file,
                         provider=provider, max_calls=max_calls, total_output_tokens=protocol["max_total_output_tokens"])
    except Exception as exc:
        result = {"status": "failed", "phase": "preflight", "error_type": type(exc).__name__, "api_generation_calls": 0, "training_runs": 0}
        write(out / "summary.json", result)
        return result
    summaries = []
    jobs = [(r, t) for r in range(repeats) for t in tasks]
    for i, (repeat, task) in enumerate(jobs):
        path = out / "traces" / f"{i:05d}.json"
        episode_limits = limits[i % len(tasks)]
        trace = run_episode(candidate, task, catalog, model, verifier, data_role=role,
                            repeat=repeat,
                            **episode_limits,
                            on_event=lambda t, path=path: write(path, t))
        summaries.append({"task_id": task["task_id"], "terminal": trace["terminal"], "usage": trace["usage"]})
        if trace["terminal"]["status"] != "completed":
            break
    result = {"synthetic": False, "status": "completed" if len(summaries) == len(jobs)
              and all(x["terminal"]["status"] == "completed" for x in summaries) else "incomplete",
              "episodes": summaries, "api_calls": model.calls, "training_runs": 0,
              "output_tokens": protocol["max_total_output_tokens"] - model.remaining}
    write(out / "summary.json", result)
    return result


def read_fit_records(path, key):
    path = Path(path)
    require(path.stat().st_size <= 134217728, "FIT source exceeds 128 MiB; export public training records only")
    if path.suffix.lower() == ".jsonl":
        obj = [loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    else:
        obj = read(path)
    if isinstance(obj, dict):
        require(set(obj) == {"data_role", key} and obj["data_role"] == "fit", "Source wrapper must declare fit; development/test rejected")
        obj = obj[key]
    require(isinstance(obj, list), "Expected FIT records list/JSONL")
    return obj


def build_failure_bank(a):
    from .failure_states import build_bank, transcripts_to_fit_episodes
    require(not Path(a.output).exists(), "Fresh failure bank output required")
    records = read_fit_records(a.records, "episodes" if a.format == "normalized" else "records")
    if a.format == "chat":
        records = transcripts_to_fit_episodes(records)
    bank = build_bank(records, read_fit_records(a.tasks, "tasks"), read(a.collector), records_sha256=file_sha(a.records),
                      synthetic=a.synthetic, source_format="fit_chat_transcript_v1" if a.format == "chat" else "normalized_fit_episodes_v1",
                      source_cost=read(a.source_cost) if a.source_cost else None)
    write(a.output, bank)
    return {"output": a.output, "bank_sha256": bank["bank_sha256"], "statistics": bank["statistics"],
            "model_calls": 0, "training_runs": 0, "reused_rollouts": True}


def collect_corrections(a):
    from .backends import DeepSeek, DockerVerifier
    from .corrections import run_correction
    from .failure_states import validate_bank
    require(a.execute, "Use --execute for live teacher correction collection")
    contract = validate_contract(read(a.contract))
    provider = provider_for(a, contract)
    bank = validate_bank(read(a.failure_bank), contract)
    candidate, catalog = Candidate.from_dict(read(a.candidate)), read(a.catalog)
    require(contract["synthetic"] is False and digest(catalog) == contract["catalog_sha256"]
            and a.image == contract["verifier_image"], "Correction mode/catalog/verifier mismatch")
    jobs = [(r, s) for r in range(contract["fit_repeats"]) for s in bank["states"]]
    planned_calls = 4 * len(jobs)
    require(a.max_calls >= planned_calls, "Correction call budget does not cover the frozen state slots")
    total_tokens = sum(contract["fit_limits"][s["task_id"]]["episode_tokens"] for _, s in jobs)
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=False)
    snapshot_run(out, {"status": "ready", "kind": "fit_student_corrections", "data_role": "fit",
                      "contract_sha256": digest(contract), "candidate_id": candidate.id,
                      "failure_bank_sha256": bank["bank_sha256"], "max_calls": planned_calls,
                      "max_output_tokens": total_tokens, "max_verifier_calls": 3 * len(jobs),
                      "bank_source_inference_cost": bank["source"]["inference_cost"], "teacher_provider": provider,
                      "automatic_retries": 0})
    write(out / "failure-bank.json", bank)
    write(out / "frozen-contract.json", contract)
    try:
        verifier = DockerVerifier(out / "verifier", a.image)
        model = DeepSeek(out / "transport", key_env=a.key_env, credential_file=a.credential_file,
                         provider=provider, max_calls=planned_calls, total_output_tokens=total_tokens)
    except Exception as exc:
        result = {"status": "failed", "phase": "preflight", "error_type": type(exc).__name__, "api_generation_calls": 0, "training_runs": 0}
        write(out / "summary.json", result)
        return result
    summaries = []
    closed_statuses = {"completed", "budget_exhausted", "request_budget_exceeded"}
    for i, (repeat, state) in enumerate(jobs):
        path = out / "traces" / f"{i:05d}.json"
        trace = run_correction(candidate, bank, state["state_id"], catalog, model, verifier, contract, repeat=repeat,
                               on_event=lambda t, path=path: write(path, t))
        summaries.append({"state_id": state["state_id"], "task_id": state["task_id"],
                          "terminal": trace["terminal"], "usage": trace["usage"]})
        if trace["terminal"]["status"] not in closed_statuses:
            break
    result = {"synthetic": False, "status": "completed" if len(summaries) == len(jobs)
              and all(s["terminal"]["status"] in closed_statuses for s in summaries) else "incomplete",
              "failure_bank_sha256": bank["bank_sha256"], "episodes": summaries, "api_calls": model.calls,
              "output_tokens": total_tokens - model.remaining, "training_runs": 0, "student_inference_calls": 0}
    write(out / "summary.json", result)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
