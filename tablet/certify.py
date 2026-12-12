#!/usr/bin/env python3
"""Run Athena tablet certification end-to-end without touching main or live services."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = Path(os.environ.get("ATHENA_CERT_OUTPUT_DIR", "/tmp/athena-tablet-certification"))
OUTPUT.mkdir(parents=True, exist_ok=True)


def run(label: str, command: list[str]) -> None:
    print(f"\n=== {label} ===", flush=True)
    completed = subprocess.run(command, cwd=ROOT, text=True, check=False)
    if completed.returncode:
        raise RuntimeError(f"{label} failed with exit code {completed.returncode}")


def sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def archive_hashes(as_of: str) -> dict[str, str | None]:
    paths = {
        "shadow": ROOT / "data" / "shadow" / "daily" / f"{as_of}.json",
        "features": ROOT / "data" / "shadow" / "features" / "daily" / f"{as_of}.json",
        "focus": ROOT / "data" / "focus" / "daily" / f"{as_of}.json",
        "focus_rankings": ROOT / "data" / "focus" / "rankings" / "daily" / f"{as_of}.json",
        "consensus": ROOT / "data" / "consensus" / "daily" / f"{as_of}.json",
    }
    return {name: sha256(path) for name, path in paths.items()}


def read_result() -> dict:
    path = OUTPUT / "athena_predictions.json"
    if not path.is_file():
        raise RuntimeError("Tablet JSON output was not created.")
    result = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(result, dict):
        raise RuntimeError("Tablet JSON output is not an object.")
    return result


def validate_result(result: dict, as_of: str) -> None:
    if result.get("status") != "HISTORICAL_TEST":
        raise RuntimeError(f"Historical QA did not complete cleanly: {result.get('status')!r}; {result.get('blockers')}")
    freshness = result.get("freshness") or {}
    if freshness.get("asOf") != as_of:
        raise RuntimeError("Snapshot date changed between source and tablet output.")
    safety = result.get("safety") or {}
    for key in ("executionApproved", "paperTradeEligible", "probabilitiesAllowed", "predictedReturnsAllowed"):
        if safety.get(key) is not False:
            raise RuntimeError(f"Safety contract violation: {key} must remain false.")
    rankings = result.get("rankings")
    expected = {"V2 Discovery Ensemble", "V3 Prediction Engine", "Precision-first"}
    if not isinstance(rankings, dict) or set(rankings) != expected:
        raise RuntimeError("Not all three source rankers are present.")
    for name, rows in rankings.items():
        if not isinstance(rows, list) or not rows or len(rows) > 10:
            raise RuntimeError(f"Invalid top-10 output for {name}.")
    focus = (result.get("rrfFocus") or {}).get("candidates")
    if not isinstance(focus, list) or len(focus) > 5:
        raise RuntimeError("RRF shortlist must contain zero to five candidates.")
    for candidate in focus:
        if candidate.get("paperTradeEligible") is not False:
            raise RuntimeError("A focus candidate is not explicitly research-only.")
        if candidate.get("series") != "EQ" or candidate.get("marketCapClass") not in {"Small Cap", "Mid Cap"}:
            raise RuntimeError("RRF shortlist contains an ineligible security.")
    consensus = result.get("meanRankConsensus") or {}
    if consensus.get("status") not in {"available", "no_qualifying_consensus_candidates"}:
        raise RuntimeError("Mean-rank consensus did not complete.")
    if not isinstance(consensus.get("candidates"), list):
        raise RuntimeError("Mean-rank consensus candidate list is malformed.")
    html_path = OUTPUT / "athena_predictions.html"
    if not html_path.is_file():
        raise RuntimeError("Tablet HTML output was not created.")
    html = html_path.read_text(encoding="utf-8")
    if "__ATHENA_DATA__" in html:
        raise RuntimeError("HTML data template was not populated.")
    for required in ("Corroborated research shortlist", "Model rankings", "Fitted ML challengers", "Risk and execution gate"):
        if required not in html:
            raise RuntimeError(f"HTML is missing required section: {required}")


def main() -> int:
    dashboard = json.loads((ROOT / "dashboard" / "dashboard_data.json").read_text(encoding="utf-8"))
    as_of = str((dashboard.get("summary") or {}).get("latest") or "")
    if not as_of:
        raise RuntimeError("Dashboard snapshot has no verified latest-session date.")
    frozen_before = archive_hashes(as_of)

    run("Python compilation", [sys.executable, "-m", "compileall", "-q", "tablet", "scripts"])
    run("Termux shell syntax", ["bash", "-n", "RUN_ATHENA.sh", "INSTALL_SHORTCUT.sh"])
    run("Tablet regression tests", [sys.executable, "-m", "unittest", "discover", "-s", "tablet", "-p", "test_*.py", "-v"])

    command = [
        sys.executable, "tablet/run_athena_tablet.py",
        "--allow-stale", "--no-refresh", "--output-dir", str(OUTPUT),
    ]
    run("Historical full model and UI integration (pass 1)", command)
    first = read_result()
    validate_result(first, as_of)

    first_repeat_keys = ("status", "freshness", "rankings", "rrfFocus", "meanRankConsensus", "safety", "blockers")
    first_contract = {key: first.get(key) for key in first_repeat_keys}

    run("Historical full model and UI integration (pass 2)", command)
    second = read_result()
    validate_result(second, as_of)
    second_contract = {key: second.get(key) for key in first_repeat_keys}
    if first_contract != second_contract:
        raise RuntimeError("Second run produced different ranking, focus, consensus or safety outputs.")

    frozen_after = archive_hashes(as_of)
    if frozen_before != frozen_after:
        raise RuntimeError("An existing immutable daily archive changed during certification.")

    print("\nCERTIFICATION_RESULT=PASS", flush=True)
    print(f"VERIFIED_SESSION={as_of}", flush=True)
    print(f"RANKER_ROWS={json.dumps({name: len(rows) for name, rows in second['rankings'].items()}, sort_keys=True)}", flush=True)
    print(f"RRF_CANDIDATES={len(second['rrfFocus']['candidates'])}", flush=True)
    print(f"CONSENSUS_CANDIDATES={len(second['meanRankConsensus']['candidates'])}", flush=True)
    print("SAFETY=RESEARCH_ONLY", flush=True)
    print("REPEAT_RUN=DETERMINISTIC", flush=True)
    print("ARCHIVES=UNCHANGED", flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"\nCERTIFICATION_RESULT=FAIL: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        raise SystemExit(1)
