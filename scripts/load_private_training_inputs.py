#!/usr/bin/env python3
"""Load private Athena training evidence from GitHub Actions secrets.

Sensitive agreements and licensed corporate-action exports remain out of the
public repository. This script materialises them only in the ephemeral runner.
It validates evidence against the panel's full date window and never prints
secret values.
"""
from __future__ import annotations

import base64
import gzip
import json
import os
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RIGHTS_ENV = "ATHENA_DATA_USE_AUTHORIZATIONS_JSON"
ACTIONS_ENV = "ATHENA_CORPORATE_ACTIONS_EXPORT_GZIP_B64"


def _load_window(root: Path) -> tuple[str, str]:
    manifest_path = root / "data" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    sessions = manifest.get("sessions")
    if not isinstance(sessions, dict) or not sessions:
        raise ValueError("NSE session manifest is empty; private evidence cannot be scoped")
    dates = sorted(date.fromisoformat(str(value)).isoformat() for value in sessions)
    return dates[0], dates[-1]


def _write_rights_manifest(root: Path, raw: str) -> Path:
    payload = json.loads(raw)
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise ValueError("Private data-use manifest has an unsupported schema")
    if not isinstance(payload.get("authorisations"), list):
        raise ValueError("Private data-use manifest must contain an authorisations array")
    path = root / "data" / "rights" / "data_use_authorisations.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _decode_actions(raw: str) -> dict[str, Any]:
    try:
        compressed = base64.b64decode(raw, validate=True)
        decoded = gzip.decompress(compressed).decode("utf-8")
        payload = json.loads(decoded)
    except Exception as exc:
        raise ValueError("Corporate-action secret must be base64-encoded gzip JSON") from exc
    if not isinstance(payload, dict) or payload.get("source") != "NSE_AUTHORISED_EXPORT":
        raise ValueError("Corporate-action export must identify NSE_AUTHORISED_EXPORT")
    if payload.get("coverage_complete") is not True:
        raise ValueError("Corporate-action export does not attest complete coverage")
    if not isinstance(payload.get("actions"), list):
        raise ValueError("Corporate-action export must contain an actions array")
    for index, row in enumerate(payload["actions"]):
        if not isinstance(row, dict):
            raise ValueError(f"Corporate-action row {index} is not an object")
        symbol = str(row.get("symbol") or row.get("Symbol") or "").strip()
        ex_date = row.get("exDate") or row.get("ex_date") or row.get("exdate")
        if not symbol or not ex_date:
            raise ValueError(f"Corporate-action row {index} lacks symbol or ex-date")
    return payload


def prepare(root: Path = ROOT, env: dict[str, str] | None = None) -> dict[str, Any]:
    env = os.environ if env is None else env
    start, end = _load_window(root)
    result: dict[str, Any] = {
        "coverage_start": start,
        "coverage_end": end,
        "rights_manifest": "existing_or_not_supplied",
        "corporate_action_export": "existing_or_not_supplied",
    }

    rights_raw = env.get(RIGHTS_ENV, "").strip()
    if rights_raw:
        _write_rights_manifest(root, rights_raw)
        result["rights_manifest"] = "loaded_ephemerally"

    from nse_data_rights import audit_data_rights

    rights = audit_data_rights(root, start, end)
    result["rights_status"] = rights.get("status", "unknown")
    result["rights_training_verified"] = rights.get("training_use_verified") is True

    actions_raw = env.get(ACTIONS_ENV, "").strip()
    if not actions_raw:
        return result
    if not result["rights_training_verified"]:
        raise ValueError("Corporate-action secret supplied, but the full source-specific training rights audit did not pass")

    payload = _decode_actions(actions_raw)
    if payload.get("from_date") != start or payload.get("to_date") != end:
        raise ValueError(f"Corporate-action export must cover exactly {start} through {end}")

    refs = (rights.get("product_agreement_references") or {}).get("NSE_CM_CORPORATE_ACTIONS", [])
    if not refs:
        raise ValueError("No reviewed NSE corporate-action ML-training agreement reference is available")

    # Use an agreement reference that the rights audit itself has admitted.
    evidence = sorted(str(ref).strip() for ref in refs if str(ref).strip())[0]
    from nse_corporate_actions import import_authorised_export

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json", delete=False) as stream:
        json.dump(payload, stream, ensure_ascii=False)
        temp_path = Path(stream.name)
    try:
        report = import_authorised_export(
            root, temp_path, date.fromisoformat(start), date.fromisoformat(end), evidence
        )
    finally:
        temp_path.unlink(missing_ok=True)

    result["corporate_action_export"] = "loaded_ephemerally"
    result["corporate_action_rows"] = int(report.get("rows_returned", 0))
    result["corporate_action_rights_match"] = True
    return result


def main() -> int:
    try:
        result = prepare()
    except Exception as exc:
        # Do not echo exception contents from JSON parsing or input values.
        print(json.dumps({"status": "invalid_private_training_input", "error_type": type(exc).__name__}))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
