#!/usr/bin/env python3
"""Read-only Athena research-readiness gate for weekend and pre-market checks.

The gate verifies data freshness and provenance before allowing a stale shortlist
to be described as current. It never writes files, calls market APIs or emits secrets.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]

try:
    from build_audited_training_panel import audit_amfi_history, verify_source_sessions
except ImportError:
    from scripts.build_audited_training_panel import audit_amfi_history, verify_source_sessions


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path.relative_to(ROOT)} must contain a JSON object")
    return value


def _flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


def inspect_readiness(
    root: Path = ROOT,
    *,
    today: date | None = None,
    max_age_days: int = 3,
) -> dict[str, Any]:
    """Return a deterministic, read-only readiness report."""
    root = Path(root)
    today = today or datetime.now(ZoneInfo("Asia/Kolkata")).date()
    blockers: list[str] = []
    warnings: list[str] = []
    evidence: dict[str, Any] = {}

    manifest_path = root / "data" / "manifest.json"
    if not manifest_path.is_file():
        blockers.append("NSE session manifest is missing")
        manifest: dict[str, Any] = {}
        sessions: list[str] = []
    else:
        try:
            manifest = _read_json(manifest_path)
            raw_sessions = manifest.get("sessions", {})
            sessions = sorted(str(key) for key in raw_sessions) if isinstance(raw_sessions, dict) else []
            if not sessions:
                blockers.append("NSE session manifest contains no verified sessions")
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            manifest = {}
            sessions = []
            blockers.append(f"NSE session manifest is unreadable ({type(exc).__name__})")

    latest_session = sessions[-1] if sessions else None
    if latest_session:
        try:
            latest_date = date.fromisoformat(latest_session)
            age = (today - latest_date).days
            evidence["latest_verified_session"] = latest_session
            evidence["session_age_calendar_days"] = age
            if age < 0:
                blockers.append("NSE manifest contains a future-dated session")
            elif age > max_age_days:
                blockers.append(
                    f"Market data is stale: latest verified session {latest_session} "
                    f"is {age} calendar days old (maximum {max_age_days})"
                )
        except ValueError:
            blockers.append("Latest NSE session key is not a valid ISO date")

        try:
            source_audit = verify_source_sessions(root, manifest)
            evidence["nse_source_audit"] = {
                "checked": source_audit.get("checked"),
                "expected": source_audit.get("expected"),
                "all_verified": bool(source_audit.get("all_verified")),
                "missing_count": len(source_audit.get("missing", [])),
                "mismatch_count": len(source_audit.get("mismatched", [])),
            }
            if not source_audit.get("all_verified"):
                blockers.append("NSE raw-source provenance audit did not verify every manifest session")
        except Exception as exc:
            blockers.append(f"NSE raw-source audit failed ({type(exc).__name__})")

        period = latest_session[:7]
        partition = root / "data" / "normalized" / f"sec_bhavdata_full_{period}.parquet"
        if not partition.is_file():
            blockers.append(f"Normalized Parquet partition is missing for latest session {period}")
        else:
            try:
                latest_rows = pd.read_parquet(partition, columns=["EXCHANGE_DATE"])
                dates = pd.to_datetime(latest_rows["EXCHANGE_DATE"], errors="coerce").dt.strftime("%Y-%m-%d")
                partition_latest = dates.dropna().max()
                evidence["latest_normalized_session"] = partition_latest
                if partition_latest != latest_session:
                    blockers.append(
                        f"Normalized history ends at {partition_latest}, not manifest session {latest_session}"
                    )
            except Exception as exc:
                blockers.append(f"Latest normalized Parquet partition could not be verified ({type(exc).__name__})")

        try:
            amfi_audit = audit_amfi_history(root)
            evidence["amfi_audit"] = {
                "valid": bool(amfi_audit.get("valid")),
                "snapshots": amfi_audit.get("snapshots"),
                "valid_snapshots": amfi_audit.get("valid_snapshots"),
                "errors_count": len(amfi_audit.get("errors", [])),
            }
            if not amfi_audit.get("valid"):
                blockers.append("AMFI point-in-time archive audit failed")
        except Exception as exc:
            blockers.append(f"AMFI archive audit failed ({type(exc).__name__})")

    shadow_path = root / "data" / "shadow" / "current.json"
    focus_path = root / "data" / "focus" / "current.json"
    shadow: dict[str, Any] = {}
    focus: dict[str, Any] = {}
    for name, path in (("shadow", shadow_path), ("focus", focus_path)):
        try:
            if not path.is_file():
                raise FileNotFoundError
            payload = _read_json(path)
            if name == "shadow":
                shadow = payload
            else:
                focus = payload
            evidence[f"{name}_as_of"] = payload.get("asOf")
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            blockers.append(f"{name.title()} current snapshot is missing or unreadable ({type(exc).__name__})")

    if latest_session and shadow:
        if shadow.get("status") != "shadow_rankings_only":
            blockers.append("Shadow snapshot is not a valid rank-only research snapshot")
        if shadow.get("asOf") != latest_session:
            blockers.append("Shadow ranking snapshot does not match the latest verified market session")
        if shadow.get("predictedReturns") is not False or shadow.get("probabilities") is not False:
            blockers.append("Shadow snapshot violates the rank-only prediction contract")

    if latest_session and focus:
        if focus.get("asOf") != latest_session:
            blockers.append("Focus shortlist does not match the latest verified market session")
        if focus.get("status") not in {"shortlist_ready", "no_qualifying_candidates"}:
            blockers.append(f"Focus shortlist status is not publishable ({focus.get('status')})")
        candidates = focus.get("candidates", [])
        if not isinstance(candidates, list) or len(candidates) > 5:
            blockers.append("Focus shortlist violates the maximum-five-candidate contract")
        else:
            for row in candidates:
                if not isinstance(row, dict):
                    blockers.append("Focus shortlist contains a malformed candidate")
                    break
                if row.get("series") != "EQ" or row.get("marketCapClass") not in {"Small Cap", "Mid Cap"}:
                    blockers.append("Focus shortlist contains a non-eligible instrument")
                    break
                if row.get("paperTradeEligible") is not False:
                    blockers.append("A focus candidate is not explicitly blocked from paper trading")
                    break
        evidence["focus_candidate_count"] = len(candidates) if isinstance(candidates, list) else None

    suggestions_path = root / "data" / "suggestions" / "current.json"
    if suggestions_path.is_file():
        try:
            suggestions = _read_json(suggestions_path)
            research_count = int(suggestions.get("researchCandidateCount", len(suggestions.get("researchCandidates", []))) or 0)
            executable_count = int(suggestions.get("executableCandidateCount", len(suggestions.get("candidates", []))) or 0)
            evidence["suggestion_research_candidate_count"] = research_count
            evidence["suggestion_executable_candidate_count"] = executable_count
            evidence["suggestion_forecast_date"] = suggestions.get("forecastDate")
            evidence["suggestion_target_session"] = suggestions.get("targetSession")
            evidence["suggestion_discovery_as_of"] = suggestions.get("discoveryAsOf")
            if research_count == 0:
                warnings.append("Latest Suggestions batch contains no research candidates")
            if executable_count == 0:
                warnings.append("No executable trade setup is published; paper-trading remains disabled")
            if latest_session:
                try:
                    forecast_date = date.fromisoformat(str(suggestions.get("forecastDate") or ""))
                    target_session = date.fromisoformat(str(suggestions.get("targetSession") or ""))
                    discovery_as_of = date.fromisoformat(str(suggestions.get("discoveryAsOf") or ""))
                    verified_session = date.fromisoformat(latest_session)
                    if forecast_date != target_session:
                        blockers.append("Suggestions forecastDate and targetSession do not match")
                    if target_session <= verified_session:
                        blockers.append("Suggestions target session is not after the latest verified market session")
                    if discovery_as_of.isoformat() != latest_session:
                        blockers.append("Suggestions discovery snapshot does not match the latest verified market session")
                except ValueError:
                    blockers.append("Suggestions forecastDate, targetSession or discoveryAsOf is missing or invalid")
                verification = suggestions.get("twoPassVerification")
                if not isinstance(verification, dict) or verification.get("status") != "passed":
                    blockers.append("Suggestions two-pass verification has not passed")
                else:
                    pass1 = verification.get("pass1")
                    pass2 = verification.get("pass2")
                    if not isinstance(pass1, dict) or pass1.get("status") != "passed":
                        blockers.append("Suggestions pass-one ranking verification has not passed")
                    elif pass1.get("asOf") != latest_session:
                        blockers.append("Suggestions pass-one ranking verification is for a stale session")
                    if not isinstance(pass2, dict) or not isinstance(pass2.get("checks"), list) or not pass2.get("checks"):
                        blockers.append("Suggestions independent pass-two verification has no recorded checks")
                    elif pass2.get("status") not in (None, "passed"):
                        blockers.append("Suggestions independent pass-two verification has not passed")
                if suggestions.get("discoveryStatus") not in {"available", "no_discoveries"}:
                    blockers.append("Suggestions discovery status is not verified and publishable")
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            blockers.append("Suggestions snapshot is unreadable or has an invalid schema")
    else:
        blockers.append("Suggestions snapshot is missing")
    upstox_path = root / "data" / "upstox" / "manifest.json"
    if upstox_path.is_file():
        try:
            upstox = _read_json(upstox_path)
            evidence["upstox_status"] = upstox.get("status")
            evidence["upstox_training_ready"] = bool(upstox.get("training_ready"))
            evidence["upstox_candle_coverage_pct"] = upstox.get("candle_coverage_pct")
            if not upstox.get("training_ready"):
                warnings.append("Upstox model-training gate remains closed; no calibrated ML probabilities may be presented")
        except (OSError, ValueError, json.JSONDecodeError):
            warnings.append("Upstox manifest is unreadable")
    else:
        warnings.append("Upstox historical-data manifest is missing")

    for relative in ("dashboard/index.html", "dashboard/dashboard_data.json"):
        if not (root / relative).is_file():
            blockers.append(f"Dashboard build output is missing: {relative}")

    token_configured = _flag("UPSTOX_TOKEN_CONFIGURED")
    job_secret_configured = _flag("ATHENA_JOB_SECRET_CONFIGURED")
    evidence["upstox_secret_configured"] = token_configured
    evidence["render_job_secret_configured"] = job_secret_configured
    if not token_configured:
        warnings.append("UPSTOX_ANALYTICS_TOKEN is not configured for the daily historical refresh")
    if not job_secret_configured:
        warnings.append("ATHENA_JOB_SECRET is not configured for the Render EOD trigger")

    ready = not blockers
    return {
        "schema_version": 1,
        "checked_on_ist": today.isoformat(),
        "status": "READY_RESEARCH_SHORTLIST" if ready else "BLOCKED",
        "research_shortlist_ready": ready,
        "execution_approved": False,
        "probabilities_allowed": False,
        "predicted_returns_allowed": False,
        "blockers": blockers,
        "warnings": warnings,
        "evidence": evidence,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-age-days", type=int, default=3)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    if args.max_age_days < 0:
        parser.error("--max-age-days must be non-negative")
    report = inspect_readiness(args.root, max_age_days=args.max_age_days)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["research_shortlist_ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
