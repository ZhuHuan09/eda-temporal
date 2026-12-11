"""Opt-in F4 request builder for the v0 plan-then-repair PCB teaching harness."""
from harness_self_evo.workflow import build_request
from .manual_policy import request

def build_manual_f4_request(candidate, task, catalog, stage, role, parents, seen, max_tokens):
    """Pass as request_builder to run_episode for the baseline full-ancestor candidate."""
    native = build_request(candidate, task, catalog, stage, role, parents, seen, max_tokens)
    if stage == "F4":
        return request(native, "manual")
    return native
