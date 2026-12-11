"""Read-only Git publication audit. Never stages, removes, commits, or pushes files."""
import argparse
from collections import Counter
from pathlib import Path
import json
import subprocess


RUNTIME_SUFFIXES = {".json", ".jsonl", ".ndjson", ".log", ".sqlite", ".db", ".pyc", ".zip",
                    ".pt", ".pth", ".safetensors", ".ckpt", ".pdf", ".tmp"}
RUNTIME_DIRS = {"experiments", "experiment", "runs", "results", "artifacts", "checkpoints",
                "__pycache__", ".venv", "_pdf_deps", "snapshot", "diagnostics", "diagnostic-handoff",
                "failure-banks", "correction-runs", "correction-handoff"}


def runtime_path(name, repo=None):
    p = Path(name)
    classified = (p.suffix.lower() in RUNTIME_SUFFIXES or bool(set(p.parts) & RUNTIME_DIRS)
                  or p.name == "coordinator.lock" or ".sqlite-" in p.name)
    if repo and not classified:
        root = Path(repo).resolve()
        full = (root / p).resolve()
        if full.is_relative_to(root):
            classified = any((d / "frozen-contract.json").exists() or (d / "state.sqlite").exists()
                             for d in full.parents if d != root and d.is_relative_to(root))
    return classified


def audit(repo):
    repo = Path(repo).resolve()
    def git(*args):
        r = subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
        return r.stdout.decode("utf-8", errors="replace")
    top = git("rev-parse", "--show-toplevel").strip()
    if not top or Path(top).resolve() != repo:
        raise ValueError("Git root unavailable/mismatched; audit is not proven")
    def names(*args):
        return [x for x in git(*args).split("\0") if x]
    tracked = names("ls-files", "-z")
    staged = names("diff", "--cached", "--name-only", "--diff-filter=ACMRT", "-z")
    new = names("ls-files", "--others", "--exclude-standard", "-z")
    bad = [x for x in staged if runtime_path(x, repo)]
    huge = [x for x in staged if (repo / x).is_file() and (repo / x).stat().st_size > 200_000]
    return {"repo": str(repo), "tracked_files": len(tracked), "staged_files": len(staged),
            "new_visible_files": len(new), "staged_runtime_files": bad, "staged_large_files": huge,
            "new_visible_runtime_files": [x for x in new if runtime_path(x, repo)],
            "legacy_tracked_runtime_count": sum(runtime_path(x, repo) for x in tracked),
            "legacy_tracked_suffixes": dict(Counter(Path(x).suffix for x in tracked if runtime_path(x, repo))),
            "safe_staged_change": not bad and not huge and len(staged) <= 80,
            "note": "Ignore does not untrack historical files. Review names; use explicit git add paths, never bulk add outputs."}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", required=True)
    a = p.parse_args()
    r = audit(a.repo)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0 if r["safe_staged_change"] and not r["new_visible_runtime_files"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
