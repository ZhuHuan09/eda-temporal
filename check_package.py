"""Verify this package's integrity and run its zero-dependency smoke checks.

No network, model API, Docker, or training calls. Demo outputs go under runs/<timestamp>/; pytest's
scratch directories go to the system temp dir and are removed afterwards.
Exit 0 when the manifest matches, both synthetic demos run with zero API/training calls,
the data build is reproducible, and pytest reports no failure beyond the documented pre-existing one.
"""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / "MANIFEST.json"
IGNORED = {"__pycache__", ".pytest_cache", "runs", "MANIFEST.json"}
KNOWN_PYTEST_FAILURES = {
    # Pre-existing in the source repository: the test fixture's argparse namespace lacks teacher_provider.
    "tests/test_student_corrections.py::test_live_correction_preflight_uses_existing_backends_with_bounded_calls",
}


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def integrity():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    missing, drifted, matched = [], [], 0
    for rel, meta in manifest["files"].items():
        p = ROOT / rel
        if not p.is_file():
            missing.append(rel)
            continue
        if p.stat().st_size != meta["bytes"] or sha256(p) != meta["sha256"]:
            drifted.append(rel)
            continue
        matched += 1
    extra = sorted(p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*")
                   if p.is_file() and not (set(p.relative_to(ROOT).parts) & IGNORED)
                   and p.relative_to(ROOT).as_posix() not in manifest["files"])
    return {"manifest_files": len(manifest["files"]), "matched": matched, "missing": missing,
            "drifted": drifted, "untracked": extra, "ok": not missing and not drifted}


def run(cmd, cwd=ROOT, timeout=3600):
    r = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def demos(work):
    out = {}
    for name in ("demo", "demo-repair"):
        target = work / name
        code, log = run([sys.executable, "-m", "harness_self_evo", name, "--output", str(target)])
        summary = {}
        if (target / "demo-summary.json").is_file():
            summary = json.loads((target / "demo-summary.json").read_text(encoding="utf-8"))
        out[name] = {"exit_code": code, "synthetic": summary.get("synthetic"), "api_calls": summary.get("api_calls"),
                     "training_runs": summary.get("training_runs"),
                     "ok": code == 0 and summary.get("synthetic") is True and summary.get("api_calls") == 0
                     and summary.get("training_runs") == 0}
        if code != 0:
            out[name]["log_tail"] = log[-800:]
    return out


def data_check():
    code, log = run([sys.executable, "scripts/build_data.py", "--check"])
    return {"exit_code": code, "ok": code == 0, "report": log.strip()[-1500:]}


def pytest_():
    try:
        import pytest  # noqa: F401
    except ImportError:
        return {"status": "skipped", "reason": "pytest is not installed in this interpreter", "ok": True}
    # pytest's per-test scratch directories are not evidence: keep them in the system temp dir and drop them.
    with tempfile.TemporaryDirectory(prefix="pcb-self-evo-check-") as scratch:
        code, log = run([sys.executable, "-m", "pytest", "-q", "tests", "-p", "no:cacheprovider",
                         "--basetemp", str(Path(scratch) / "pytest")])
    failed = {m.replace("\\", "/") for m in re.findall(r"^(?:FAILED|ERROR) (\S+)", log, re.M)}
    summary = next((line.strip() for line in reversed(log.splitlines()) if re.search(r"\d+ (passed|failed)", line)), "")
    unexpected = sorted(failed - KNOWN_PYTEST_FAILURES)
    report = {"status": "ran", "exit_code": code, "summary": summary,
              "known_preexisting_failures": sorted(failed & KNOWN_PYTEST_FAILURES),
              "unexpected_failures": unexpected, "ok": bool(summary) and not unexpected}
    if not report["ok"]:
        report["log_tail"] = log[-3000:]
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--skip-pytest", action="store_true")
    a = p.parse_args(argv)
    if not MANIFEST.is_file():
        print(json.dumps({"status": "failed", "reason": "MANIFEST.json missing"}, ensure_ascii=False, indent=2))
        return 2
    if not shutil.which(sys.executable):
        print(json.dumps({"status": "failed", "reason": "interpreter unavailable"}, ensure_ascii=False))
        return 2
    work = ROOT / "runs" / ("check-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
    work.mkdir(parents=True, exist_ok=False)
    report = {"python": sys.version.split()[0], "work_dir": str(work), "integrity": integrity(),
              "demos": demos(work), "data": data_check()}
    report["pytest"] = {"status": "skipped", "reason": "--skip-pytest", "ok": True} if a.skip_pytest else pytest_()
    report["status"] = "ok" if all(x["ok"] for x in (report["integrity"], report["demos"]["demo"],
                                                      report["demos"]["demo-repair"], report["data"], report["pytest"])) else "failed"
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
