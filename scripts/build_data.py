"""Build task manifests, fingerprints and normalized OSE development episodes from packaged sources.

Zero model / verifier / training / network calls. Reads only files inside this package.
Idempotent: re-running rewrites identical bytes. ``--check`` recomputes and compares without writing.

Outputs
  data/pcbbench/fit-tasks.json          {"data_role":"fit","tasks":[{task_id,public}]}
                                        62 PCBBench tasks in the exact shape ``collect`` expects.
  data/ose/development-tasks.json       {"data_role":"search_development","tasks":[{task_id,public,family}]}
                                        45 frozen OSE development tasks for ``convert-diagnostics --tasks``.
  data/ose/student-dev-episodes.json    {"data_role":"search_development","episodes":[...]}
                                        round-00 student conversations in the normalized episode schema, i.e. the
                                        ``--records --format normalized`` input of ``convert-diagnostics``.
  data/ose/student-dev-provenance.json  per-task verdicts, conventions and counts behind the episodes.
  data/fingerprints.json                catalog_sha256 / fit_task_sha256 / search_task_sha256 for a contract.

The 120 sealed OSE test tasks are not in this package and are never read. Development task specs are
recovered from the public prompt of each archived student conversation, not from the 165-task file.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harness_self_evo.contracts import canonical, digest, loads, read, require, write  # noqa: E402
from harness_self_evo.diagnostics import (ATTEMPT_KEYS, EPISODE_KEYS, OBS_KEYS, ROLE, code_hash,  # noqa: E402
                                          extract_code, no_private_fields, task_hash)

FIT_TASKS = "data/pcbbench/fit-tasks.json"
DEV_TASKS = "data/ose/development-tasks.json"
DEV_EPISODES = "data/ose/student-dev-episodes.json"
DEV_PROVENANCE = "data/ose/student-dev-provenance.json"
FINGERPRINTS = "data/fingerprints.json"
EXAMPLES = "examples/round-00/student-dev"
OUTPUTS = (FIT_TASKS, DEV_TASKS, DEV_EPISODES, DEV_PROVENANCE, FINGERPRINTS)


def build_fit_tasks(root):
    rows = read(root / "data/pcbbench/tasks.json")
    require(isinstance(rows, list) and rows, "data/pcbbench/tasks.json must be a nonempty list")
    tasks = []
    for row in rows:
        require(isinstance(row, dict) and isinstance(row.get("Id"), str) and row["Id"].isdigit(),
                "Every PCBBench task needs a numeric string Id")
        tasks.append({"task_id": "pcbb:" + row["Id"], "public": row})
    tasks.sort(key=lambda t: int(t["task_id"].split(":")[1]))
    require(len({t["task_id"] for t in tasks}) == len(tasks), "Duplicate PCBBench task IDs")
    lines = (root / "data/pcbbench/benchmark.tsv").read_text(encoding="utf-8").splitlines()[1:]
    tsv_ids = {line.split("\t", 1)[0] for line in lines if line.strip()}
    require(tsv_ids == {t["public"]["Id"] for t in tasks}, "tasks.json and benchmark.tsv disagree on task IDs")
    return {"data_role": "fit", "tasks": tasks}


def _validate_episode(episode, budget):
    """Mirror the checks convert-diagnostics will apply, minus those needing a real request/feedback."""
    require(set(episode) == EPISODE_KEYS and episode["status"] == "completed", "Bad episode schema")
    require(isinstance(episode["family"], str) and episode["family"], "family required")
    attempts = episode["attempts"]
    require(1 <= len(attempts) <= 3, "Archive allows at most three student attempts")
    known = 0
    for attempt in attempts:
        require(set(attempt) == ATTEMPT_KEYS, "Bad attempt schema")
        messages = attempt["messages"]
        require(messages and messages[-1]["role"] in {"user", "tool"}, "Prefix must end at a student response boundary")
        for m in messages:
            require(set(m) == {"role", "content"} and m["role"] in {"system", "user", "assistant", "tool"}
                    and isinstance(m["content"], str), "Only role/content messages")
        code = attempt["code"]
        require(attempt["code_sha256"] == code_hash(code), "Code hash mismatch")
        require(attempt["code_source"] in {"executed", "extracted", "unavailable"}
                and (code is None) == (attempt["code_source"] == "unavailable"), "Inconsistent code provenance")
        if attempt["output_tokens"] is not None:
            require(attempt["output_tokens"] <= budget["per_call"], "Per-call budget violated")
            known += attempt["output_tokens"]
        obs = attempt["observation"]
        require(set(obs) == OBS_KEYS and obs["status"] in {"pass", "fail"}
                and obs["structural_pass"] is (obs["status"] == "pass"), "Conflicting observation")
        require(isinstance(obs["public_feedback"], str) and obs["public_feedback"] and isinstance(obs["scope"], str),
                "Feedback/scope required")
    require(known <= budget["per_episode"], "Episode budget violated")
    no_private_fields(episode)


def build_development(root):
    folder = root / EXAMPLES
    results = {r["task_id"]: r for r in read(folder / "per-episode-results.json")}
    episodes, tasks, verdicts = [], [], []
    names = sorted((folder / "episodes").iterdir(), key=lambda p: int(p.name.rsplit("-ose", 1)[1]))
    for ep in names:
        trace = read(ep / "trace.json")
        msgs = trace["messages"]
        require(len(msgs) >= 3 and msgs[0]["role"] == "system" and msgs[1]["role"] == "user",
                ep.name + ": unexpected message layout")
        require(all(set(m) == {"role", "content"} for m in msgs), ep.name + ": only role/content messages are supported")
        user = loads(msgs[1]["content"])
        require(isinstance(user, dict) and set(user) == {"original_task", "component_catalog"},
                ep.name + ": the user prompt is not the public task binding")
        original = user["original_task"]
        require(isinstance(original.get("Id"), str) and original["Id"].isdigit(), ep.name + ": bad task Id")
        tid = "ose:" + original["Id"]
        per = results.get(int(original["Id"]))
        require(per is not None and per["valid"] is True, tid + ": no valid per-episode result")
        result = trace["result"]
        budget = result["job"]["budget"]
        turns = result["turns"]
        positions = [i for i, m in enumerate(msgs) if m["role"] == "assistant"]
        require(len(positions) == len(turns) == per["response_count"], tid + ": turns/messages/response_count disagree")
        last = len(turns) - 1
        attempts, official, format_errors = [], [], 0
        for n, i in enumerate(positions):
            text = msgs[i]["content"]
            code = extract_code(text)
            verdict = turns[n]["score"].get("official") or {}
            if "passed" not in verdict:
                # The runtime could not parse/execute the student output ({"status": "format_error"}); the
                # attempt did not pass and the runtime's endpoint bookkeeping counts it as a failure.
                require(verdict.get("status") == "format_error", tid + f": unexpected official verdict {verdict}")
                passed, scope = False, "runtime_format_error"
                official.append(False)
                format_errors += 1
            else:
                official.append(bool(verdict["passed"]))
                if n == 0:
                    # Endpoints follow the runtime's own recorded verdicts (official pass AND non-empty circuit).
                    passed, scope = bool(per["first_pass"]), "runtime_reported_endpoint"
                elif n == last:
                    passed, scope = bool(per["nonempty_official_pass"]), "runtime_reported_endpoint"
                else:
                    passed, scope = official[-1], "runtime_official_structural"
            following = msgs[i + 1] if i + 1 < len(msgs) else None
            if following is not None and following["role"] in {"user", "tool"}:
                feedback = following["content"]  # the actual message the student saw next
            else:
                # The episode ended here, so the student never saw a next message; keep the runtime's score object.
                feedback = "Verifier feedback: " + canonical(turns[n]["score"])
            usage = turns[n].get("usage") or {}
            attempts.append({"messages": [{"role": m["role"], "content": m["content"]} for m in msgs[:i]],
                             "output_text": text, "code": code, "code_sha256": code_hash(code),
                             "code_source": "unavailable" if code is None else "extracted",
                             "observation": {"status": "pass" if passed else "fail", "structural_pass": passed,
                                             "public_feedback": feedback, "scope": scope},
                             "input_tokens": usage.get("prompt_tokens"), "output_tokens": usage.get("completion_tokens"),
                             "finish_reason": "unknown"})
        episode = {"task_id": tid, "public_input": original, "family": original["Type"],
                   "status": "completed", "attempts": attempts}
        _validate_episode(episode, {"per_call": budget["per_call"], "per_episode": budget["per_episode"]})
        episodes.append(episode)
        tasks.append({"task_id": tid, "public": original, "family": original["Type"]})
        verdicts.append({"task_id": tid, "attempts": len(attempts), "official_pass_by_turn": official,
                         "format_error_turns": format_errors,
                         "first_pass": bool(per["first_pass"]), "final_nonempty_pass": bool(per["nonempty_official_pass"]),
                         "episode_state": per["state"], "codes_extracted": sum(a["code"] is not None for a in attempts),
                         "endpoint_differs_from_official": bool(per["first_pass"]) != official[0]
                         or bool(per["nonempty_official_pass"]) != official[-1]})
    tasks.sort(key=lambda t: int(t["task_id"].split(":")[1]))
    provenance = {
        "source": EXAMPLES, "source_role": "frozen Open-Schematics-Eval development split; sealed test never read",
        "adapter": "student-dev trace {messages, result} -> normalized episode schema (diagnostics.ATTEMPT_KEYS)",
        "episodes_sha256": digest(episodes),
        "conventions": {
            "structural_pass_first_attempt": "per-episode-results.json first_pass",
            "structural_pass_final_attempt": "per-episode-results.json nonempty_official_pass (official pass AND non-empty circuit)",
            "structural_pass_intermediate": "turns[n].score.official.passed (non-empty check not available per turn)",
            "format_error_turns": "official == {\"status\": \"format_error\"}: recorded as status=fail / structural_pass=false / scope=runtime_format_error",
            "public_feedback": "actual next user/tool message; for the final attempt the runtime's own score object, never shown to the student",
            "code_source": "extracted from the JSON {\"code\":...} student output; the runtime's executed code is not in the archive",
            "finish_reason": "unknown (not recorded per turn in the archive)",
            "limits": {"calls": 3, "per_call_tokens": 32768, "task_tokens": 49152},
        },
        "counts": {"episodes": len(episodes), "first_pass": sum(v["first_pass"] for v in verdicts),
                   "final_nonempty_pass": sum(v["final_nonempty_pass"] for v in verdicts),
                   "endpoint_differs_from_official": sum(v["endpoint_differs_from_official"] for v in verdicts),
                   "format_error_turns": sum(v["format_error_turns"] for v in verdicts),
                   "attempts": sum(v["attempts"] for v in verdicts),
                   "codes_unavailable": sum(v["attempts"] - v["codes_extracted"] for v in verdicts)},
        "tasks": verdicts,
        "usage_note": "convert-diagnostics binds these episodes to a real request.json/feedback.json of the same "
                      "evaluation (checkpoint, seed, tier and first/final outcomes are cross-checked); a new search "
                      "needs the collaborator's new export, which this adapter shows how to normalize.",
    }
    return {"data_role": ROLE, "tasks": tasks}, {"data_role": ROLE, "episodes": episodes}, provenance


def build_fingerprints(root, fit, dev):
    return {"catalog_sha256": digest(read(root / "data/catalog/component.json")),
            "fit_task_sha256": {t["task_id"]: digest(t) for t in fit["tasks"]},
            "search_task_sha256": {t["task_id"]: task_hash(t["task_id"], t["public"], t["family"]) for t in dev["tasks"]},
            "note": "Copy catalog_sha256, fit_task_sha256 and search_task_sha256 into the search contract. "
                    "Hashes use harness_self_evo canonical JSON; fit_task_sha256[t] == digest(task object)."}


def build_all(root):
    fit = build_fit_tasks(root)
    dev_tasks, dev_episodes, provenance = build_development(root)
    return {FIT_TASKS: fit, DEV_TASKS: dev_tasks, DEV_EPISODES: dev_episodes,
            DEV_PROVENANCE: provenance, FINGERPRINTS: build_fingerprints(root, fit, dev_tasks)}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--check", action="store_true", help="Recompute and compare with the files on disk; write nothing")
    a = p.parse_args(argv)
    built = build_all(ROOT)
    if a.check:
        status = {rel: (ROOT / rel).is_file() and read(ROOT / rel) == value for rel, value in built.items()}
        ok = all(status.values())
        print(json.dumps({"check": ok, "outputs": status}, ensure_ascii=False, indent=2))
        return 0 if ok else 1
    for rel, value in built.items():
        write(ROOT / rel, value)
    print(json.dumps({"written": list(built), "fit_tasks": len(built[FIT_TASKS]["tasks"]),
                      "development_tasks": len(built[DEV_TASKS]["tasks"]),
                      "episodes": len(built[DEV_EPISODES]["episodes"]),
                      "counts": built[DEV_PROVENANCE]["counts"], "model_calls": 0, "training_runs": 0},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
