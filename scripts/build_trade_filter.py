#!/usr/bin/env python3
"""Attach independent fail-closed tradeability assessments to dashboard exports."""
from __future__ import annotations
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from trade_filter import evaluate_universe


def main():
    dashboard = ROOT / "dashboard"
    data_path = dashboard / "dashboard_data.json"
    html_path = dashboard / "index.html"
    observations_path = ROOT / "data" / "tradeability" / "observations.json"
    payload = json.loads(data_path.read_text(encoding="utf-8"))
    observations = {}
    observation_file_status = "missing"
    observation_file_error = None
    if observations_path.exists():
        try:
            raw = json.loads(observations_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or not isinstance(raw.get("observations"), dict):
                raise ValueError("Expected an object with an observations map")
            observations = raw["observations"]
            observation_file_status = "loaded"
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            observation_file_status = "invalid"
            observation_file_error = type(exc).__name__
            observations = {}
    candidates = payload.get("suggestions", [])
    report = evaluate_universe(candidates, observations)
    report["source"] = "Project Athena independent Trade Filter"
    report["observationFile"] = "data/tradeability/observations.json"
    report["observationFileStatus"] = observation_file_status
    report["observationFileError"] = observation_file_error
    if observation_file_status != "loaded":
        report["dataLimitations"].append("Observation file status: " + observation_file_status + "; all execution observations are treated as unverified.")
    payload["tradeFilter"] = report
    pretty = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
    compact = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    for name, content in (("dashboard_data.json", pretty),):
        (dashboard / name).write_text(content, encoding="utf-8")
    html = html_path.read_text(encoding="utf-8")
    pattern = r'(<script id="payload" type="application/json">).*?(</script>)'
    match = re.search(pattern, html, flags=re.S)
    if not match:
        raise RuntimeError("Dashboard payload script tag not found; refusing to publish an unbound Trade Filter panel.")
    safe = compact.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    html = re.sub(pattern, lambda m: m.group(1) + safe + m.group(2), html, count=1, flags=re.S)
    if 'src="trade_filter.js"' not in html:
        html = html.replace('<script src="dashboard_app.js" defer></script>',
                            '<script src="dashboard_app.js" defer></script><script src="trade_filter.js" defer></script>')
    html_path.write_text(html, encoding="utf-8")
    print(json.dumps({"status": "built", "candidates": report["candidateCount"],
                      "conditionalPaperEligible": report["conditionalPaperEligible"],
                      "researchOnly": report["researchOnly"], "untradeable": report["untradeable"]}))


if __name__ == "__main__":
    main()
