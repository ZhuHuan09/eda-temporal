"""Train-only trace bundles and immutable, content-addressed handoffs."""
from pathlib import Path
import json

from .contracts import Candidate, VERSION, canonical, digest, file_sha, read, require, validate_teacher_reply, write


def inspection_rows(trace):
    """Native prefixes and per-stage evidence; never auto-approve process labels."""
    if trace.get("collection_mode") == "student_repair":
        from .corrections import inspection_rows as correction_rows
        return correction_rows(trace)
    rows = []
    for e in trace["events"]:
        if e["kind"] != "model" or e.get("status") != "completed":
            continue
        messages = e["request"]["messages"] + [{"role": "assistant", "content": e["content"]}]
        observation = next((v["content"] for v in trace["events"] if v["kind"] == "verifier" and v["parents"] == [e["id"]]), None)
        if e["role"] in {"design", "revise"}:
            gate = (observation or {}).get("task_acceptance", {}).get("task_gate", {})
            eligible = bool(observation and observation.get("structural_pass") and gate.get("status") != "fail")
            eligibility = "structurally_eligible" if eligible else "code_rejected_or_unverified"
        else:
            eligibility = "needs_independent_review"
        rows.append({"sample_id": digest(messages), "task_id": trace["task_id"], "repeat": trace["repeat"],
                     "stage": e["id"], "role": e["role"], "synthetic": trace["synthetic"],
                     "messages": messages, "assistant_target_only": True, "prefix_preserved": True,
                     "eligibility": eligibility, "quality_evidence": observation,
                     "note": "Structural eligibility has bounded scope, not full electrical validation; process requires separate review."})
    return rows


def source_fingerprint():
    root = Path(__file__).parent
    return digest({p.name: file_sha(p) for p in sorted(root.glob("*.py"))})


def export_package(traces, output, contract, failure_bank=None):
    if contract["collection_mode"] == "student_repair":
        from .corrections import export_package as correction_package
        require(failure_bank is not None, "Correction bundle requires its frozen failure bank")
        return correction_package(traces, output, contract, failure_bank)
    require(failure_bank is None and all(t.get("collection_mode", "autonomous") == "autonomous" for t in traces),
            "Autonomous and correction collections cannot mix")
    require(traces, "Empty trace bundle")
    cid = traces[0]["candidate_id"]
    slots, coverage, roles = set(), set(), {}
    for trace in traces:
        require(trace.get("version") == VERSION and trace.get("candidate_id") == cid, "Mixed compiler/candidates")
        require(Candidate.from_dict(trace["candidate"]).id == cid, "Candidate genome/hash mismatch")
        require(trace.get("source_sha256") == source_fingerprint(), "Trace/runtime source drift; export with its frozen source")
        require(trace.get("data_role") == "fit" and trace.get("task_id") in contract["fit_task_ids"], "Only fit traces may enter training bundle")
        require(trace.get("task_sha256") == contract["fit_task_sha256"][trace["task_id"]]
                and trace.get("catalog_sha256") == contract["catalog_sha256"], "Task/catalog input drift")
        require(trace.get("limits") == contract["fit_limits"][trace["task_id"]], "Collection budget drift")
        require(trace.get("synthetic") is contract["synthetic"], "Synthetic/live data cannot mix")
        slot = (trace["task_id"], trace["repeat"])
        require(slot not in slots, "Duplicate collection slot")
        slots.add(slot)
        coverage.add(trace["task_id"])
        for e in trace["events"]:
            if e["kind"] == "verifier" and e["content"].get("status") not in {"format_error", "infrastructure_error"} and not contract["synthetic"]:
                require(e["content"].get("image") == contract["verifier_image"], "Verifier identity drift")
            if e["kind"] == "model" and e.get("status") == "completed":
                require(digest(e["request"]) == e["request_sha256"], "Request fingerprint mismatch")
                require(digest(e["content"]) == e["response_sha256"], "Response fingerprint mismatch")
                if not contract["synthetic"]:
                    validate_teacher_reply(e.get("provider_metadata", {}), contract)
                roles[e["role"]] = roles.get(e["role"], 0) + 1
    require(coverage == set(contract["fit_task_ids"]), "Missing collection slots for fit tasks")
    require(slots == {(tid, r) for tid in contract["fit_task_ids"] for r in range(contract["fit_repeats"])}, "Missing/excess fit repeat slots")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    files, rows, trace_files = {}, [], []
    for i, trace in enumerate(sorted(traces, key=lambda x: (x["task_id"], x["repeat"]))):
        name = f"traces/{i:05d}.json"
        write(output / name, trace)
        files[name] = file_sha(output / name)
        trace_files.append(name)
        rows.extend(inspection_rows(trace))
    inspection = output / "inspection.jsonl"
    inspection.write_text("".join(canonical(row) + "\n" for row in rows), encoding="utf-8")
    files[inspection.name] = file_sha(inspection)
    manifest = {"version": VERSION, "candidate_id": cid, "synthetic": contract["synthetic"],
                "contract_sha256": digest(contract), "source_sha256": source_fingerprint(),
                "data_role": "fit", "fit_task_ids": sorted(coverage), "collection_slots": len(slots),
                "collection_mode": "autonomous", "failure_bank_sha256": None,
                "model_targets_by_role": roles, "files": files, "trace_files": trace_files,
                "inspection_samples": len(rows), "unique_inspection_samples": len({r["sample_id"] for r in rows}),
                "curation_required": True,
                "quality_rule": "Final structural pass does not certify process or full electrical correctness; curate under frozen C_star.",
                "training_targets": "Only actual assistant outputs with original request prefixes; observations remain context."}
    manifest["package_sha256"] = digest(manifest)
    write(output / "package.json", manifest)
    return manifest


def verify_package(folder, contract):
    folder = Path(folder).resolve()
    m = read(folder / "package.json")
    body = {k: v for k, v in m.items() if k != "package_sha256"}
    require(digest(body) == m.get("package_sha256"), "Package manifest hash mismatch")
    require(m.get("contract_sha256") == digest(contract) and m.get("synthetic") is contract["synthetic"], "Wrong run contract/mode")
    require(m.get("data_role") == "fit" and set(m.get("fit_task_ids", [])) == set(contract["fit_task_ids"]), "Wrong package split")
    require(m.get("version") == VERSION and m.get("collection_mode") == contract["collection_mode"]
            and m.get("failure_bank_sha256") == contract["failure_bank_sha256"], "Wrong package collection mode/bank")
    for name, expected in m["files"].items():
        p = (folder / name).resolve()
        require(p.is_relative_to(folder) and not p.is_symlink(), "Package path escape")
        require(file_sha(p) == expected, "Package file drift: " + name)
    if contract["collection_mode"] == "student_repair":
        from .corrections import verify_correction_package
        verify_correction_package(folder, m, contract)
    return m
