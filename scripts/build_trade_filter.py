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


def attach_identity_verification(candidates, radar_rows, market_cap_metadata):
    """Attest suggestions against the complete Radar rows built from NSE's security master."""
    metadata = market_cap_metadata if isinstance(market_cap_metadata, dict) else {}
    mapping_available = (
        metadata.get("status") == "available"
        and metadata.get("isinMappingStatus") == "available"
    )
    verified_rows = {}
    for row in radar_rows if isinstance(radar_rows, list) else []:
        if not isinstance(row, dict):
            continue
        key = (str(row.get("symbol") or "").strip().upper(), str(row.get("series") or "").strip().upper())
        if all(key):
            verified_rows[key] = row
    enriched = []
    for candidate in candidates if isinstance(candidates, list) else []:
        if not isinstance(candidate, dict):
            continue
        row = dict(candidate)
        key = (str(row.get("symbol") or "").strip().upper(), str(row.get("series") or "").strip().upper())
        master_row = verified_rows.get(key)
        if not mapping_available:
            row["identityVerified"] = None
        else:
            row["identityVerified"] = bool(
                master_row
                and str(master_row.get("isin") or "").strip().upper()
                    == str(row.get("isin") or "").strip().upper()
                and str(master_row.get("marketCapClass") or "")
                    == str(row.get("marketCapClass") or "")
                and str(master_row.get("assetClass") or "") == "Equity"
            )
        enriched.append(row)
    return enriched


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
    candidates = attach_identity_verification(
        payload.get("suggestions", []),
        payload.get("radar", []),
        payload.get("marketCap", {}),
    )
    report = evaluate_universe(candidates, observations)
    report["identityVerificationSource"] = "Exact symbol/series/ISIN and AMFI class match against the full NSE security-master-derived Radar universe."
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
