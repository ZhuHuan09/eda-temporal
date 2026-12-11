"""Frozen FIT-only student states. Conversion never calls a model or verifier.

The bank retains actual student prefixes. It does not fabricate a continuation
from a final score, append an inferred tool message, or import development cases.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy

from .contracts import VERSION, canonical, digest, finite, hash_value, integer, require
from .diagnostics import OBS_KEYS, code_hash, extract_code, no_private_fields


COLLECTOR_KEYS = {"student_model", "student_revision", "checkpoint_sha256", "runtime_sha256",
                  "split_manifest_sha256", "tokenizer_sha256", "native_format", "limits", "seed"}
ATTEMPT_KEYS = {"messages", "output_text", "code", "code_sha256", "code_source", "observation",
                "input_tokens", "output_tokens", "finish_reason", "next_messages"}
EPISODE_KEYS = {"data_role", "episode_id", "task_id", "public_input", "status", "attempts"}
STATE_KEYS = {"state_id", "episode_id", "task_id", "task_sha256", "public_input", "attempt_index",
              "student_messages", "failed_output", "failed_code", "failed_code_sha256", "observation",
              "used_calls", "used_output_tokens", "remaining_calls", "remaining_output_tokens"}
BANK_KEYS = {"version", "synthetic", "data_role", "public_only", "collector", "tasks", "source",
             "selection", "states", "statistics", "bank_sha256"}


def validate_messages(messages):
    require(isinstance(messages, list) and messages, "Actual student input prefix required")
    for message in messages:
        require(isinstance(message, dict) and set(message) == {"role", "content"}
                and message["role"] in {"system", "user", "assistant", "tool"}
                and isinstance(message["content"], str), "Only public text role/content prefixes supported")
    require(messages[-1]["role"] in {"user", "tool"}, "Continuation must end at a student response boundary")
    no_private_fields(messages)


def validate_collector(collector):
    require(isinstance(collector, dict) and set(collector) == COLLECTOR_KEYS, "Complete frozen collector identity required")
    for key in ("student_model", "student_revision"):
        require(isinstance(collector[key], str) and collector[key].strip(), "Missing collector " + key)
    for key in ("checkpoint_sha256", "runtime_sha256", "split_manifest_sha256", "tokenizer_sha256"):
        require(hash_value(collector[key]), "Missing collector fingerprint: " + key)
    require(collector["native_format"] in {"json_code", "python_fence", "raw_code"}, "Unsupported student format")
    limits = collector["limits"]
    require(isinstance(limits, dict) and set(limits) == {"calls", "per_call_tokens", "task_tokens"}
            and all(integer(v, 1) for v in limits.values()), "Missing collector budgets")
    require(integer(collector["seed"]), "Collector seed required")
    return collector


def validate_tasks(tasks):
    require(isinstance(tasks, list) and tasks, "Nonempty public fit manifest required")
    no_private_fields(tasks)
    ids = []
    for task in tasks:
        require(isinstance(task, dict) and set(task) == {"task_id", "public"}
                and isinstance(task["task_id"], str) and task["task_id"].startswith("pcbb:"),
                "Training bank accepts only allowlisted public pcbb fit tasks")
        ids.append(task["task_id"])
    require(len(ids) == len(set(ids)), "Duplicate fit task IDs")
    return {task["task_id"]: task for task in tasks}


def _bind_public(messages, public_input):
    """A numeric ID alone cannot bind a historical transcript to a split."""
    from .contracts import loads
    for m in messages:
        if m["role"] != "user":
            continue
        try:
            obj = loads(m["content"])
        except (ValueError, TypeError):
            continue
        choices = [obj]
        if isinstance(obj, dict):
            choices += [obj[k] for k in ("original_task", "public", "task") if k in obj]
        if any(digest(value) == digest(public_input) for value in choices):
            return True
    return False


def transcripts_to_fit_episodes(records):
    """Reuse text chats, explicit per-turn public observations and measured usage.

    No endpoints are inferred. Provider-private reasoning is dropped explicitly;
    native tool_calls or multimodal fields are rejected rather than silently lost.
    A final next_messages prefix must have been exported by the source runtime.
    """
    episodes = []
    allowed = {"data_role", "episode_id", "task_id", "public_input", "status", "messages",
               "observations", "executed_codes", "usage_by_turn", "next_messages"}
    for record in records:
        require(isinstance(record, dict) and set(record) <= allowed and record.get("data_role") == "fit",
                "Chat source must explicitly declare fit; no development/test relabeling")
        normalized = []
        for m in record["messages"]:
            require(isinstance(m, dict) and set(m) <= {"role", "content", "reasoning_content"}
                    and "role" in m and "content" in m, "Unsupported native message fields")
            normalized.append({"role": m["role"], "content": m["content"]})
        positions = [i for i, m in enumerate(normalized) if m["role"] == "assistant"]
        require(positions and positions[0] > 0, "Missing student outputs")
        require(len(record["observations"]) == len(positions)
                and len(record["usage_by_turn"]) == len(positions), "Need actual observations/usage for every turn")
        codes = record.get("executed_codes")
        require(codes is None or len(codes) == len(positions), "Executed code count mismatch")
        attempts = []
        for n, i in enumerate(positions):
            text = normalized[i]["content"]
            code = codes[n] if codes is not None else extract_code(text)
            usage = record["usage_by_turn"][n]
            require(isinstance(usage, dict) and set(usage) <= {"input_tokens", "output_tokens", "finish_reason"}, "Unexpected usage fields")
            # The observed next request is the only automatic continuation source.
            following = (normalized[:positions[n + 1]] if n + 1 < len(positions) else record.get("next_messages"))
            attempts.append({"messages": deepcopy(normalized[:i]), "output_text": text, "code": code,
                "code_sha256": code_hash(code), "code_source": "unavailable" if code is None else "executed" if codes is not None else "extracted",
                "observation": deepcopy(record["observations"][n]), "input_tokens": usage.get("input_tokens"),
                "output_tokens": usage.get("output_tokens"), "finish_reason": usage.get("finish_reason", "unknown"),
                "next_messages": deepcopy(following)})
        episodes.append({k: deepcopy(record[k]) for k in EPISODE_KEYS - {"attempts"}} | {"attempts": attempts})
    return episodes


def _observation(obs):
    require(isinstance(obs, dict) and set(obs) == OBS_KEYS, "Only public source observations accepted")
    require(obs["status"] in {"pass", "fail", "unknown", "infrastructure_error"}, "Invalid observation status")
    require(obs["structural_pass"] is ({"pass": True, "fail": False}.get(obs["status"])), "Conflicting source observation")
    require(isinstance(obs["public_feedback"], str) and isinstance(obs["scope"], str) and obs["scope"], "Public feedback/scope required")


def _continuation(before, output, following, feedback):
    validate_messages(following)
    prefix = before + [{"role": "assistant", "content": output}]
    require(following[:len(prefix)] == prefix and len(following) > len(prefix), "Continuation rewrites the actual student history")
    tail = following[len(prefix):]
    require(all(m["role"] in {"user", "tool"} for m in tail), "Continuation invents student assistant actions")
    require(feedback and any(m["content"] == feedback for m in tail), "Actual visible verifier feedback missing from continuation")


def build_bank(episodes, tasks, collector, *, records_sha256, synthetic=False,
               source_format="normalized_fit_episodes_v1", source_cost=None):
    manifest = validate_tasks(tasks)
    validate_collector(collector)
    require(type(synthetic) is bool and hash_value(records_sha256), "Source identity/mode required")
    require(source_format in {"normalized_fit_episodes_v1", "fit_chat_transcript_v1"}, "Unknown source format")
    require(isinstance(episodes, list) and episodes, "Missing source fit episodes")
    no_private_fields(episodes)
    states, excluded, episode_ids = [], Counter(), set()
    limits = collector["limits"]
    for episode in episodes:
        require(isinstance(episode, dict) and set(episode) == EPISODE_KEYS and episode["data_role"] == "fit", "Only explicit fit episodes accepted")
        eid, tid = episode["episode_id"], episode["task_id"]
        require(isinstance(eid, str) and eid and eid not in episode_ids, "Missing/duplicate source episode ID")
        episode_ids.add(eid)
        require(tid in manifest and digest(episode["public_input"]) == digest(manifest[tid]["public"]), "Source task is outside fit allowlist or public input drifted")
        require(episode["status"] in {"completed", "incomplete"}, "Unknown source episode status")
        attempts = episode["attempts"]
        require(isinstance(attempts, list) and 1 <= len(attempts) <= limits["calls"], "Invalid source attempt count")
        known_tokens, unknown_usage = 0, False
        for n, attempt in enumerate(attempts):
            require(isinstance(attempt, dict) and set(attempt) == ATTEMPT_KEYS, "Unexpected source attempt fields")
            before = attempt["messages"]
            validate_messages(before)
            require(_bind_public(before, episode["public_input"]), "Source prefix lacks verifiable public task binding")
            require(isinstance(attempt["output_text"], str) and isinstance(attempt["finish_reason"], str), "Missing source output")
            code = attempt["code"]
            require(code is None or isinstance(code, str), "Invalid source code")
            require(attempt["code_sha256"] == code_hash(code), "Source code hash mismatch")
            require(attempt["code_source"] in {"executed", "extracted", "unavailable"}
                    and (code is None) == (attempt["code_source"] == "unavailable"), "Invalid code provenance")
            if code is not None:
                require(extract_code(attempt["output_text"]) == code, "Executed code disagrees with student output")
            for key in ("input_tokens", "output_tokens"):
                require(attempt[key] is None or integer(attempt[key]), "Unknown source tokens must be null")
            tokens = attempt["output_tokens"]
            if tokens is None:
                unknown_usage = True
            else:
                require(tokens <= limits["per_call_tokens"], "Source exceeded per-call token budget")
                known_tokens += tokens
            require(known_tokens <= limits["task_tokens"], "Source exceeded task token budget")
            obs = attempt["observation"]
            _observation(obs)
            following = attempt["next_messages"]
            actual_next = attempts[n + 1]["messages"] if n + 1 < len(attempts) else None
            if following is not None:
                _continuation(before, attempt["output_text"], following, obs["public_feedback"])
                require(actual_next is None or following == actual_next, "Exported next prefix disagrees with actual next attempt")
            elif actual_next is not None:
                _continuation(before, attempt["output_text"], actual_next, obs["public_feedback"])
                following = actual_next
            reason = ("not_failed" if obs["status"] != "fail" else
                      "code_not_executed" if not code or attempt["code_source"] != "executed" else
                      "unknown_token_usage" if unknown_usage else
                      "no_remaining_budget" if n + 1 >= limits["calls"] or known_tokens >= limits["task_tokens"] else
                      "no_observed_continuation" if following is None else None)
            if reason:
                excluded[reason] += 1
                continue
            state = {"episode_id": eid, "task_id": tid, "task_sha256": digest(manifest[tid]),
                "public_input": deepcopy(episode["public_input"]), "attempt_index": n,
                "student_messages": deepcopy(following), "failed_output": attempt["output_text"],
                "failed_code": code, "failed_code_sha256": code_hash(code), "observation": deepcopy(obs),
                "used_calls": n + 1, "used_output_tokens": known_tokens,
                "remaining_calls": limits["calls"] - n - 1, "remaining_output_tokens": limits["task_tokens"] - known_tokens}
            state["state_id"] = digest(state)
            states.append(state)
    require(states, "No eligible failed states; export actual continuations and measured token usage")
    cost = source_cost if source_cost is not None else {"gpu_hours": None, "input_tokens": None, "output_tokens": None, "wall_seconds": None}
    require(set(cost) == {"gpu_hours", "input_tokens", "output_tokens", "wall_seconds"}
            and all(v is None or finite(v) for v in cost.values()), "Invalid source inference accounting")
    bank = {"version": VERSION, "synthetic": synthetic, "data_role": "fit", "public_only": True,
            "collector": deepcopy(collector), "tasks": sorted(deepcopy(tasks), key=lambda t: t["task_id"]),
            "source": {"format": source_format, "records_sha256": records_sha256, "reused_rollouts": True, "inference_cost": cost},
            "selection": "all_observed_eligible_failures_v1", "states": sorted(states, key=lambda s: s["state_id"]),
            "statistics": {"source_episodes": len(episodes), "source_attempts": sum(len(e["attempts"]) for e in episodes),
                           "selected_states": len(states), "excluded_attempts": dict(sorted(excluded.items()))}}
    bank["bank_sha256"] = digest(bank)
    return validate_bank(bank)


def validate_bank(bank, contract=None):
    require(isinstance(bank, dict) and set(bank) == BANK_KEYS, "Unexpected/missing bank fields")
    no_private_fields(bank)
    require(bank["version"] == VERSION and bank["data_role"] == "fit" and bank["public_only"] is True
            and type(bank["synthetic"]) is bool, "Only public fit failure banks accepted")
    require(bank["bank_sha256"] == digest({k: v for k, v in bank.items() if k != "bank_sha256"}), "Failure bank checksum mismatch")
    collector = validate_collector(bank["collector"])
    tasks = validate_tasks(bank["tasks"])
    require(bank["selection"] == "all_observed_eligible_failures_v1", "Unknown bank selection")
    source = bank["source"]
    require(isinstance(source, dict) and set(source) == {"format", "records_sha256", "reused_rollouts", "inference_cost"}
            and source["format"] in {"normalized_fit_episodes_v1", "fit_chat_transcript_v1"}
            and hash_value(source["records_sha256"]) and source["reused_rollouts"] is True, "Unknown bank provenance")
    cost = source["inference_cost"]
    require(isinstance(cost, dict) and set(cost) == {"gpu_hours", "input_tokens", "output_tokens", "wall_seconds"}
            and all(v is None or finite(v) for v in cost.values()), "Invalid source cost")
    states, ids = bank["states"], set()
    require(isinstance(states, list) and states, "Empty failure bank")
    for state in states:
        require(isinstance(state, dict) and set(state) == STATE_KEYS, "Unexpected failure state fields")
        require(state["state_id"] == digest({k: v for k, v in state.items() if k != "state_id"})
                and state["state_id"] not in ids, "Duplicate/mismatched failure state")
        ids.add(state["state_id"])
        tid = state["task_id"]
        require(tid in tasks and state["task_sha256"] == digest(tasks[tid])
                and digest(state["public_input"]) == digest(tasks[tid]["public"]), "Failure state public input drift")
        validate_messages(state["student_messages"])
        require(_bind_public(state["student_messages"], state["public_input"]), "Failure state lacks public binding")
        require(isinstance(state["failed_code"], str) and state["failed_code"]
                and state["failed_code_sha256"] == code_hash(state["failed_code"])
                and extract_code(state["failed_output"]) == state["failed_code"], "Failure state code drift")
        _observation(state["observation"])
        require(state["observation"]["status"] == "fail", "Only observed failures enter the state bank")
        messages = state["student_messages"]
        positions = [i for i, m in enumerate(messages) if m["role"] == "assistant"]
        require(positions and messages[positions[-1]]["content"] == state["failed_output"], "Missing actual failed student action")
        require(any(m["content"] == state["observation"]["public_feedback"] for m in messages[positions[-1] + 1:]), "Failure observation missing from student prefix")
        require(integer(state["attempt_index"]) and integer(state["used_calls"], 1)
                and state["used_calls"] == state["attempt_index"] + 1 == len(positions)
                and integer(state["used_output_tokens"], 1)
                and integer(state["remaining_calls"], 1) and integer(state["remaining_output_tokens"], 1)
                and state["used_calls"] + state["remaining_calls"] == collector["limits"]["calls"]
                and state["used_output_tokens"] + state["remaining_output_tokens"] == collector["limits"]["task_tokens"], "Invalid failure-state remaining budgets")
    stats = bank["statistics"]
    require(isinstance(stats, dict) and set(stats) == {"source_episodes", "source_attempts", "selected_states", "excluded_attempts"}
            and integer(stats["source_episodes"], 1) and integer(stats["source_attempts"], 1)
            and stats["selected_states"] == len(states) and isinstance(stats["excluded_attempts"], dict)
            and all(integer(v) for v in stats["excluded_attempts"].values())
            and stats["source_attempts"] == len(states) + sum(stats["excluded_attempts"].values()), "Bank accounting mismatch")
    if contract is not None:
        require(contract["collection_mode"] == "student_repair" and bank["bank_sha256"] == contract["failure_bank_sha256"], "Wrong collection mode/failure bank")
        require(bank["synthetic"] is contract["synthetic"], "Synthetic/live failure bank mismatch")
        require(set(tasks) == set(contract["fit_task_ids"])
                and all(digest(task) == contract["fit_task_sha256"][tid] for tid, task in tasks.items()), "Failure bank fit manifest drift")
        for key, frozen_key in (("student_model", "student_model"), ("student_revision", "student_revision"),
                                ("runtime_sha256", "eval_contract_sha256"), ("split_manifest_sha256", "split_manifest_sha256")):
            require(collector[key] == contract[frozen_key], "Failure bank collector mismatch: " + key)
        require(collector["limits"] == contract["student_eval_limits"], "Failure bank deployment budget drift")
        policy = contract["repair_policy"]
        require(collector["native_format"] == policy["native_format"] and collector["tokenizer_sha256"] == policy["tokenizer_sha256"], "Failure bank action/tokenizer drift")
        require(all(len(canonical(s["student_messages"]).encode()) <= policy["max_prefix_bytes"] for s in states), "Frozen bank prefix exceeds collection limit; rebuild before search")
    return bank
