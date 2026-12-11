"""Persistent ask/tell controller. It never launches a student training job."""
from __future__ import annotations

from itertools import combinations
from pathlib import Path
import json
import random
import shutil
import sqlite3

from .artifacts import source_fingerprint, verify_package
from .contracts import (Candidate, VERSION, canonical, digest, finite, hash_value,
                        integer, require, validate_contract, validate_outcomes, write)
from .diagnostics import bounded_context, profile, validate_bundle


TIERS = {"short": 8, "medium": 2, "full": 1}


class Controller:
    def __init__(self, folder, contract=None):
        self.folder = Path(folder)
        if contract is not None:
            validate_contract(contract)
            self.folder.mkdir(parents=True, exist_ok=False)
            frozen = self.folder / "source" / "harness_self_evo"
            frozen.mkdir(parents=True)
            for path in Path(__file__).parent.glob("*.py"):
                shutil.copy2(path, frozen / path.name)
            write(self.folder / "frozen-contract.json", contract)
        require(self.folder.is_dir(), "Initialize run first")
        self._lock = (self.folder / "coordinator.lock").open("a+b")
        self._lock.seek(0, 2)
        if self._lock.tell() == 0:
            self._lock.write(b"0")
            self._lock.flush()
        self._lock.seek(0)
        try:
            import os
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self._lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._lock.close()
            raise ValueError("Another coordinator holds this run; do not dispatch twice") from None
        self.db = sqlite3.connect(self.folder / "state.sqlite", timeout=30)
        self.db.execute("CREATE TABLE IF NOT EXISTS records (kind TEXT, id TEXT, body TEXT, PRIMARY KEY(kind,id))")
        if contract is not None:
            with self.db:
                self._put("meta", "contract", contract)
                self._put("meta", "source_sha256", source_fingerprint())
                self._put("meta", "state", {"incumbent": None, "screening_suspended": False})
        self.contract = self._get("meta", "contract")
        if self._get("meta", "source_sha256") != source_fingerprint():
            self.close()
            raise ValueError("Run source drift: execute the frozen source or initialize a new run")
        require(self.contract is not None, "Run contract missing")
        validate_contract(self.contract)

    def close(self):
        self.db.close()
        self._lock.close()  # OS releases the advisory lock, including after a crash.

    def _get(self, kind, key):
        row = self.db.execute("SELECT body FROM records WHERE kind=? AND id=?", (kind, key)).fetchone()
        return json.loads(row[0]) if row else None

    def _all(self, kind):
        return [json.loads(x[0]) for x in self.db.execute("SELECT body FROM records WHERE kind=? ORDER BY id", (kind,))]

    def _put(self, kind, key, value):
        self.db.execute("INSERT INTO records VALUES (?,?,?) ON CONFLICT(kind,id) DO UPDATE SET body=excluded.body",
                        (kind, key, canonical(value)))

    def register(self, candidate, parent=None, scope=None, round_index=0, evidence=None, purpose="search"):
        require(purpose in {"search", "calibration"}, "Unknown candidate purpose")
        require(integer(round_index), "Invalid round")
        if parent:
            p = self._get("candidate", parent)
            require(p is not None, "Unknown parent")
            require(scope is not None, "Mutation scope required")
            pg = Candidate.from_dict(p["genome"])
            value = candidate.notes[scope[6:]] if scope.startswith("notes.") else candidate.to_dict().get(scope)
            require(pg.mutate(scope, value).id == candidate.id, "More than one genome field changed")
        record = {"candidate_id": candidate.id, "genome": candidate.to_dict(), "parent_id": parent,
                  "scope": scope, "round": round_index, "evidence": evidence or [], "purpose": purpose}
        existing = self._get("candidate", candidate.id)
        if existing:
            if existing.get("purpose") == "calibration" and purpose == "search":
                with self.db:
                    self._put("candidate", candidate.id, record)
                return {"duplicate": False, "candidate": record, "cached_calibration_artifacts": True}
            return {"duplicate": True, "candidate": existing}
        with self.db:
            self._put("candidate", candidate.id, record)
        return {"duplicate": False, "candidate": record}

    def init_calibration(self):
        from .contracts import SKELETONS, REVIEWS, CONTEXTS, STYLES
        ids = []
        for i in range(6):
            c = Candidate(SKELETONS[i // 2], REVIEWS[i % 2], CONTEXTS[(i // 2) % 2], STYLES[i % 2])
            self.register(c, purpose="calibration")
            ids.append(c.id)
        with self.db:
            self._put("meta", "calibration_anchors", ids)
        return [{"candidate_id": cid, "genome": self._get("candidate", cid)["genome"]} for cid in ids]

    def attach_package(self, path):
        if self.contract["collection_mode"] == "student_repair":
            self.failure_bank()
        m = verify_package(path, self.contract)
        require(m.get("source_sha256") == self._get("meta", "source_sha256"), "Package/run compiler source mismatch")
        cid = m["candidate_id"]
        require(self._get("candidate", cid), "Unknown package candidate")
        existing = self._get("package", cid)
        if existing:
            require(existing["package_sha256"] == m["package_sha256"], "Candidate already bound to another collection")
            return existing
        record = {"candidate_id": cid, "package_sha256": m["package_sha256"], "path": str(Path(path).resolve())}
        with self.db:
            self._put("package", cid, record)
        return record

    def attach_failure_bank(self, bank):
        from .failure_states import validate_bank
        validate_bank(bank, self.contract)
        path = self.folder / "failure-bank.json"
        old = self._get("meta", "failure_bank_sha256")
        require(old is None or old == bank["bank_sha256"], "Cannot change failure bank during search")
        if path.exists():
            from .contracts import read
            require(read(path) == bank, "Existing failure bank drift; do not overwrite evidence")
        else:
            write(path, bank)
        with self.db:
            self._put("meta", "failure_bank_sha256", bank["bank_sha256"])
        return {"failure_bank_sha256": bank["bank_sha256"], "states": len(bank["states"]),
                "reused_rollouts": True, "training_runs": 0}

    def failure_bank(self):
        from .contracts import read
        from .failure_states import validate_bank
        require(self._get("meta", "failure_bank_sha256") == self.contract["failure_bank_sha256"]
                and self.contract["collection_mode"] == "student_repair", "Attach frozen failure bank first")
        return validate_bank(read(self.folder / "failure-bank.json"), self.contract)

    def import_curation(self, r):
        allowed = {"candidate_id", "package_sha256", "contract_sha256", "curation_policy_sha256", "mask_template_sha256",
                   "synthetic", "dataset_sha256", "dataset_uri", "unique_supervised_tokens", "coverage",
                   "supervised_tokens_by_role", "process_review", "observations_as_targets", "prefix_preserved"}
        if self.contract["collection_mode"] == "student_repair":
            allowed |= {"failure_bank_sha256", "private_teacher_context_excluded", "tokenizer_sha256", "sample_token_counts"}
        require(set(r) <= allowed, "Unexpected curation fields")
        cid = r.get("candidate_id")
        p = self._get("package", cid)
        require(p and r.get("package_sha256") == p["package_sha256"], "Unknown/wrong collection package")
        require(r.get("contract_sha256") == digest(self.contract), "Wrong curation contract")
        for k in ("curation_policy_sha256", "mask_template_sha256"):
            require(r.get(k) == self.contract[k], "Wrong " + k)
        require(r.get("synthetic") is self.contract["synthetic"], "Curation mode mismatch")
        require(hash_value(r.get("dataset_sha256")) and isinstance(r.get("dataset_uri"), str) and r["dataset_uri"], "Dataset artifact required")
        empty_repair = self.contract["collection_mode"] == "student_repair" and r.get("unique_supervised_tokens") == 0
        require(integer(r.get("unique_supervised_tokens"), 0 if empty_repair else 1), "Unique supervised tokens required")
        require(type(r.get("coverage")) is list and (r["coverage"] or empty_repair) and len(set(r["coverage"])) == len(r["coverage"])
                and set(r["coverage"]) <= set(self.contract["fit_task_ids"]), "Non-fit/duplicate curation coverage")
        counts = r.get("supervised_tokens_by_role", {})
        require(counts and set(counts) <= {"plan", "review", "design", "revise"}
                and all(integer(x) for x in counts.values()) and sum(counts.values()) == r["unique_supervised_tokens"], "Role token accounting mismatch")
        require(r.get("process_review") in {"excluded", "independently_reviewed"}, "Process targets require explicit review")
        require(not any(counts.get(x, 0) for x in ("plan", "review")) or r["process_review"] == "independently_reviewed", "Unreviewed process supervision")
        require(r.get("observations_as_targets") is False and r.get("prefix_preserved") is True, "Mask/prefix contract violated")
        if self.contract["collection_mode"] == "student_repair":
            from .corrections import audit_curation
            manifest = verify_package(p["path"], self.contract)
            audit_curation(r, p["path"], manifest, self.contract)
        status = "feasible" if r["unique_supervised_tokens"] * 4 >= self.contract["budget_tokens"] else "infeasible"
        record = dict(r, feasibility=status, curation_sha256=digest(r))
        old = self._get("curation", cid)
        require(old is None or old == record, "Conflicting curation; create a new run")
        with self.db:
            self._put("curation", cid, record)
        return record

    def request_training(self, cid, tier="full", seed=None):
        require(tier in TIERS, "Unknown training tier")
        seed = self.contract["seeds"][0] if seed is None else seed
        require(seed in self.contract["seeds"], "Unregistered seed")
        if tier != "full":
            require(self.contract["fidelity"] != "full", "Short probes require calibrate/screen policy")
        # Probe collection is allowed before calibration. Only elimination is gated.
        p, c = self._get("package", cid), self._get("curation", cid)
        require(p and c and c["feasibility"] == "feasible", "Need frozen package and feasible curation")
        verify_package(p["path"], self.contract)
        target = self.contract["budget_tokens"] // TIERS[tier]
        prior = [x for x in self._all("feedback") if x["candidate_id"] == cid and x["seed"] == seed
                 and x["status"] == "completed" and x["supervised_tokens"] < target]
        resume = max(prior, key=lambda x: x["supervised_tokens"]) if prior and self.contract["resume_supported"] else None
        body = {"version": VERSION, "candidate_id": cid, "package_sha256": p["package_sha256"],
                "collection_mode": self.contract["collection_mode"], "failure_bank_sha256": self.contract["failure_bank_sha256"],
                "repair_policy": self.contract["repair_policy"],
                "contract_sha256": digest(self.contract), "synthetic": self.contract["synthetic"],
                "curation_sha256": c["curation_sha256"], "dataset_sha256": c["dataset_sha256"],
                "dataset_uri": c["dataset_uri"], "tier": tier, "seed": seed, "budget_tokens": target,
                "unique_supervised_tokens": c["unique_supervised_tokens"],
                "full_budget_tokens": self.contract["budget_tokens"], "lr_horizon_tokens": self.contract["budget_tokens"],
                "initial_checkpoint_sha256": self.contract["initial_checkpoint_sha256"],
                "train_recipe_sha256": self.contract["train_recipe_sha256"],
                "eval_contract_sha256": self.contract["eval_contract_sha256"],
                "split_manifest_sha256": self.contract["split_manifest_sha256"],
                "search_task_ids": self.contract["search_task_ids"],
                "search_task_sha256": self.contract["search_task_sha256"],
                "student_eval_limits": self.contract["student_eval_limits"],
                "diagnostics_policy": "Reuse this evaluation's public development rollouts; separate diagnostic bundle, no new training/evaluation, no sealed tests or references.",
                "resume_from_request": resume["request_id"] if resume else None,
                "resume_checkpoint": resume["checkpoint"] if resume else None,
                "max_dataset_passes": 4, "gpu_limit": 4,
                "instructions": "Same S0 for every candidate/seed. Resume only this candidate/seed with complete state; no parent weights. Return per-task first/final outcomes. GPU hours are incremental work for this request, not cumulative across earlier tiers."}
        rid = digest(body)
        # An already issued semantic request must not change its lineage after feedback arrives.
        for old in self._all("request"):
            if (old["candidate_id"], old["seed"], old["tier"]) == (cid, seed, tier):
                return old
        body["request_id"] = rid
        body["request_sha256"] = digest(body)
        with self.db:
            self._put("request", rid, body)
        return body

    def import_feedback(self, r):
        allowed = {"request_id", "request_sha256", "candidate_id", "package_sha256", "contract_sha256", "dataset_sha256",
                   "initial_checkpoint_sha256", "train_recipe_sha256", "eval_contract_sha256", "split_manifest_sha256",
                   "tier", "seed", "synthetic", "status", "supervised_tokens", "processed_tokens", "cost", "dataset_passes",
                   "lr_horizon_tokens", "resume_from_request", "fresh_initialization", "restored_state",
                   "loaded_checkpoint_sha256", "checkpoint", "outcomes", "evidence_uri"}
        require(set(r) <= allowed, "Unexpected feedback fields; test feedback is forbidden")
        rid = r.get("request_id")
        q = self._get("request", rid)
        require(q is not None, "Unknown request")
        for k in ("request_sha256", "candidate_id", "package_sha256", "contract_sha256", "dataset_sha256",
                  "initial_checkpoint_sha256", "train_recipe_sha256", "eval_contract_sha256", "split_manifest_sha256",
                  "tier", "seed", "synthetic"):
            require(type(r.get(k)) is type(q[k]) and r.get(k) == q[k], "Feedback contract mismatch: " + k)
        require(r.get("status") in {"completed", "incomplete", "failed"}, "Unknown feedback status")
        require(integer(r.get("supervised_tokens")) and integer(r.get("processed_tokens"))
                and r["processed_tokens"] >= r["supervised_tokens"], "Invalid token accounting")
        require(isinstance(r.get("cost"), dict) and finite(r["cost"].get("gpu_hours")), "Actual GPU hours required")
        require(set(r["cost"]) <= {"gpu_hours", "training_gpu_hours", "evaluation_gpu_hours", "input_tokens", "output_tokens",
                "api_cost_usd", "wall_seconds"} and all(finite(x) for x in r["cost"].values()), "Unknown/invalid cost fields")
        if r["status"] == "completed":
            require(r["supervised_tokens"] == q["budget_tokens"], "Wrong achieved budget")
            require(finite(r.get("dataset_passes")) and r["dataset_passes"] <= 4, "Excess data exposure")
            require(r["dataset_passes"] + 1e-9 >= r["supervised_tokens"] / q["unique_supervised_tokens"], "Underreported data exposure")
            require(r.get("lr_horizon_tokens") == q["full_budget_tokens"], "Learning-rate horizon mismatch")
            require(r.get("resume_from_request") == q["resume_from_request"], "Resume lineage mismatch")
            if q["resume_from_request"]:
                restored = r.get("restored_state", {})
                require(all(restored.get(x) is True for x in ("optimizer", "scheduler", "rng", "data_cursor", "token_counter", "gradient_accumulation")), "Incomplete resume state")
                require(r.get("loaded_checkpoint_sha256") == q["resume_checkpoint"]["sha256"], "Wrong loaded checkpoint")
            else:
                require(r.get("fresh_initialization") is True, "Fresh S0 initialization required")
            checkpoint = r.get("checkpoint", {})
            require(hash_value(checkpoint.get("sha256")) and hash_value(checkpoint.get("state_sha256"))
                    and isinstance(checkpoint.get("uri"), str) and checkpoint["uri"], "Checkpoint and full-state hashes required")
            validate_outcomes(r.get("outcomes"), self.contract["search_task_ids"])
        old = self._get("feedback", rid)
        require(old is None or old == r or (old["status"] == "incomplete"
                and r["supervised_tokens"] >= old["supervised_tokens"]
                and r["processed_tokens"] >= old["processed_tokens"]
                and r["cost"]["gpu_hours"] >= old["cost"]["gpu_hours"]), "Conflicting duplicate feedback")
        with self.db:
            self._put("feedback", rid, r)
        return {"accepted": True, "duplicate": old is not None, "status": r["status"]}

    def import_diagnostics(self, bundle):
        require(isinstance(bundle, dict), "Diagnostic bundle must be an object")
        rid = bundle.get("request_id")
        q, feedback = self._get("request", rid), self._get("feedback", rid)
        require(q is not None, "Unknown diagnostic request")
        validate_bundle(bundle, q, feedback, self.contract)
        old = self._get("diagnostics", rid)
        require(old is None or old["diagnostics_sha256"] == bundle["diagnostics_sha256"], "Conflicting diagnostic duplicate")
        path = self.folder / "diagnostics" / (rid + ".json")
        if old:
            self._load_diagnostics(rid)
            return {"accepted": True, "duplicate": True, "request_id": rid}
        if path.exists():
            from .contracts import read
            require(read(path) == bundle, "Uncommitted diagnostic artifact conflicts; inspect the existing evidence")
        write(path, bundle)
        with self.db:
            self._put("diagnostics", rid, {"request_id": rid, "candidate_id": q["candidate_id"],
                      "diagnostics_sha256": bundle["diagnostics_sha256"], "tier": q["tier"], "seed": q["seed"]})
        return {"accepted": True, "duplicate": False, "request_id": rid}

    def _load_diagnostics(self, rid):
        from .contracts import read
        record = self._get("diagnostics", rid)
        require(record is not None, "Student diagnostic bundle not imported")
        bundle = read(self.folder / "diagnostics" / (rid + ".json"))
        require(bundle.get("diagnostics_sha256") == record["diagnostics_sha256"], "Stored diagnostic evidence drift")
        return validate_bundle(bundle, self._get("request", rid), self._get("feedback", rid), self.contract)

    def student_report(self, cid, tier="full", seed=None):
        feedback = self.score(cid, seed, tier, objective="teach")
        require(feedback is not None, "Student measurement missing")
        bundle = self._load_diagnostics(feedback["request_id"])
        candidate = self._get("candidate", cid)
        comparison = self.score(candidate["parent_id"], seed, tier, objective="teach") if candidate and candidate["parent_id"] else None
        return profile(bundle, feedback, comparison)

    def import_work(self, r):
        require(set(r) <= {"candidate_id", "contract_sha256", "synthetic", "seed", "collection_sha256", "outcomes", "evidence_uri"}, "Unexpected work fields")
        require(r.get("candidate_id") and self._get("candidate", r["candidate_id"]), "Unknown work candidate")
        require(r.get("contract_sha256") == digest(self.contract) and r.get("synthetic") is self.contract["synthetic"], "Wrong work contract/mode")
        require(r.get("seed") in self.contract["seeds"] and hash_value(r.get("collection_sha256")), "Work repeat/source required")
        validate_outcomes(r.get("outcomes"), self.contract["search_task_ids"])
        key = digest([r["candidate_id"], r["seed"]])
        old = self._get("work", key)
        require(old is None or old == r, "Conflicting work repeat")
        with self.db:
            self._put("work", key, r)
        return {"accepted": True, "duplicate": old is not None}

    def score(self, cid, seed=None, tier="full", objective=None):
        seed = self.contract["seeds"][0] if seed is None else seed
        objective = objective or self.contract["objective"]
        if objective == "solve":
            return next((x for x in self._all("work") if x["candidate_id"] == cid and x["seed"] == seed), None)
        return next((x for x in self._all("feedback") if x["candidate_id"] == cid and x["seed"] == seed
                     and x["tier"] == tier and x["status"] == "completed"), None)

    def bootstrap(self, cid):
        require(cid == Candidate().id, "Bootstrap the frozen H0 only")
        require(self._get("candidate", cid) and self.score(cid), "H0 needs a complete first measurement")
        state = self._get("meta", "state")
        require(state["incumbent"] in {None, cid}, "Incumbent already initialized")
        state["incumbent"] = cid
        with self.db:
            self._put("meta", "state", state)
        return state

    def challenge(self, cid):
        state = self._get("meta", "state")
        incumbent = state["incumbent"]
        old = self._get("challenge", cid)
        if old:
            return old
        require(incumbent and cid != incumbent, "Need distinct incumbent/challenger")
        a = self.contract["seeds"][0]
        left, right = self.score(cid, a), self.score(incumbent, a)
        require(left and right, "Only full-budget complete measurements can challenge")
        gain = self._count(left) - self._count(right)
        if gain < 2:
            result = {"candidate_id": cid, "incumbent": incumbent, "status": "retained_not_promoted", "gain_a": gain}
        else:
            b = self.contract["seeds"][1]
            second, base = self.score(cid, b), self.score(incumbent, b)
            if not second or not base:
                return {"candidate_id": cid, "incumbent": incumbent, "status": "confirmation_pending",
                        "gain_a": gain, "missing": [x for x, y in ((cid, second), (incumbent, base)) if not y], "seed": b}
            gain_b = self._count(second) - self._count(base)
            promoted = gain_b > 0 and gain + gain_b >= 4
            result = {"candidate_id": cid, "incumbent": incumbent, "gain_a": gain, "gain_b": gain_b,
                      "status": "promoted" if promoted else "retained_not_promoted"}
            if promoted:
                state["incumbent"] = cid
        with self.db:
            self._put("challenge", cid, result)
            self._put("meta", "state", state)
        return result

    @staticmethod
    def _count(record):
        return sum(x["final_pass"] for x in record["outcomes"])

    def pool(self):
        incumbent = self._get("meta", "state")["incumbent"]
        require(incumbent, "Bootstrap H0 first")
        scored = [(x["candidate_id"], self.score(x["candidate_id"])) for x in self._all("candidate") if x.get("purpose") != "calibration"]
        scored = [(cid, r) for cid, r in scored if r]
        scored.sort(key=lambda x: (-self._count(x[1]), x[0]))
        parents = [incumbent]
        if scored[0][0] not in parents:
            parents.append(scored[0][0])
        solved = {r["task_id"] for cid in parents for r in self.score(cid)["outcomes"] if r["final_pass"]}
        others = [(cid, r) for cid, r in scored if cid not in parents]
        others.sort(key=lambda x: (-len({r["task_id"] for r in x[1]["outcomes"] if r["final_pass"]} - solved),
                                  -self._count(x[1]), x[0]))
        if others:
            parents.append(others[0][0])
        return parents

    def schedule(self):
        scopes = ["skeleton", "skeleton", "review", "context", "teaching_style", "teaching_style",
                  "notes.design", "notes.review", "notes.revise"]
        random.Random(self.contract["search_seed"]).shuffle(scopes)
        return scopes

    def reserve_slot(self):
        """Commit BEFORE the proposer call. Crash/invalid/duplicate consume the slot."""
        require(self.advance()["action"] == "propose", "Resolve pending actions before reserving another slot")
        used = self._all("slot")
        require(len(used) < 9, "Nine proposal slots exhausted")
        index = len(used)
        parent = self._slot_parent(index)
        result = {"slot": index, "round": index // 3, "scope": self.schedule()[index], "parent_id": parent, "status": "reserved"}
        mode = self.contract["feedback_mode"]
        candidate = Candidate.from_dict(self._get("candidate", parent)["genome"])
        report = self.student_report(parent) if mode == "student_aware" else None
        curation = self._get("curation", parent)
        composition = ({"unique_supervised_tokens": curation["unique_supervised_tokens"],
                       "by_role": curation["supervised_tokens_by_role"], "fit_tasks": len(curation["coverage"])} if curation else None)
        collection = {"mode": self.contract["collection_mode"], "failure_bank_sha256": self.contract["failure_bank_sha256"],
                      "target_policy": "final_correction_only" if self.contract["collection_mode"] == "student_repair" else "native_stage_curation"}
        context = bounded_context(candidate, result["scope"], self.fit_evidence(parent), report, mode, composition, collection)
        result["context_sha256"] = context["context_sha256"]
        with self.db:
            self._put("slot", str(index), result)
            self._put("proposer_context", str(index), context)
        return result

    def _slot_parent(self, index):
        parents = self.pool()
        return (random.Random(self.contract["search_seed"] + index).choice(parents)
                if self.contract["objective"] == "random_parent_teach" else parents[index % len(parents)])

    def proposer_context(self, index):
        context = self._get("proposer_context", str(index))
        require(context is not None, "Unknown/unprepared proposal context")
        require(context["context_sha256"] == digest({k: v for k, v in context.items() if k != "context_sha256"}), "Proposal context drift")
        old = self._get("context_exposure", str(index))
        with self.db:
            self._put("context_exposure", str(index), {"slot": index, "view_reads": (old["view_reads"] if old else 0) + 1,
                      "context_sha256": context["context_sha256"], "feedback_mode": context["feedback_mode"],
                      "student_evidence_ids": [r["evidence_id"] for r in context["student_evidence"]]})
        return context

    def finish_slot(self, index, proposal):
        slot = self._get("slot", str(index))
        require(slot and slot["status"] == "reserved", "Slot already resolved or unknown")
        try:
            require(set(proposal) <= {"value", "hypothesis", "evidence_ids", "abstain", "reason", "failure_pattern",
                    "competing_explanations", "predicted_effect", "regression_risk", "validation_plan"}, "Unknown proposer fields")
            require(not proposal.get("abstain"), "Proposer abstained")
            for key in ("hypothesis", "failure_pattern", "predicted_effect", "regression_risk", "validation_plan"):
                require(isinstance(proposal.get(key), str) and proposal[key].strip() and len(proposal[key].encode()) <= 4096, "Missing/oversized proposal field: " + key)
            alternatives = proposal.get("competing_explanations")
            require(isinstance(alternatives, list) and 1 <= len(alternatives) <= 3
                    and all(isinstance(x, str) and x.strip() and len(x.encode()) <= 2048 for x in alternatives), "Competing explanations required")
            context = self._get("proposer_context", str(index))
            require(context and context["context_sha256"] == slot["context_sha256"], "Frozen proposal evidence missing")
            evidence = proposal.get("evidence_ids", [])
            fit_ids = {x["evidence_id"] for x in context["fit_evidence"]}
            student_rows = {x["evidence_id"]: x for x in context["student_evidence"]}
            allowed = fit_ids | set(student_rows)
            require(isinstance(evidence, list) and evidence and len(set(evidence)) == len(evidence)
                    and set(evidence) <= allowed, "Unknown/unexposed/duplicate evidence reference")
            if self.contract["feedback_mode"] == "student_aware":
                cited = set(evidence) & set(student_rows)
                require(cited, "Teach-aware hypotheses must cite actual student evidence")
                patterns = {p["category"]: p for p in context["failure_patterns"]}
                pattern = patterns.get(proposal["failure_pattern"])
                require(pattern and slot["scope"] in pattern["candidate_scopes"]
                        and any(e in pattern["evidence_ids"] for e in cited), "Failure pattern/scope does not match cited student evidence")
            else:
                require(set(evidence) <= fit_ids and proposal["failure_pattern"] == "teacher_fit_failure", "Blind control uses teacher-fit evidence only")
            parent = Candidate.from_dict(self._get("candidate", slot["parent_id"])["genome"])
            new = parent.mutate(slot["scope"], proposal["value"])
            # Natural-language notes are quarantined until a human semantic review.
            if slot["scope"].startswith("notes.") and not self.contract["synthetic"]:
                result = dict(slot, status="review_pending", proposed_genome=new.to_dict(), proposal=proposal)
            else:
                registered = self.register(new, slot["parent_id"], slot["scope"], slot["round"], evidence)
                result = dict(slot, status="duplicate" if registered["duplicate"] else "validated", candidate_id=new.id, proposal=proposal)
        except (ValueError, KeyError, TypeError) as exc:
            result = dict(slot, status="invalid_or_abstain", reason=str(exc))
        with self.db:
            self._put("slot", str(index), result)
        return result

    def review_note(self, index, accept, reviewer):
        slot = self._get("slot", str(index))
        require(slot and slot["status"] == "review_pending", "No pending note")
        require(isinstance(reviewer, str) and reviewer.strip(), "Review attribution required")
        if accept:
            c = Candidate.from_dict(slot["proposed_genome"])
            r = self.register(c, slot["parent_id"], slot["scope"], slot["round"], slot["proposal"].get("evidence_ids"))
            slot.update(status="duplicate" if r["duplicate"] else "validated", candidate_id=c.id)
        else:
            slot["status"] = "rejected_by_review"
        slot["reviewer"] = reviewer
        with self.db:
            self._put("slot", str(index), slot)
        return slot

    def fit_evidence(self, cid):
        p = self._get("package", cid)
        require(p, "Parent lacks training evidence package")
        manifest = verify_package(p["path"], self.contract)
        from .contracts import read
        rows = []
        for name in sorted(manifest["trace_files"]):
            trace = read(Path(p["path"]) / name)
            require(trace["data_role"] == "fit", "Non-fit evidence")
            rows.append({"evidence_id": name, "task_id": trace["task_id"], "terminal": trace["terminal"],
                         "public_task": next((json.loads(e["request"]["messages"][1]["content"])["original_task"]
                                              for e in trace["events"] if e["kind"] == "model"), {}),
                         "events": [{k: v for k, v in e.items() if k in {"id", "kind", "role", "content", "parents", "status"}}
                                    for e in trace["events"]]})
        # A bounded fit-only window; student evidence is a separate permissioned view.
        rows.sort(key=lambda x: (x["terminal"].get("final_pass", False), x["task_id"], x["evidence_id"]))
        failures = [r for r in rows if not r["terminal"].get("final_pass", False)]
        successes = [r for r in rows if r["terminal"].get("final_pass", False)]
        chosen = failures[:6] + successes[:2]
        return (chosen + [r for r in rows if r not in chosen])[:8]

    def shortlist(self, ids, tier, keep):
        require(ids and len(set(ids)) == len(ids) and integer(keep, 1) and tier in {"short", "medium"}, "Invalid shortlist request")
        require(self.contract["fidelity"] == "screen" and self._get("meta", "calibration"), "Calibrated screen mode required")
        if self._get("meta", "state")["screening_suspended"]:
            return {"retained": ids, "eliminated": [], "reason": "screening_suspended"}
        records = [(cid, self.score(cid, tier=tier, objective="teach")) for cid in ids]
        require(all(r for _, r in records), "Incomplete probes are pending, never zero")
        ranked = sorted([(cid, self._count(r)) for cid, r in records], key=lambda x: (-x[1], x[0]))
        cutoff = ranked[min(keep, len(ids)) - 1][1]
        retained = [cid for cid, n in ranked if n >= cutoff - 1]
        return {"retained": retained, "eliminated": [cid for cid in ids if cid not in retained], "cutoff": cutoff,
                "reason": "one_task_margin_and_all_ties_retained"}

    def calibrate(self, anchor_ids):
        require(len(set(anchor_ids)) >= 6 and len(set(anchor_ids)) == len(anchor_ids), "At least six distinct anchors required; this is an engineering gate, not a statistical guarantee")
        anchors = [self._get("candidate", cid) for cid in anchor_ids]
        require(all(anchors), "Unknown calibration anchor")
        for key, values in (("skeleton", 3), ("review", 2), ("context", 2), ("teaching_style", 2)):
            require(len({a["genome"][key] for a in anchors}) == values, "Calibration lacks coverage: " + key)
        trials, misses, regret, first_retained, final_retained = 0, 0, 0, 0, 0
        for seed in self.contract["seeds"][:2]:
            scores = {}
            for cid in anchor_ids:
                measurements = [self.score(cid, seed, tier, "teach") for tier in ("short", "medium", "full")]
                require(all(measurements), "Each anchor needs short/medium/full measurements for two seeds")
                scores[cid] = tuple(self._count(x) for x in measurements)
            for batch in combinations(anchor_ids, 3):
                cutoff = sorted([scores[cid][0] for cid in batch], reverse=True)[1]
                mid = [cid for cid in batch if scores[cid][0] >= cutoff - 1]
                second_cutoff = max(scores[cid][1] for cid in mid)
                kept = [cid for cid in mid if scores[cid][1] >= second_cutoff - 1]
                best = max(scores[cid][2] for cid in batch)
                found = max(scores[cid][2] for cid in kept)
                trials += 1
                misses += found < best
                regret = max(regret, best - found)
                first_retained += len(mid)
                final_retained += len(kept)
        require(misses / trials <= .05 and regret <= 1, "Proxy calibration failed: excessive winner loss/regret")
        cert = {"contract_sha256": digest(self.contract), "anchors": sorted(anchor_ids), "trials": trials,
                "winner_retention": 1 - misses / trials, "worst_regret_tasks": regret,
                "mean_stage1_candidates": first_retained / trials, "mean_full_candidates": final_retained / trials,
                "limitations": "Correlated anchor batches; not an independent confidence interval or unseen-family guarantee."}
        with self.db:
            self._put("meta", "calibration", cert)
        return cert

    def audit(self, eliminated, retained, round_index):
        require(eliminated and retained and integer(round_index), "Audit needs eliminated and retained candidates")
        selected = random.Random(self.contract["search_seed"] + 1000 + round_index).choice(sorted(eliminated))
        rows = [self.score(cid, objective="teach") for cid in [selected, *retained]]
        if not all(rows):
            return {"status": "full_training_required", "audit_candidate": selected, "retained": retained}
        gain = self._count(rows[0]) - max(self._count(r) for r in rows[1:])
        state = self._get("meta", "state")
        if gain >= 2:
            state["screening_suspended"] = True
        result = {"round": round_index, "audit_candidate": selected, "gain_over_retained": gain,
                  "screening_suspended": state["screening_suspended"]}
        with self.db:
            self._put("meta", "state", state)
            self._put("audit", str(round_index), result)
        return result

    def advance(self):
        """Return the next concrete action; never silently dispatch a GPU/API job."""
        if self.contract["collection_mode"] == "student_repair":
            if not self._get("meta", "failure_bank_sha256"):
                return {"action": "attach_failure_bank", "failure_bank_sha256": self.contract["failure_bank_sha256"],
                        "instructions": "Import the common frozen FIT-only bank. Reuse existing student rollouts; no new SFT required."}
            self.failure_bank()
        h0 = Candidate().id
        if not self._get("candidate", h0):
            self.register(Candidate())
        state = self._get("meta", "state")

        def need(cid, tier="full", seed=None):
            if not self._get("package", cid):
                return self.collection_action(cid)
            if self.contract["objective"] == "solve":
                if not self.score(cid, seed):
                    return {"action": "collect_search_and_import_work", "candidate_id": cid,
                            "seed": self.contract["seeds"][0] if seed is None else seed}
                return None
            if not self._get("curation", cid):
                return {"action": "await_curation", "candidate_id": cid}
            if self._get("curation", cid)["feasibility"] != "feasible":
                return {"action": "infeasible", "candidate_id": cid}
            if not self.score(cid, seed, tier):
                q = self.request_training(cid, tier, seed)
                feedback = self._get("feedback", q["request_id"])
                return {"action": "await_student_feedback", "request": q,
                        "last_status": feedback["status"] if feedback else "not_received"}
            return None

        if state["incumbent"] is None:
            action = need(h0)
            if action:
                return action
            self.bootstrap(h0)
        slots = self._all("slot")
        for r in range(3):
            group = sorted([s for s in slots if s["round"] == r], key=lambda x: x["slot"])
            unresolved = [s for s in group if s["status"] in {"reserved", "review_pending"}]
            if unresolved:
                return {"action": "resolve_proposal", "slot": unresolved[0]}
            if len(group) < 3:
                index = len(slots)
                parent = self._slot_parent(index)
                if self.contract["feedback_mode"] == "student_aware":
                    measurement = self.score(parent, objective="teach")
                    if not measurement or not self._get("diagnostics", measurement["request_id"]):
                        return {"action": "await_student_diagnostics", "candidate_id": parent,
                                "request_id": measurement["request_id"] if measurement else None,
                                "tier": "full", "seed": self.contract["seeds"][0],
                                "instructions": "Export the already completed public development rollouts; do not rerun SFT/evaluation or include sealed tests."}
                return {"action": "propose", "next_slot": len(slots), "round": r,
                        "scope": self.schedule()[len(slots)]}
            ids = [s["candidate_id"] for s in group if s["status"] == "validated"]
            eligible = []
            for cid in ids:
                if not self._get("package", cid):
                    return self.collection_action(cid)
                if self.contract["objective"] == "solve":
                    eligible.append(cid)
                    continue
                if not self._get("curation", cid):
                    return {"action": "await_curation", "candidate_id": cid}
                if self._get("curation", cid)["feasibility"] == "feasible":
                    eligible.append(cid)
            finalists, audit_record = eligible, None
            screen = (self.contract["fidelity"] == "screen" and self.contract["objective"] != "solve"
                      and not self._get("meta", "state")["screening_suspended"])
            if screen and eligible:
                if not self._get("meta", "calibration"):
                    return {"action": "calibrate_proxy_before_screening", "round": r,
                            "instructions": "Collect short/medium/full results for >=6 structurally covering anchors and two seeds; calibration failure leaves full mode available in a new contract."}
                for cid in eligible:
                    action = need(cid, "short")
                    if action:
                        return action
                mid = self.shortlist(eligible, "short", 2)["retained"]
                for cid in mid:
                    action = need(cid, "medium")
                    if action:
                        return action
                finalists = self.shortlist(mid, "medium", 1)["retained"]
                eliminated = [cid for cid in eligible if cid not in finalists]
                # Preselect one round for a uniform random eliminated-candidate audit.
                audit_round = random.Random(self.contract["search_seed"] + 999).randrange(3)
                if r == audit_round and eliminated:
                    audit_record = self.audit(eliminated, finalists, r)
                    audit_id = audit_record["audit_candidate"]
                    if audit_id not in finalists:
                        finalists = [*finalists, audit_id]
            for cid in finalists:
                if self.contract["fidelity"] == "calibrate" and self.contract["objective"] != "solve":
                    for tier in ("short", "medium"):
                        action = need(cid, tier)
                        if action:
                            return action
                action = need(cid)
                if action:
                    return action
            if audit_record:
                result = self.audit(eliminated, [cid for cid in finalists if cid != audit_record["audit_candidate"]], r)
                if result.get("screening_suspended"):
                    for cid in eligible:
                        action = need(cid)
                        if action:
                            return action
                    finalists = eligible
            for cid in finalists:
                if cid == self._get("meta", "state")["incumbent"]:
                    continue
                result = self.challenge(cid)
                if result["status"] == "confirmation_pending":
                    for missing in result["missing"]:
                        action = need(missing, "full", result["seed"])
                        if action:
                            return action
                    return {"action": "retry_advance_after_confirmation"}
        return {"action": "search_complete_freeze_finalists", "incumbent": self._get("meta", "state")["incumbent"],
                "instructions": "Freeze candidates before separately dispatched final held-out evaluation; test never enters this controller."}

    def status(self):
        return {"version": VERSION, "synthetic": self.contract["synthetic"], "contract_sha256": digest(self.contract),
                "collection_mode": self.contract["collection_mode"], "failure_bank_sha256": self._get("meta", "failure_bank_sha256"),
                "feedback_mode": self.contract["feedback_mode"], "diagnostic_bundles": len(self._all("diagnostics")),
                "evidence_exposures": self._all("context_exposure"),
                "state": self._get("meta", "state"), "candidates": len(self._all("candidate")),
                "calibration_anchors": self._get("meta", "calibration_anchors") or [],
                "reported_training_gpu_hours": sum(r["cost"]["gpu_hours"] for r in self._all("feedback")),
                "slots": self._all("slot"), "requests": len(self._all("request")),
                "pending_requests": [q["request_id"] for q in self._all("request") if not self._get("feedback", q["request_id"])],
                "calibrated": self._get("meta", "calibration") is not None,
                "infeasible": [x["candidate_id"] for x in self._all("curation") if x["feasibility"] != "feasible"]}

    def collection_action(self, cid):
        if self.contract["collection_mode"] == "student_repair":
            return {"action": "collect_corrections_and_attach_package", "candidate_id": cid,
                    "failure_bank_sha256": self.contract["failure_bank_sha256"],
                    "states": len(self.failure_bank()["states"]), "repeats": self.contract["fit_repeats"]}
        return {"action": "collect_fit_and_attach_package", "candidate_id": cid}
