#!/usr/bin/env python3
"""Prepare and independently verify a private, authorised NSE corporate-action export.

The script never scrapes the NSE website and never writes licensed source data
into Git. Secrets are read from the Actions environment and all files stay in
gitignored data/rights, data/corporate_actions, or build/ locations.
"""
from __future__ import annotations

import base64
import gzip
import json
import os
import sys
from datetime import date
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build" / "athena-audit"
RIGHTS_PATH = ROOT / "data" / "rights" / "data_use_authorisations.json"
EXPORT_PATH = OUT / "authorised_nse_corporate_actions_input.json"
SUMMARY_PATH = OUT / "corporate_action_evidence_ingest.json"
LEDGER_PATH = OUT / "verified_corporate_actions.json"
APP_URL = os.getenv("ATHENA_APP_URL", "https://project-athena-dashboard.onrender.com").rstrip("/")
TOKEN = os.getenv("UPSTOX_ANALYTICS_TOKEN", "").strip()
MAX_SECRET_BYTES = 48_000


def write_summary(status: str, **fields) -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    result = {
        "status": status,
        "raw_market_data_exposed": False,
        "private_source_files_written_to_git": False,
        **fields,
    }
    SUMMARY_PATH.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": status,
        "corporate_action_coverage_verified": result.get("corporate_action_coverage_verified", False),
        "matched_events": result.get("matched_events", 0),
        "unmatched_nse_events": result.get("unmatched_nse_events", 0),
        "unmatched_upstox_events": result.get("unmatched_upstox_events", 0),
        "reason_code": result.get("reason_code"),
    }), flush=True)
    return result


def private_corpus_window() -> tuple[date, date]:
    if not TOKEN or not APP_URL.startswith("https://"):
        raise RuntimeError("private_corpus_connection_unavailable")
    response = requests.get(
        APP_URL + "/api/internal/upstox/sync-state",
        headers={"Authorization": "Bearer " + TOKEN, "Accept": "application/json"},
        timeout=(20, 60),
    )
    response.raise_for_status()
    payload = response.json()
    corpus = payload.get("corpus") if isinstance(payload, dict) else {}
    corpus = corpus if isinstance(corpus, dict) else {}
    start = date.fromisoformat(str(corpus.get("fromDate") or os.getenv("ATHENA_FROM_DATE") or ""))
    end_raw = corpus.get("toDate")
    if not end_raw:
        raise RuntimeError("private_corpus_end_date_unavailable")
    end = date.fromisoformat(str(end_raw)[:10])
    if end < start:
        raise RuntimeError("private_corpus_window_invalid")
    return start, end


def decode_export(encoded: str) -> bytes:
    if len(encoded.encode("utf-8")) > MAX_SECRET_BYTES:
        raise RuntimeError("export_secret_exceeds_github_secret_size_limit")
    raw = base64.b64decode(encoded, validate=True)
    if len(raw) > MAX_SECRET_BYTES:
        raise RuntimeError("export_secret_exceeds_github_secret_size_limit")
    try:
        return gzip.decompress(raw)
    except (OSError, EOFError) as exc:
        raise RuntimeError("corporate_action_export_is_not_valid_gzip") from exc


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    if LEDGER_PATH.exists():
        LEDGER_PATH.unlink()
    RIGHTS_PATH.parent.mkdir(parents=True, exist_ok=True)

    rights_secret = os.getenv("ATHENA_DATA_USE_AUTHORIZATIONS_JSON", "").strip()
    export_secret = os.getenv("ATHENA_CORPORATE_ACTIONS_EXPORT_GZIP_B64", "").strip()
    if not rights_secret or not export_secret:
        write_summary(
            "blocked_missing_authorised_evidence",
            reason_code="missing_rights_manifest_or_authorised_export",
            corporate_action_coverage_verified=False,
        )
        return 0

    try:
        rights_payload = json.loads(rights_secret)
        if not isinstance(rights_payload, dict):
            raise RuntimeError("rights_manifest_invalid")
        RIGHTS_PATH.write_text(json.dumps(rights_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        try:
            RIGHTS_PATH.chmod(0o600)
        except OSError:
            pass

        start, end = private_corpus_window()
        from nse_data_rights import audit_data_rights
        rights = audit_data_rights(ROOT, start.isoformat(), end.isoformat())
        if rights.get("training_use_verified") is not True:
            write_summary(
                "blocked_rights_scope",
                reason_code="written_rights_do_not_cover_complete_panel_window",
                rights_status=rights.get("status"),
                rights_error_count=len(rights.get("errors") or []),
                expected_from_date=start.isoformat(),
                expected_to_date=end.isoformat(),
                corporate_action_coverage_verified=False,
            )
            return 0

        references = (
            rights.get("product_agreement_references") or {}
        ).get("NSE_CM_CORPORATE_ACTIONS") or []
        if not references:
            write_summary(
                "blocked_rights_scope",
                reason_code="missing_nse_corporate_action_agreement_reference",
                corporate_action_coverage_verified=False,
            )
            return 0

        export_bytes = decode_export(export_secret)
        export_payload = json.loads(export_bytes.decode("utf-8"))
        if not isinstance(export_payload, dict):
            raise RuntimeError("corporate_action_export_invalid")
        OUT.mkdir(parents=True, exist_ok=True)
        EXPORT_PATH.write_bytes(export_bytes)
        try:
            EXPORT_PATH.chmod(0o600)
        except OSError:
            pass

        from nse_corporate_actions import import_authorised_export
        import_report = import_authorised_export(
            ROOT, EXPORT_PATH, start, end, str(references[0])
        )
        from verify_nse_corporate_actions import audit_and_build_ledger
        audit = audit_and_build_ledger(start, end)
        verified = audit.get("corporate_action_coverage_verified") is True
        write_summary(
            "verified" if verified else "incomplete",
            reason_code=None if verified else "independent_cross_source_audit_failed",
            expected_from_date=start.isoformat(),
            expected_to_date=end.isoformat(),
            authorised_export_rows=import_report.get("rows_returned", 0),
            rights_status=rights.get("status"),
            rights_product_count=len(rights.get("covered_data_products") or []),
            corporate_action_coverage_verified=verified,
            matched_events=audit.get("matched_events", 0),
            unmatched_nse_events=audit.get("unmatched_nse_events", 0),
            unmatched_upstox_events=audit.get("unmatched_upstox_events", 0),
            term_mismatches=audit.get("term_mismatches", 0),
            instrument_action_checks_unverified=audit.get("instrument_action_checks_unverified", 0),
            instrument_action_checks_stale=audit.get("instrument_action_checks_stale", 0),
            audit_report_path="build/athena-audit/corporate_action_verification_audit.json",
            ledger_path="build/athena-audit/verified_corporate_actions.json" if verified else None,
        )
        return 0
    except Exception as exc:
        if LEDGER_PATH.exists():
            LEDGER_PATH.unlink()
        write_summary(
            "blocked_or_invalid",
            reason_code=type(exc).__name__,
            corporate_action_coverage_verified=False,
        )
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
