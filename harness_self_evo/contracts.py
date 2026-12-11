"""Strict, portable contracts. Runtime JSON artifacts are deliberately untracked."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from hashlib import sha256
from pathlib import Path
import json
import math
import re
from urllib.parse import urlsplit


VERSION = "pcb-self-evo-1.3"
PROPOSER_INPUT_BYTES = 98304
PROPOSER_OUTPUT_TOKENS = 2048
OFFICIAL_TEACHER = {
    "api_base": "https://api.deepseek.com",
    "requested_model": "deepseek-flash",
    "served_model": "deepseek-flash",
}
SKELETONS = ("plan_then_repair", "independent_candidates", "sequential_repair")
REVIEWS = ("narrative", "evidence_bound")
CONTEXTS = ("all_allowed_ancestors", "focused_artifacts")
STYLES = ("concise", "diagnostic")
SCOPES = ("skeleton", "review", "context", "teaching_style",
          "notes.design", "notes.review", "notes.revise")


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return sha256(canonical(value).encode()).hexdigest()


def file_sha(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def loads(value):
    def unique(pairs):
        out = {}
        for k, v in pairs:
            require(k not in out, "Duplicate JSON key")
            out[k] = v
        return out
    return json.loads(value, object_pairs_hook=unique,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError("Nonfinite JSON")))


def read(path):
    return loads(Path(path).read_text(encoding="utf-8-sig"))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def integer(value, minimum=0):
    return type(value) is int and value >= minimum


def hash_value(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def finite(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


@dataclass(frozen=True)
class Candidate:
    skeleton: str = SKELETONS[0]
    review: str = "evidence_bound"
    context: str = CONTEXTS[0]
    teaching_style: str = "concise"
    notes: dict = field(default_factory=lambda: dict(design="", review="", revise=""))

    def __post_init__(self):
        for name, allowed in (("skeleton", SKELETONS), ("review", REVIEWS),
                              ("context", CONTEXTS), ("teaching_style", STYLES)):
            require(getattr(self, name) in allowed, "Unknown candidate " + name)
        require(isinstance(self.notes, dict) and set(self.notes) == {"design", "review", "revise"}, "Invalid note slots")
        for note in self.notes.values():
            require(isinstance(note, str) and len(note.encode()) <= 2048 and len(note.split()) <= 128, "Note too long")
            require(not re.search(r"(?i)(?:\b(?:pcbb|ose):|\bP\d+\b|```|\b(?:import|exec|eval)\s*\(|sk-[a-z0-9]{12})", note),
                    "Task-specific/code/credential-like note; review before use")

    def to_dict(self):
        return asdict(self)

    @property
    def id(self):
        return digest({"compiler": VERSION, "genome": self.to_dict()})

    @classmethod
    def from_dict(cls, obj):
        require(isinstance(obj, dict) and set(obj) == {"skeleton", "review", "context", "teaching_style", "notes"},
                "Candidate must contain exactly the genome fields")
        return cls(**obj)

    def mutate(self, scope, value):
        require(scope in SCOPES, "Unknown mutation scope")
        obj = self.to_dict()
        if scope.startswith("notes."):
            obj["notes"][scope.split(".")[1]] = value
        else:
            obj[scope] = value
        candidate = Candidate.from_dict(obj)
        require(candidate.id != self.id, "Mutation did not change candidate")
        return candidate


def teacher_provider(profile=None):
    """Return the exact API route and the expected request and response model IDs."""
    if profile is None:
        return dict(OFFICIAL_TEACHER)
    require(isinstance(profile, dict) and set(profile) == set(OFFICIAL_TEACHER),
            "Teacher profile requires api_base, requested_model and served_model")
    url = profile["api_base"]
    require(isinstance(url, str) and url and not any(c.isspace() or ord(c) < 32 for c in url),
            "Invalid teacher API base")
    base = url.rstrip("/")
    parts = urlsplit(base)
    require(parts.scheme == "https" and parts.hostname and parts.username is None and parts.password is None
            and not parts.query and not parts.fragment and parts.path in ("", "/v1")
            and parts.geturl() == base, "Teacher API base must be an HTTPS origin or its /v1 route")
    for field in ("requested_model", "served_model"):
        value = profile[field]
        require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9._:/-]{1,128}", value),
                "Invalid teacher model ID")
    return dict(profile, api_base=base)


def validate_teacher_reply(metadata, contract):
    expected = teacher_provider(contract.get("teacher_provider"))
    require(metadata.get("served_model") == expected["served_model"], "Teacher identity drift")
    for field in ("api_base", "requested_model"):
        if "teacher_provider" in contract or field in metadata:
            require(metadata.get(field) == expected[field], "Teacher route or request model drift")


def validate_contract(c):
    """No inferred student revision or fabricated frozen fingerprint."""
    allowed = {"version", "synthetic", "student_model", "student_revision", "initial_checkpoint_sha256", "train_recipe_sha256",
               "curation_policy_sha256", "eval_contract_sha256", "split_manifest_sha256", "mask_template_sha256",
               "budget_tokens", "seeds", "fit_task_ids", "catalog_sha256", "verifier_image", "fit_repeats", "fit_task_sha256",
               "fit_limits", "search_task_ids", "objective", "search_task_sha256", "feedback_mode", "development_feedback",
               "student_eval_limits", "fidelity", "resume_supported", "search_seed",
               "collection_mode", "failure_bank_sha256", "repair_policy", "teacher_provider"}
    require(isinstance(c, dict) and set(c) <= allowed, "Unexpected search contract fields; sealed-test material is forbidden")
    require(c.get("version") == VERSION and type(c.get("synthetic")) is bool, "Wrong run version/mode")
    if "teacher_provider" in c:
        require(c["teacher_provider"] == teacher_provider(c["teacher_provider"]), "Freeze the canonical teacher provider")
    for key in ("initial_checkpoint_sha256", "train_recipe_sha256", "curation_policy_sha256",
                "eval_contract_sha256", "split_manifest_sha256", "mask_template_sha256", "catalog_sha256"):
        require(hash_value(c.get(key)), "Missing frozen hash: " + key)
    require(isinstance(c.get("student_model"), str) and c["student_model"].strip(), "Student model required")
    require(isinstance(c.get("student_revision"), str) and c["student_revision"].strip(), "Student revision required")
    if not c["synthetic"]:
        require(not any(x in (c["student_model"] + c["student_revision"]).upper() for x in ("FILL", "DEMO", "PLACEHOLDER")), "Unresolved student identity")
    require(integer(c.get("budget_tokens"), 8) and c["budget_tokens"] % 8 == 0, "B must be positive and divisible by 8")
    seeds = c.get("seeds", [])
    require(isinstance(seeds, list) and len(seeds) >= 2 and all(integer(x) for x in seeds) and len(set(seeds)) == len(seeds),
            "At least two distinct training/repeat seeds required")
    for key, prefix in (("fit_task_ids", "pcbb:"), ("search_task_ids", "ose:")):
        ids = c.get(key)
        require(isinstance(ids, list) and ids and len(set(ids)) == len(ids)
                and all(isinstance(x, str) and x.startswith(prefix) for x in ids), "Invalid " + key)
    require(c.get("objective") in {"teach", "solve", "random_parent_teach"}, "Unknown selection objective")
    require(c.get("feedback_mode") in {"student_aware", "blind"}, "Declare student_aware or blind feedback mode")
    require(c.get("objective") != "solve" or c["feedback_mode"] == "blind", "Solve control uses the blind proposer")
    require(c.get("development_feedback") is True, "Explicit development-feedback permission required")
    require(isinstance(c.get("search_task_sha256"), dict) and set(c["search_task_sha256"]) == set(c["search_task_ids"])
            and all(hash_value(x) for x in c["search_task_sha256"].values()), "Freeze public development task hashes")
    limits = c.get("student_eval_limits", {})
    require(set(limits) == {"calls", "per_call_tokens", "task_tokens"} and all(integer(x, 1) for x in limits.values()), "Freeze student evaluation limits")
    require(not any(k in c for k in ("test_task_ids", "test_results", "sealed_test_task_ids", "hidden_references")), "Sealed test material is not part of a search contract")
    require(isinstance(c.get("fit_task_sha256"), dict) and set(c["fit_task_sha256"]) == set(c["fit_task_ids"])
            and all(hash_value(x) for x in c["fit_task_sha256"].values()), "Frozen per-task input hashes required")
    require(isinstance(c.get("fit_limits"), dict) and set(c["fit_limits"]) == set(c["fit_task_ids"]), "Frozen per-task collection limits required")
    require(integer(c.get("fit_repeats"), 1), "Frozen fit repeat count required")
    for limits in c["fit_limits"].values():
        require(set(limits) == {"per_call_tokens", "episode_tokens"} and all(integer(v, 1) for v in limits.values()), "Invalid task limits")
    require(isinstance(c.get("verifier_image"), str) and re.fullmatch(r"sha256:[a-f0-9]{64}", c["verifier_image"]), "Frozen PCBBench image required")
    require(c.get("fidelity") in {"full", "calibrate", "screen"}, "Unknown fidelity policy")
    require(type(c.get("resume_supported")) is bool, "Explicit resume capability required")
    if c["fidelity"] == "screen":
        require(c["resume_supported"], "Screen mode requires audited continuation support")
    require(integer(c.get("search_seed")), "search_seed required")
    require(c.get("collection_mode") in {"autonomous", "student_repair"}, "Freeze collection_mode")
    if c["collection_mode"] == "autonomous":
        require(c.get("failure_bank_sha256") is None and c.get("repair_policy") is None,
                "Autonomous collection cannot use a student failure bank")
    else:
        require(hash_value(c.get("failure_bank_sha256")), "Freeze failure bank before initializing repair search")
        policy = c.get("repair_policy")
        require(isinstance(policy, dict) and set(policy) == {"kind", "max_prefix_bytes", "max_context_tokens", "native_format", "tokenizer_sha256"},
                "Freeze complete repair policy")
        require(policy["kind"] == "post_failure_continuation_v1", "Unknown correction policy")
        require(policy["native_format"] in {"json_code", "python_fence", "raw_code"}, "Unsupported student action format")
        require(hash_value(policy["tokenizer_sha256"]) and integer(policy["max_context_tokens"], 1)
                and integer(policy["max_prefix_bytes"], 1) and policy["max_prefix_bytes"] <= 196608,
                "Invalid student tokenizer/context limits")
    return c


def validate_outcomes(rows, task_ids):
    require(isinstance(rows, list) and len(rows) == len(task_ids), "Incomplete outcome count")
    require({r.get("task_id") for r in rows} == set(task_ids), "Wrong/duplicate/test task IDs")
    for r in rows:
        require(set(r) == {"task_id", "status", "first_pass", "final_pass"}, "Unexpected outcome fields; no test/answer payloads")
        require(r.get("status") == "completed" and type(r.get("first_pass")) is bool
                and type(r.get("final_pass")) is bool, "Incomplete or invalid task outcomes")
    return sum(r["final_pass"] for r in rows)
