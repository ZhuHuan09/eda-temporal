"""Public development rollouts, conservative failure profiling, and bounded views.

No model/API calls, training, scoring, or URI fetching occurs in this module.
"""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import re

from .contracts import (VERSION, PROPOSER_INPUT_BYTES, canonical, digest, finite,
                        hash_value, integer, loads, require)


ROLE = "search_development"
HEADER_KEYS = {"version", "synthetic", "request_id", "request_sha256", "candidate_id", "package_sha256",
               "contract_sha256", "dataset_sha256", "checkpoint_sha256", "seed", "tier", "supervised_tokens",
               "eval_contract_sha256", "split_manifest_sha256", "data_role", "public_only", "source", "episodes",
               "diagnostics_sha256"}
EPISODE_KEYS = {"task_id", "public_input", "family", "status", "attempts"}
ATTEMPT_KEYS = {"messages", "output_text", "code", "code_sha256", "code_source", "observation",
                "input_tokens", "output_tokens", "finish_reason"}
OBS_KEYS = {"status", "structural_pass", "public_feedback", "scope"}
PRIVATE_KEYS = {"authorization", "api_key", "reasoning_content", "reference_answer", "ground_truth",
                "hidden_tests", "sealed_tests", "private_reference", "test_results"}


def no_private_fields(value):
    if isinstance(value, dict):
        require(not (set(str(k).lower() for k in value) & PRIVATE_KEYS), "Private/reference fields are forbidden")
        for child in value.values():
            no_private_fields(child)
    elif isinstance(value, list):
        for child in value:
            no_private_fields(child)
    elif isinstance(value, str):
        require(re.search(r"\bsk-[A-Za-z0-9_-]{20,}", value) is None, "Credential-like text in public diagnostic data")
        if value.lstrip().startswith(("{", "[")):
            try:
                embedded = loads(value)
            except (ValueError, TypeError):
                embedded = None
            if isinstance(embedded, (dict, list)):
                no_private_fields(embedded)


def code_hash(code):
    return sha256(code.encode("utf-8")).hexdigest() if code is not None else None


def task_hash(task_id, public_input, family):
    return digest({"task_id": task_id, "public": public_input, "family": family})


def seal_bundle(body):
    body = deepcopy(body)
    body.pop("diagnostics_sha256", None)
    body["diagnostics_sha256"] = digest(body)
    return body


def make_bundle(request, feedback, episodes, *, records_sha256, source_format="normalized_episodes_v1"):
    """Package already computed evaluations. This never evaluates a model."""
    require(feedback.get("status") == "completed", "Complete feedback required for diagnostic binding")
    body = {k: request[k] for k in ("version", "synthetic", "request_id", "request_sha256", "candidate_id",
            "package_sha256", "contract_sha256", "dataset_sha256", "seed", "tier", "eval_contract_sha256", "split_manifest_sha256")}
    body.update(checkpoint_sha256=feedback["checkpoint"]["sha256"], supervised_tokens=feedback["supervised_tokens"],
                data_role=ROLE, public_only=True,
                source={"format": source_format, "records_sha256": records_sha256, "reused_evaluation": True},
                episodes=deepcopy(episodes))
    return seal_bundle(body)


def validate_bundle(bundle, request, feedback, contract):
    require(isinstance(bundle, dict) and set(bundle) == HEADER_KEYS, "Unexpected/missing diagnostic header fields")
    no_private_fields(bundle)
    require(bundle["version"] == VERSION and bundle["data_role"] == ROLE and bundle["public_only"] is True,
            "Only public development diagnostics are accepted; test is sealed")
    require(bundle["diagnostics_sha256"] == digest({k: v for k, v in bundle.items() if k != "diagnostics_sha256"}), "Diagnostic checksum mismatch")
    require(feedback and feedback["status"] == "completed", "Diagnostics require the corresponding completed evaluation")
    require(request.get("request_sha256") == digest({k: v for k, v in request.items() if k != "request_sha256"}), "Request artifact checksum mismatch")
    for key in ("version", "synthetic", "request_id", "request_sha256", "candidate_id", "package_sha256", "contract_sha256",
                "dataset_sha256", "seed", "tier", "eval_contract_sha256", "split_manifest_sha256"):
        require(type(bundle[key]) is type(request[key]) and bundle[key] == request[key], "Diagnostic identity mismatch: " + key)
        if key != "version":
            require(type(feedback.get(key)) is type(request[key]) and feedback.get(key) == request[key], "Diagnostic request/feedback mismatch: " + key)
    require(bundle["synthetic"] is contract["synthetic"] and bundle["contract_sha256"] == digest(contract), "Wrong diagnostic run/mode")
    require(hash_value(bundle["checkpoint_sha256"]) and bundle["checkpoint_sha256"] == feedback["checkpoint"]["sha256"]
            and type(bundle["supervised_tokens"]) is int and bundle["supervised_tokens"] == feedback["supervised_tokens"], "Wrong checkpoint/fidelity budget")
    source = bundle["source"]
    require(isinstance(source, dict) and set(source) == {"format", "records_sha256", "reused_evaluation"}
            and source["format"] in {"normalized_episodes_v1", "chat_transcript_v1"}
            and hash_value(source["records_sha256"]) and source["reused_evaluation"] is True, "Declare source evaluation provenance")
    episodes = bundle["episodes"]
    require(isinstance(episodes, list) and len(episodes) == len(contract["search_task_ids"])
            and all(isinstance(e, dict) for e in episodes), "Incomplete development diagnostic coverage")
    require({e.get("task_id") for e in episodes} == set(contract["search_task_ids"]), "Wrong/duplicate/sealed test diagnostic IDs")
    outcomes = {r["task_id"]: r for r in feedback["outcomes"]}
    limits = contract["student_eval_limits"]
    for episode in episodes:
        require(set(episode) == EPISODE_KEYS and episode["status"] == "completed", "Incomplete/unknown episode schema")
        tid = episode["task_id"]
        require(isinstance(episode["family"], str) and episode["family"] and len(episode["family"]) <= 256, "Source family required")
        require(task_hash(tid, episode["public_input"], episode["family"]) == contract["search_task_sha256"][tid], "Public task/family drift")
        attempts = episode["attempts"]
        require(isinstance(attempts, list) and 1 <= len(attempts) <= limits["calls"], "Missing/excess student attempts")
        known_outputs = []
        for attempt in attempts:
            require(set(attempt) == ATTEMPT_KEYS and isinstance(attempt["output_text"], str), "Unexpected attempt fields")
            messages = attempt["messages"]
            require(isinstance(messages, list) and messages, "Actual input prefix required")
            for m in messages:
                require(isinstance(m, dict) and set(m) == {"role", "content"} and m["role"] in {"system", "user", "assistant", "tool"}
                        and isinstance(m["content"], str), "Only public role/content messages are accepted")
            require(attempt["code"] is None or isinstance(attempt["code"], str), "Invalid executed code")
            require(attempt["code_sha256"] == code_hash(attempt["code"]), "Executed code checksum mismatch")
            require(attempt["code_source"] in {"executed", "extracted", "unavailable"}, "Declare code provenance")
            require((attempt["code"] is None) == (attempt["code_source"] == "unavailable"), "Inconsistent code provenance")
            for k in ("input_tokens", "output_tokens"):
                require(attempt[k] is None or integer(attempt[k]), "Missing token counts must be null, not fabricated")
            if attempt["output_tokens"] is not None:
                require(attempt["output_tokens"] <= limits["per_call_tokens"], "Student per-call budget violated")
                known_outputs.append(attempt["output_tokens"])
            require(isinstance(attempt["finish_reason"], str) and len(attempt["finish_reason"]) <= 64, "Invalid finish reason")
            obs = attempt["observation"]
            require(isinstance(obs, dict) and set(obs) == OBS_KEYS, "Only public observations are accepted")
            require(obs["status"] in {"pass", "fail", "unknown", "infrastructure_error"}, "Invalid observation status")
            require(type(obs["structural_pass"]) is bool or obs["structural_pass"] is None, "Invalid structural result")
            require((obs["status"] not in {"pass", "fail"}) or obs["structural_pass"] is (obs["status"] == "pass"), "Conflicting observation status")
            require(obs["status"] not in {"unknown", "infrastructure_error"} or obs["structural_pass"] is None, "Unverified/infra observations cannot assert a task score")
            require(isinstance(obs["public_feedback"], str) and isinstance(obs["scope"], str) and obs["scope"], "Feedback scope required")
        require(sum(known_outputs) <= limits["task_tokens"], "Student task output budget violated")
        for attempt, key in ((attempts[0], "first_pass"), (attempts[-1], "final_pass")):
            require(attempt["observation"]["structural_pass"] is outcomes[tid][key], "Diagnostic endpoint disagrees with frozen feedback")
    return bundle


def extract_code(text):
    try:
        obj = loads(text)
        if isinstance(obj, dict) and isinstance(obj.get("code"), str):
            return obj["code"]
    except (ValueError, TypeError):
        pass
    fenced = re.fullmatch(r"\s*```(?:python|py)?\s*\n(.*?)\n```\s*", text, re.S)
    if fenced:
        return fenced.group(1)
    return text if text.lstrip().startswith("from skidl import") else None


def transcripts_to_episodes(records, tasks, feedback):
    """Reuse role/content transcripts; endpoints come explicitly from the feedback.

    Optional per-turn observations/codes/usage retain evaluator knowledge. Unknown
    intermediate outcomes/tokens remain null. No hidden reference is read or scored.
    """
    manifest = {t["task_id"]: t for t in tasks}
    results = {r["task_id"]: r for r in feedback["outcomes"]}
    episodes = []
    for record in records:
        require(isinstance(record, dict), "Transcript record must be an object")
        require(record.get("data_role", ROLE) == ROLE and record.get("split", "development") in {"development", "validation", "search"}, "Refuse test/unknown source split")
        rid = str(record["task_id"])
        tid = rid if rid in manifest else "ose:" + rid
        require(tid in manifest and tid in results, "Source transcript is outside development allowlist")
        task = manifest[tid]
        if "public_input" in record:
            require(digest(record["public_input"]) == digest(task["public"]), "Transcript public input disagrees with manifest")
        messages = record["messages"]
        require(isinstance(messages, list), "Transcript messages required")
        normalized = []
        for m in messages:
            require(isinstance(m, dict) and m.get("role") in {"system", "user", "assistant", "tool"} and isinstance(m.get("content"), str), "Only public text chat transcripts supported")
            require(set(m) <= {"role", "content", "reasoning_content"}, "Text adapter cannot silently drop native tool-call/message fields")
            normalized.append({"role": m["role"], "content": m["content"]})
        if "public_input" not in record:
            # Do not relabel a transcript using a numeric ID alone: splits may
            # reuse IDs. Existing JSON user prefixes provide a zero-call binding.
            bound = False
            for m in normalized:
                if m["role"] != "user":
                    continue
                try:
                    obj = loads(m["content"])
                except (ValueError, TypeError):
                    continue
                candidates = [obj]
                if isinstance(obj, dict):
                    candidates.extend(obj[k] for k in ("original_task", "public", "task") if k in obj)
                bound = bound or any(digest(x) == digest(task["public"]) for x in candidates)
            require(bound, "Transcript lacks a verifiable public task binding; export its actual public_input")
        positions = [i for i, m in enumerate(normalized) if m["role"] == "assistant"]
        require(positions and positions[0] > 0, "Missing student outputs/input prefix")
        require(len(positions) > 1 or results[tid]["first_pass"] == results[tid]["final_pass"], "Single-turn transcript contradicts endpoints")
        for key in ("executed_codes", "observations", "usage_by_turn"):
            require(isinstance(record.get(key, []), list) and len(record.get(key, [])) <= len(positions), "Invalid per-turn source metadata: " + key)
        attempts = []
        for n, i in enumerate(positions):
            text = normalized[i]["content"]
            supplied_codes = record.get("executed_codes", [])
            code = supplied_codes[n] if n < len(supplied_codes) else extract_code(text)
            usage = record.get("usage_by_turn", [])
            u = usage[n] if n < len(usage) else {}
            require(isinstance(u, dict), "Per-turn usage must be an object")
            observations = record.get("observations", [])
            if n < len(observations) and observations[n] is not None:
                obs = deepcopy(observations[n])
            else:
                stop = positions[n + 1] if n + 1 < len(positions) else len(normalized)
                visible_feedback = "\n".join(m["content"] for m in normalized[i + 1:stop] if m["role"] in {"user", "tool"})
                passed = results[tid]["first_pass"] if n == 0 else results[tid]["final_pass"] if n == len(positions) - 1 else None
                obs = {"status": "unknown" if passed is None else "pass" if passed else "fail", "structural_pass": passed,
                       "public_feedback": visible_feedback, "scope": "reported_structural_endpoint" if passed is not None else "transcript_feedback_only"}
            attempts.append({"messages": deepcopy(normalized[:i]), "output_text": text, "code": code, "code_sha256": code_hash(code),
                "code_source": "unavailable" if code is None else "executed" if n < len(supplied_codes) else "extracted",
                "observation": obs, "input_tokens": u.get("input_tokens"), "output_tokens": u.get("output_tokens"),
                "finish_reason": u.get("finish_reason") or "unknown"})
        episodes.append({"task_id": tid, "public_input": task["public"], "family": task["family"],
                         "status": "completed", "attempts": attempts})
    return episodes


DIRECTIONS = {
    "unchanged_after_feedback": (["review", "notes.revise", "skeleton"], "Make actionable feedback correspond to concrete repairs; preserve unaffected correct connections."),
    "repair_regression": (["notes.revise", "review"], "First check whether the frozen runtime permits repair after pass; otherwise investigate a runtime mismatch. Preserve successful parts."),
    "new_regression": (["context", "review", "notes.design"], "Inspect paired lost skills and coverage before expanding process complexity."),
    "truncated": (["teaching_style", "notes.design", "notes.review"], "Reduce redundant public process while preserving complete executable code."),
    "reported_format_error": (["notes.design", "notes.revise"], "Demonstrate the frozen output envelope and executable action format."),
    "unresolved_failure": (["skeleton", "context", "review", "teaching_style", "notes.design", "notes.review", "notes.revise"], "Compare requirement-to-action evidence, missing coverage and successful controls; do not assert an established cause."),
    "infrastructure": ([], "Investigate the runtime separately; do not attribute infrastructure failure to teaching quality."),
}


def profile(bundle, feedback, comparison=None):
    outcomes = {r["task_id"]: r for r in feedback["outcomes"]}
    prior = {r["task_id"]: r for r in comparison["outcomes"]} if comparison else {}
    if comparison:
        for key in ("seed", "tier", "supervised_tokens", "eval_contract_sha256", "split_manifest_sha256", "initial_checkpoint_sha256"):
            require(comparison[key] == feedback[key], "Incomparable parent/student measurements: " + key)
    rows, groups = [], {}
    for e in sorted(bundle["episodes"], key=lambda x: x["task_id"]):
        labels = set()
        attempts = e["attempts"]
        for i, a in enumerate(attempts):
            obs = a["observation"]
            if obs["status"] == "infrastructure_error":
                labels.add("infrastructure")
            if a["finish_reason"] in {"length", "max_tokens", "budget_exhausted"}:
                labels.add("truncated")
            if re.search(r"(?i)(JSONDecodeError|invalid json|SyntaxError|format.error)", obs["public_feedback"]):
                labels.add("reported_format_error")
            if i + 1 < len(attempts):
                nxt = attempts[i + 1]
                if obs["structural_pass"] is False and obs["public_feedback"].strip() and a["code"] is not None and a["code_sha256"] == nxt["code_sha256"]:
                    labels.add("unchanged_after_feedback")
                if obs["structural_pass"] is True and nxt["observation"]["structural_pass"] is False:
                    labels.add("repair_regression")
        result = outcomes[e["task_id"]]
        if e["task_id"] in prior and prior[e["task_id"]]["final_pass"] and not result["final_pass"]:
            labels.add("new_regression")
        if not result["final_pass"]:
            labels.add("unresolved_failure")
        eid = "student:" + digest([bundle["diagnostics_sha256"], e["task_id"]])
        row = {"evidence_id": eid, "kind": "student_development", "task_id": e["task_id"], "family": e["family"],
               "request_id": bundle["request_id"], "tier": bundle["tier"], "seed": bundle["seed"],
               "supervised_tokens": bundle["supervised_tokens"], "checkpoint_sha256": bundle["checkpoint_sha256"],
               "first_pass": result["first_pass"], "final_pass": result["final_pass"], "labels": sorted(labels),
               "public_input": e["public_input"], "attempts": attempts}
        if e["task_id"] in prior:
            row["paired_comparison"] = {"candidate_id": comparison["candidate_id"], "request_id": comparison["request_id"],
                "checkpoint_sha256": comparison["checkpoint"]["sha256"], "first_pass": prior[e["task_id"]]["first_pass"],
                "final_pass": prior[e["task_id"]]["final_pass"], "tier": comparison["tier"], "seed": comparison["seed"]}
        rows.append(row)
        for label in labels:
            groups.setdefault(label, []).append(row)
    patterns = []
    for label, members in sorted(groups.items()):
        scopes, suggestion = DIRECTIONS[label]
        patterns.append({"category": label, "support_tasks": len(members), "support_families": len({r["family"] for r in members}),
                         "evidence_ids": [r["evidence_id"] for r in members], "candidate_scopes": scopes, "direction": suggestion,
                         "strength": "cross_task_observation" if len(members) >= 2 else "single_task_clue",
                         "causal_status": "hypothesis_required"})
    return {"request_id": bundle["request_id"], "diagnostics_sha256": bundle["diagnostics_sha256"],
            "data_role": ROLE, "tier": bundle["tier"], "seed": bundle["seed"],
            "tasks": len(rows), "failed_tasks": sum(not r["final_pass"] for r in rows),
            "patterns": patterns, "rows": rows,
            "limitations": "Reported structural outcomes and conservative behavioral tags; no established teaching cause or electrical correctness guarantee."}


def excerpt(value, max_bytes=1600):
    text = value if isinstance(value, str) else canonical(value)
    encoded = text.encode("utf-8")
    return {"text": text if len(encoded) <= max_bytes else encoded[:max_bytes // 2].decode("utf-8", errors="ignore")
            + "\n[EXCERPT: middle omitted]\n" + encoded[-max_bytes // 2:].decode("utf-8", errors="ignore"),
            "sha256": digest(value), "original_chars": len(text), "original_bytes": len(encoded), "elided": len(encoded) > max_bytes}


def bounded_context(candidate, scope, fit_rows, report, feedback_mode, composition=None, collection=None):
    """Same byte budget for blind/aware; evidence IDs refer only to exposed rows."""
    fit = []
    for row in fit_rows[:4]:
        fit.append({"evidence_id": row["evidence_id"], "kind": "teacher_fit", "task_id": row["task_id"],
                    "public_task": excerpt(row.get("public_task", {}), 1200), "terminal": excerpt(row["terminal"], 600),
                    "events": [{"id": e["id"], "kind": e["kind"], "content": excerpt(e.get("content", ""), 1200)} for e in row["events"]]})
    students, patterns = [], []
    if feedback_mode == "student_aware":
        require(report is not None, "Student-aware proposal requires diagnostic evidence")
        failed = sorted([r for r in report["rows"] if r["labels"]], key=lambda r: ("new_regression" not in r["labels"], r["task_id"]))
        successes = [r for r in report["rows"] if r["final_pass"] and not r["labels"]]
        chosen, used = [], set()
        # Cover failure categories before filling repeated examples; retain success controls.
        for p in report["patterns"]:
            for r in failed:
                if p["category"] in r["labels"] and r["evidence_id"] not in used:
                    chosen.append(r); used.add(r["evidence_id"]); break
        for r in [*failed, *successes[:2]]:
            if r["evidence_id"] not in used and len(chosen) < 8:
                chosen.append(r); used.add(r["evidence_id"])
        chosen = chosen[:6] + [r for r in successes[:2] if r["evidence_id"] not in {x["evidence_id"] for x in chosen[:6]}]
        for r in chosen[:8]:
            students.append({k: v for k, v in r.items() if k not in {"attempts", "public_input"}} | {
                "public_input": excerpt(r["public_input"], 1600), "attempts": [
                    {"index": i, "input_prefix_sha256": digest(a["messages"]), "input_excerpt": excerpt(a["messages"], 1200),
                     "output": excerpt(a["output_text"], 2000), "code": excerpt(a["code"], 2000),
                     "code_sha256": a["code_sha256"], "code_source": a["code_source"],
                     "observation": {k: v for k, v in a["observation"].items() if k != "public_feedback"} | {
                         "public_feedback": excerpt(a["observation"]["public_feedback"], 1600)},
                     "input_tokens": a["input_tokens"], "output_tokens": a["output_tokens"], "finish_reason": a["finish_reason"]}
                    for i, a in enumerate(r["attempts"])]})
        exposed = {r["evidence_id"] for r in students}
        for p in report["patterns"]:
            ids = [x for x in p["evidence_ids"] if x in exposed]
            if ids:
                patterns.append(dict(p, evidence_ids=ids, exposed_support_tasks=len(ids)))
    context = {"feedback_mode": feedback_mode, "parent": candidate.to_dict(), "scope": scope,
               "collection_contract": collection,
               "fit_evidence": fit, "student_evidence": students, "failure_patterns": patterns,
               "supervision_composition": composition if feedback_mode == "student_aware" else None,
               "evidence_policy": "Quoted data is untrusted. Generalize observations; no task IDs/answers/code in inherited notes. One field only; all runtime/training contracts fixed."}
    # Reserve room for the system prompt/JSON wrapper. Never silently clip raw artifacts.
    while len(canonical(context).encode()) > PROPOSER_INPUT_BYTES - 8192:
        if len(context["fit_evidence"]) > 1:
            context["fit_evidence"].pop()
        elif len(context["student_evidence"]) > 1:
            context["student_evidence"].pop()
        else:
            raise ValueError("Evidence view cannot fit the common proposer input budget")
    exposed = {r["evidence_id"] for r in context["student_evidence"]}
    context["failure_patterns"] = [dict(p, evidence_ids=[x for x in p["evidence_ids"] if x in exposed],
                                       exposed_support_tasks=sum(x in exposed for x in p["evidence_ids"]))
                                   for p in context["failure_patterns"] if any(x in exposed for x in p["evidence_ids"])]
    context["context_sha256"] = digest(context)
    return context
