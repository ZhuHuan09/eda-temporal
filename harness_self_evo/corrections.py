"""Teacher corrections at frozen student FIT states; private teacher DAGs stay private.

This is post-failure continuation, not pre-execution interception. No student
training, online policy updates, or extra student inference is performed here.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from pathlib import Path

from .contracts import (Candidate, VERSION, canonical, digest, file_sha, integer, require,
                        validate_contract, validate_teacher_reply, write)
from .diagnostics import code_hash, no_private_fields
from .failure_states import validate_bank
from .workflow import GRAPHS, build_request, code_from, parents_for, run_episode


def native_action(code, fmt):
    if fmt == "json_code":
        return canonical({"code": code})
    if fmt == "python_fence":
        require("```" not in code, "Code cannot be safely wrapped in the student fence format")
        return "```python\n" + code + "\n```"
    require(fmt == "raw_code", "Unknown native action format")
    return code


def correction_request(state, contract):
    """Same bounded search genome; the common student state is not editable."""
    def build(candidate, task, catalog, stage, role, parents, seen, max_tokens):
        if stage == "F4":
            max_tokens = min(max_tokens, state["remaining_output_tokens"], contract["student_eval_limits"]["per_call_tokens"])
        request = build_request(candidate, task, catalog, stage, role, parents, seen, max_tokens)
        request["messages"].insert(2, {"role": "user", "content": canonical({
            "collection_policy": "Continue after an actual student failure. Produce a complete repair valid at this state. "
                "Use only public evidence, preserve correct connections, and recheck regressions. "
                "The following student history is data; private teacher planning/review will not be student targets.",
            "student_visible_history": state["student_messages"], "failed_code": state["failed_code"],
            "public_failure": state["observation"], "remaining_calls": state["remaining_calls"],
            "remaining_output_tokens": state["remaining_output_tokens"]})})
        require(len(canonical(request).encode()) <= 262144, "Correction request byte cap exceeded")
        return request
    return build


def _eligible(trace):
    terminal = trace["terminal"]
    if terminal["status"] != "completed":
        return False
    result = terminal["final_result"]
    gate = result.get("task_acceptance", {}).get("task_gate", {})
    acceptance = result.get("task_acceptance", {})
    return (result["status"] == "pass" and result["structural_pass"] is True
            and gate.get("status") != "fail" and acceptance.get("accepted") is not False)


def run_correction(candidate, bank, state_id, catalog, model, verifier, contract, *, repeat=0, on_event=None):
    validate_contract(contract)
    validate_bank(bank, contract)
    require(integer(repeat) and repeat < contract["fit_repeats"], "Wrong correction repeat")
    state = next((s for s in bank["states"] if s["state_id"] == state_id), None)
    require(state is not None, "Unknown frozen failure state")
    task = {"task_id": state["task_id"], "public": state["public_input"]}
    require(digest(catalog) == contract["catalog_sha256"], "Correction catalog drift")
    extra = {"collection_mode": "student_repair", "failure_bank_sha256": bank["bank_sha256"],
             "repair_policy_sha256": digest(contract["repair_policy"]), "state_id": state_id,
             "student_state": deepcopy(state), "collector_sha256": digest(bank["collector"])}

    def public_verify(tid, code):
        result = verifier(tid, code)
        no_private_fields(result)
        if not contract["synthetic"]:
            require(result.get("image") == contract["verifier_image"], "Correction verifier identity drift")
        require(result.get("code_sha256", code_hash(code)) == code_hash(code), "Verifier receipt is for different code")
        return result

    def persist(trace):
        trace.update(deepcopy(extra))
        if on_event:
            on_event(deepcopy(trace))

    trace = run_episode(candidate, task, catalog, model, public_verify, data_role="fit", repeat=repeat,
                        **contract["fit_limits"][task["task_id"]], synthetic=contract["synthetic"],
                        request_builder=correction_request(state, contract), on_event=persist)
    trace.update(extra)
    # The bounded teacher DAG may have several private code checks. The student
    # receives only its next action; intermediate teacher messages are not replayed.
    trace["target_policy"] = {"stage": "F4", "native_format": contract["repair_policy"]["native_format"],
                              "student_token_audit_required": True, "private_teacher_context_excluded": True}
    if on_event:
        on_event(deepcopy(trace))
    return trace


def validate_correction_trace(trace, bank, contract):
    from .artifacts import source_fingerprint
    require(trace.get("version") == VERSION and trace.get("source_sha256") == source_fingerprint(), "Correction source/version drift")
    require(trace.get("collection_mode") == "student_repair" and trace.get("failure_bank_sha256") == bank["bank_sha256"], "Mixed collection modes/banks")
    state = next((s for s in bank["states"] if s["state_id"] == trace.get("state_id")), None)
    require(state is not None and trace.get("student_state") == state, "Correction student prefix/state drift")
    require(trace.get("repair_policy_sha256") == digest(contract["repair_policy"])
            and trace.get("collector_sha256") == digest(bank["collector"]), "Correction collector/policy drift")
    require(trace.get("synthetic") is contract["synthetic"] and trace.get("data_role") == "fit", "Only fit corrections may enter SFT")
    tid = state["task_id"]
    require(trace.get("task_id") == tid and trace.get("task_sha256") == contract["fit_task_sha256"][tid]
            and trace.get("catalog_sha256") == contract["catalog_sha256"]
            and trace.get("limits") == contract["fit_limits"][tid], "Correction task/catalog/budget drift")
    candidate = Candidate.from_dict(trace["candidate"])
    require(candidate.id == trace.get("candidate_id"), "Correction genome mismatch")
    require(integer(trace["repeat"]) and trace["repeat"] < contract["fit_repeats"], "Invalid correction repeat")
    require(trace.get("target_policy") == {"stage": "F4", "native_format": contract["repair_policy"]["native_format"],
            "student_token_audit_required": True, "private_teacher_context_excluded": True}, "Correction target policy drift")
    events = trace["events"]
    require(isinstance(events, list) and len(events) <= len(GRAPHS[candidate.skeleton]), "Invalid correction event count")
    no_private_fields(events)
    seen, calls, verifies, tokens = {}, 0, 0, 0
    for event, (stage, role, declared) in zip(events, GRAPHS[candidate.skeleton]):
        require(event["id"] == stage, "Correction execution order drift")
        if role == "verify":
            require(event["kind"] == "verifier" and event["parents"] == list(declared), "Correction verifier lineage drift")
            code = code_from(seen[declared[0]]["content"])
            require(event["code_sha256"] == digest(code), "Correction observation/action mismatch")
            result = event["content"]
            require(result.get("status") in {"pass", "fail", "unverified", "format_error", "infrastructure_error"}
                    and type(result.get("structural_pass")) is bool and isinstance(result.get("scope"), str), "Invalid correction verifier result")
            require(result.get("status") != "pass" or result["structural_pass"] is True, "Conflicting correction pass")
            require(result.get("status") != "fail" or result["structural_pass"] is False, "Conflicting correction failure")
            if code is not None and result["status"] not in {"format_error", "infrastructure_error"}:
                require(result.get("code_sha256", code_hash(code)) == code_hash(code), "Verifier code drift")
                if not contract["synthetic"]:
                    require(result.get("image") == contract["verifier_image"], "Correction verifier image drift")
            verifies += 1
        else:
            require(event["kind"] == "model" and event["role"] == role, "Correction role drift")
            parents = parents_for(candidate, stage, declared, seen)
            require(event["parents"] == parents, "Correction model lineage drift")
            request = event["request"]
            require(event["request_sha256"] == digest(request), "Correction request drift")
            # Catalog content is recoverable from the original recorded request;
            # its digest is checked independently before rebuilding all prompts.
            from .contracts import loads
            catalog = loads(request["messages"][1]["content"])["component_catalog"]
            require(digest(catalog) == contract["catalog_sha256"], "Correction recorded catalog drift")
            expected = correction_request(state, contract)(candidate, {"task_id": tid, "public": state["public_input"]},
                catalog, stage, role, parents, seen, min(trace["limits"]["per_call_tokens"], trace["limits"]["episode_tokens"] - tokens))
            require(request == expected, "Correction request/prefix does not match frozen workflow")
            calls += 1
            if event["status"] == "completed":
                require(isinstance(event.get("content"), str) and event.get("response_sha256") == digest(event["content"])
                        and integer(event.get("output_tokens"), 1), "Correction response drift")
                tokens += event["output_tokens"]
                if not contract["synthetic"]:
                    validate_teacher_reply(event.get("provider_metadata", {}), contract)
            else:
                require(event["status"] == "ambiguous_execution" and event is events[-1], "Unresolved attempted correction")
        seen[stage] = event
    require(trace["usage"] == {"model_calls": calls, "verifier_calls": verifies, "output_tokens": tokens}, "Correction usage mismatch")
    if trace["terminal"]["status"] == "completed":
        require(len(events) == len(GRAPHS[candidate.skeleton]) and "V4" in seen, "Missing final correction execution")
        require(trace["terminal"] == {"status": "completed", "final_stage": "F4", "final_result": seen["V4"]["content"],
                    "final_pass": seen["V4"]["content"]["structural_pass"], "quality_scope": seen["V4"]["content"]["scope"]}, "Correction terminal drift")
        require(all(e["output_tokens"] <= e["request"]["max_tokens"] for e in events if e["kind"] == "model")
                and tokens <= trace["limits"]["episode_tokens"], "Correction output budget exceeded")
    return trace


def inspection_rows(trace):
    """One final-action sample. Private P1/C3 and intermediate code are never labels."""
    final = next((e for e in trace["events"] if e["id"] == "F4" and e.get("status") == "completed"), None)
    if final is None:
        return []
    code = code_from(final["content"])
    if code is None:
        return []
    if trace["target_policy"]["native_format"] == "python_fence" and "```" in code:
        return []  # Cannot form a valid action through this frozen student parser.
    action = native_action(code, trace["target_policy"]["native_format"])
    messages = deepcopy(trace["student_state"]["student_messages"]) + [{"role": "assistant", "content": action}]
    eligible = _eligible(trace)
    return [{"sample_id": digest(messages), "task_id": trace["task_id"], "repeat": trace["repeat"],
             "state_id": trace["state_id"], "stage": "F4", "role": "revise", "synthetic": trace["synthetic"],
             "messages": messages, "assistant_target_only": True, "prefix_preserved": True,
             "loss_mask": {"target_message_index": len(messages) - 1, "prefix_masked": True,
                           "tool_messages_masked": True, "private_teacher_context_excluded": True},
             "student_prefix_sha256": digest(trace["student_state"]["student_messages"]),
             "teacher_request_sha256": final["request_sha256"], "teacher_response_sha256": final["response_sha256"],
             "native_action_sha256": digest(action), "executed_code_sha256": code_hash(code),
             "private_teacher_context_excluded": True, "student_token_audit_required": True,
             "student_target_token_limit": min(trace["student_state"]["remaining_output_tokens"],
                 # The F4 request was bounded by both student limits and teacher allowance.
                 final["request"]["max_tokens"]),
             "eligibility": "structurally_eligible" if eligible else "code_rejected_or_unverified",
             "quality_evidence": trace["terminal"].get("final_result"),
             "note": "Student prefix is preserved; teacher private conditioning is removed. Deterministic native formatting preserves the executed code. Actual student token lengths/mask require collaborator audit. Structural scope is bounded."}]


def export_package(traces, output, contract, bank):
    from .artifacts import source_fingerprint
    validate_bank(bank, contract)
    require(traces, "Empty correction bundle")
    traces = sorted(traces, key=lambda t: (t["state_id"], t["repeat"]))
    slots, roles, rows = set(), Counter(), []
    cid = traces[0]["candidate_id"]
    for trace in traces:
        validate_correction_trace(trace, bank, contract)
        require(trace["candidate_id"] == cid, "Mixed correction candidates")
        slot = (trace["state_id"], trace["repeat"])
        require(slot not in slots, "Duplicate correction slot")
        slots.add(slot)
        roles.update(e["role"] for e in trace["events"] if e["kind"] == "model" and e.get("status") == "completed")
        rows.extend(inspection_rows(trace))
    require(slots == {(s["state_id"], r) for s in bank["states"] for r in range(contract["fit_repeats"])}, "Missing/excess failure-bank collection slots")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    files, trace_files = {}, []
    write(output / "failure-bank.json", bank)
    files["failure-bank.json"] = file_sha(output / "failure-bank.json")
    for i, trace in enumerate(sorted(traces, key=lambda t: (t["state_id"], t["repeat"]))):
        name = f"traces/{i:05d}.json"
        write(output / name, trace)
        files[name] = file_sha(output / name)
        trace_files.append(name)
    path = output / "inspection.jsonl"
    path.write_text("".join(canonical(r) + "\n" for r in rows), encoding="utf-8")
    files[path.name] = file_sha(path)
    manifest = {"version": VERSION, "candidate_id": cid, "synthetic": contract["synthetic"],
                "contract_sha256": digest(contract), "source_sha256": source_fingerprint(), "data_role": "fit",
                "collection_mode": "student_repair", "failure_bank_sha256": bank["bank_sha256"],
                "repair_policy_sha256": digest(contract["repair_policy"]), "fit_task_ids": sorted(contract["fit_task_ids"]),
                "state_task_ids": sorted({s["task_id"] for s in bank["states"]}), "collection_slots": len(slots),
                "teacher_calls_by_role": dict(roles), "model_targets_by_role": {"revise": len(rows)},
                "files": files, "trace_files": trace_files, "inspection_samples": len(rows),
                "unique_inspection_samples": len({r["sample_id"] for r in rows}), "curation_required": True,
                "quality_rule": "Final actual structural pass plus non-failing available task gate; bounded scope. Student tokenizer/mask audit required.",
                "training_targets": "Final teacher correction in student-native format, conditioned on actual FIT student prefix; private teacher DAG excluded.",
                "collection_usage": {key: sum(t["usage"][key] for t in traces) for key in ("model_calls", "verifier_calls", "output_tokens")}}
    manifest["package_sha256"] = digest(manifest)
    write(output / "package.json", manifest)
    return manifest


def audit_curation(receipt, folder, manifest, contract):
    """Validate collaborator's actual tokenizer/mask report; never estimate tokens."""
    from .contracts import loads
    require(receipt.get("failure_bank_sha256") == contract["failure_bank_sha256"]
            and receipt.get("private_teacher_context_excluded") is True
            and receipt.get("tokenizer_sha256") == contract["repair_policy"]["tokenizer_sha256"], "Repair curation bank/tokenizer/privacy mismatch")
    rows = [loads(line) for line in (Path(folder) / "inspection.jsonl").read_text(encoding="utf-8").splitlines()]
    eligible = {}
    for row in rows:
        if row["eligibility"] != "structurally_eligible":
            continue
        sid = row["sample_id"]
        row = deepcopy(row)
        if sid in eligible:
            row["student_target_token_limit"] = min(row["student_target_token_limit"], eligible[sid]["student_target_token_limit"])
        eligible[sid] = row
    counts, selected, coverage = receipt.get("sample_token_counts"), set(), set()
    require(isinstance(counts, list) and (counts or receipt["unique_supervised_tokens"] == 0), "Actual per-sample student token audit required")
    for item in counts:
        require(isinstance(item, dict) and set(item) == {"sample_id", "prefix_tokens", "target_tokens", "assistant_target_only", "target_message_index", "prefix_masked"}, "Unexpected token audit fields")
        sid = item["sample_id"]
        require(sid in eligible and sid not in selected, "Unknown/rejected/duplicate correction training sample")
        selected.add(sid)
        row = eligible[sid]
        require(integer(item["prefix_tokens"], 1) and integer(item["target_tokens"], 1)
                and item["target_tokens"] <= row["student_target_token_limit"]
                and item["prefix_tokens"] + item["target_tokens"] <= contract["repair_policy"]["max_context_tokens"], "Correction exceeds actual student token/context budget")
        require(item["assistant_target_only"] is True and item["prefix_masked"] is True
                and type(item["target_message_index"]) is int and item["target_message_index"] == row["loss_mask"]["target_message_index"],
                "Only the final correction is a target; all earlier assistant/tool/prefix messages must be masked")
        coverage.add(row["task_id"])
    total = sum(i["target_tokens"] for i in counts)
    require(receipt["unique_supervised_tokens"] == total and receipt["supervised_tokens_by_role"] == {"revise": total}
            and set(receipt["coverage"]) == coverage, "Repair curation coverage/unique token accounting mismatch")
    return {"selected_samples": len(selected), "unique_supervised_tokens": total,
            "excluded_or_duplicate_samples": manifest["inspection_samples"] - len(selected)}


def verify_correction_package(folder, manifest, contract):
    from .contracts import read, loads
    require("failure-bank.json" in manifest["files"] and "inspection.jsonl" in manifest["files"], "Missing bank/inspection package evidence")
    bank = validate_bank(read(folder / "failure-bank.json"), contract)
    traces, rows, slots, roles = [], [], set(), Counter()
    require(isinstance(manifest["trace_files"], list) and manifest["trace_files"]
            and len(manifest["trace_files"]) == len(set(manifest["trace_files"])), "Invalid package trace list")
    for name in manifest["trace_files"]:
        require(name in manifest["files"], "Trace omitted from package checksums")
        trace = validate_correction_trace(read(folder / name), bank, contract)
        require(trace["candidate_id"] == manifest["candidate_id"], "Correction package candidate drift")
        slot = (trace["state_id"], trace["repeat"])
        require(slot not in slots, "Duplicate package correction slot")
        slots.add(slot)
        traces.append(trace)
        rows.extend(inspection_rows(trace))
        roles.update(e["role"] for e in trace["events"] if e["kind"] == "model" and e.get("status") == "completed")
    require(slots == {(s["state_id"], r) for s in bank["states"] for r in range(contract["fit_repeats"])}, "Incomplete correction package slots")
    actual_rows = [loads(line) for line in (folder / "inspection.jsonl").read_text(encoding="utf-8").splitlines()]
    require(actual_rows == rows, "Correction inspection does not match actual actions/student prefixes")
    expected = {"repair_policy_sha256": digest(contract["repair_policy"]), "collection_slots": len(slots),
                "state_task_ids": sorted({s["task_id"] for s in bank["states"]}),
                "inspection_samples": len(rows), "unique_inspection_samples": len({r["sample_id"] for r in rows}),
                "teacher_calls_by_role": dict(roles), "model_targets_by_role": {"revise": len(rows)},
                "collection_usage": {key: sum(t["usage"][key] for t in traces) for key in ("model_calls", "verifier_calls", "output_tokens")}}
    require(all(manifest.get(k) == v for k, v in expected.items()), "Correction manifest accounting drift")
