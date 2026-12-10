#!/usr/bin/env python3
"""Thin tablet controller for Project Athena's GitHub-hosted daily data pipeline."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "VenkataPrashanth1507/Project-Athena"
MAIN_BRANCH = "main"
DASHBOARD_WORKFLOW = "athena_dashboard.yml"
UPSTOX_WORKFLOW = "athena-upstox-daily-refresh.yml"
DASHBOARD_URL = "https://project-athena-dashboard.onrender.com"
ACTIONS_URL = f"https://github.com/{REPOSITORY}/actions"
ACTIVE_STATUSES = {"queued", "in_progress", "inprogress", "waiting", "requested", "pending", "action_required"}


def parse_utc(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def select_active_run(runs: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    candidates = [
        item for item in runs
        if item.get("headBranch") == MAIN_BRANCH
        and str(item.get("status", "")).lower() in ACTIVE_STATUSES
    ]
    return max(
        candidates,
        key=lambda item: parse_utc(item.get("createdAt")) or datetime.min.replace(tzinfo=timezone.utc),
        default=None,
    )


def select_dispatched_run(
    runs: Sequence[dict[str, Any]],
    started_at: datetime,
    previously_seen_ids: set[str] | None = None,
) -> dict[str, Any] | None:
    """Select only a new manual run on main, excluding IDs seen before dispatch."""
    previously_seen_ids = previously_seen_ids or set()
    candidates = []
    for item in runs:
        created = parse_utc(item.get("createdAt"))
        run_id = str(item.get("databaseId", ""))
        if (
            run_id not in previously_seen_ids
            and item.get("headBranch") == MAIN_BRANCH
            and item.get("event") == "workflow_dispatch"
            and created is not None
            and created >= started_at
        ):
            candidates.append(item)
    return max(
        candidates,
        key=lambda item: parse_utc(item.get("createdAt")) or started_at,
        default=None,
    )


def select_followup_run(
    runs: Sequence[dict[str, Any]],
    upstream_created_at: datetime | None,
) -> dict[str, Any] | None:
    """Select the Upstox workflow_run started by this EOD run, not a scheduled run."""
    candidates = []
    for item in runs:
        created = parse_utc(item.get("createdAt"))
        if (
            item.get("headBranch") == MAIN_BRANCH
            and item.get("event") == "workflow_run"
            and created is not None
            and (upstream_created_at is None or created >= upstream_created_at)
        ):
            candidates.append(item)
    return max(
        candidates,
        key=lambda item: parse_utc(item.get("createdAt")) or datetime.min.replace(tzinfo=timezone.utc),
        default=None,
    )


def _command(args: Sequence[str], *, check: bool = True, timeout: int | None = 60) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            list(args), cwd=ROOT, text=True, capture_output=True,
            timeout=timeout, check=False,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(f"Required command is not installed: {args[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"Command timed out: {' '.join(args)}") from exc
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout or "No command output").strip()
        raise RuntimeError(f"Command failed ({result.returncode}): {' '.join(args)}\n{detail[-1800:]}")
    return result


def require_github_cli() -> None:
    if shutil.which("gh") is None:
        raise RuntimeError(
            "GitHub CLI is missing inside Debian. Run: apt-get update && apt-get install -y gh\n"
            "Then authenticate once with: python3 scripts/athena_tablet.py setup"
        )
    auth = _command(["gh", "auth", "status", "--hostname", "github.com"], check=False)
    if auth.returncode != 0:
        raise RuntimeError(
            "GitHub CLI is not authenticated for this private repository. Run: "
            "python scripts/athena_tablet.py setup. Never paste a token into chat."
        )


def _list_runs(workflow: str) -> list[dict[str, Any]]:
    fields = "databaseId,url,status,conclusion,event,createdAt,headBranch"
    result = _command([
        "gh", "run", "list", "--repo", REPOSITORY, "--workflow", workflow,
        "--branch", MAIN_BRANCH, "--limit", "20", "--json", fields,
    ])
    try:
        value = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"GitHub CLI returned invalid JSON for {workflow}") from exc
    if not isinstance(value, list):
        raise RuntimeError(f"Unexpected GitHub run-list response for {workflow}")
    return value


def _print_run(label: str, run: dict[str, Any], note: str | None = None) -> None:
    print(f"{label}: {run.get('status', 'unknown')} / {run.get('conclusion') or 'not finished'}")
    print(f"Run ID: {run.get('databaseId', 'unknown')}")
    print(f"URL: {run.get('url') or ACTIONS_URL}")
    if note:
        print(note)


def _dispatch_dashboard() -> dict[str, Any]:
    require_github_cli()
    runs_before = _list_runs(DASHBOARD_WORKFLOW)
    active = select_active_run(runs_before)
    if active:
        _print_run(
            "Dashboard refresh", active,
            "An existing main-branch run is already active; no duplicate was queued.",
        )
        return active

    previously_seen_ids = {
        str(item.get("databaseId"))
        for item in runs_before
        if item.get("databaseId") is not None
    }
    started_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    _command([
        "gh", "workflow", "run", DASHBOARD_WORKFLOW,
        "--repo", REPOSITORY, "--ref", MAIN_BRANCH,
        "-f", "mode=incremental", "-f", "sessions=500",
    ])
    for _ in range(30):
        dispatched = select_dispatched_run(
            _list_runs(DASHBOARD_WORKFLOW),
            started_at,
            previously_seen_ids,
        )
        if dispatched:
            _print_run(
                "Dashboard refresh", dispatched,
                "GitHub Actions now owns the job. It continues even if Termux is closed.",
            )
            return dispatched
        time.sleep(2)
    raise RuntimeError(
        "GitHub accepted the dispatch command but no run ID appeared within 60 seconds. "
        f"Check {ACTIONS_URL} before trying again."
    )


def _watch_one(run: dict[str, Any], label: str) -> int:
    run_id = str(run.get("databaseId", "")).strip()
    if not run_id.isdigit():
        raise RuntimeError(f"Cannot watch {label}: its numeric run ID is missing.")
    try:
        # Stream GitHub's live job progress directly into the Termux widget.
        result = subprocess.run(
            [
                "gh", "run", "watch", run_id, "--repo", REPOSITORY,
                "--interval", "30", "--exit-status",
            ],
            cwd=ROOT,
            text=True,
            check=False,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("GitHub CLI is unavailable while watching the workflow.") from exc
    if result.returncode != 0:
        print()
        print(f"{label} failed. Inspect: {run.get('url') or ACTIONS_URL}", file=sys.stderr)
        return result.returncode or 1
    return 0


def _watch(run: dict[str, Any]) -> int:
    result = _watch_one(run, "NSE dashboard refresh")
    if result != 0:
        return result

    upstream_created = parse_utc(run.get("createdAt"))
    print()
    print("Waiting for the dependent Upstox refresh to start...")
    followup = None
    for _ in range(60):
        followup = select_followup_run(_list_runs(UPSTOX_WORKFLOW), upstream_created)
        if followup:
            break
        time.sleep(5)

    if followup is None:
        print(
            "The NSE dashboard pipeline succeeded, but the dependent Upstox workflow "
            f"has not appeared yet. Check {ACTIONS_URL}",
            file=sys.stderr,
        )
        return 3

    _print_run("Upstox incremental refresh", followup)
    result = _watch_one(followup, "Upstox incremental refresh")
    if result != 0:
        return result

    print()
    print(f"Dashboard: {DASHBOARD_URL}")
    print("Both the NSE dashboard pipeline and its dependent Upstox refresh completed successfully.")
    return 0


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def local_data_summary() -> dict[str, Any]:
    market = _read_json(ROOT / "data" / "manifest.json") or {}
    dashboard = _read_json(ROOT / "dashboard" / "dashboard_data.json") or {}
    upstox = _read_json(ROOT / "data" / "upstox" / "manifest.json") or {}
    suggestions = _read_json(ROOT / "data" / "suggestions" / "current.json") or {}
    sessions = market.get("sessions")
    latest = max(sessions, default=None) if isinstance(sessions, dict) and sessions else None
    summary = dashboard.get("summary") if isinstance(dashboard.get("summary"), dict) else {}
    return {
        "local_branch": _command(["git", "branch", "--show-current"], check=False).stdout.strip() or "unknown",
        "local_commit": _command(["git", "rev-parse", "--short", "HEAD"], check=False).stdout.strip() or "unknown",
        "latest_verified_nse_session": latest,
        "verified_nse_session_count": len(sessions) if isinstance(sessions, dict) else 0,
        "dashboard_latest_session": summary.get("latest"),
        "dashboard_radar_rows": summary.get("radarUniverseRows"),
        "assistant_forecast_date": suggestions.get("forecastDate"),
        "assistant_research_candidates": suggestions.get("researchCandidateCount"),
        "upstox_corpus_through": upstox.get("to_date"),
        "upstox_selected_isins": upstox.get("selected_isins"),
        "upstox_unresolved_isins": upstox.get("unresolved_selected_isin_count"),
        "upstox_training_ready": upstox.get("training_ready", False),
    }


def status() -> int:
    print("ATHENA TABLET STATUS")
    print(json.dumps(local_data_summary(), indent=2, ensure_ascii=False))
    if shutil.which("gh") is None:
        print("\nGitHub CLI: NOT INSTALLED")
        return 0
    auth = _command(["gh", "auth", "status", "--hostname", "github.com"], check=False)
    print(f"\nGitHub authentication: {'OK' if auth.returncode == 0 else 'NOT AUTHENTICATED'}")
    if auth.returncode == 0:
        for label, workflow in (
            ("Latest dashboard pipeline", DASHBOARD_WORKFLOW),
            ("Latest Upstox refresh", UPSTOX_WORKFLOW),
        ):
            try:
                runs = _list_runs(workflow)
                latest_run = max(
                    runs,
                    key=lambda item: parse_utc(item.get("createdAt")) or datetime.min.replace(tzinfo=timezone.utc),
                    default=None,
                )
                if latest_run:
                    _print_run(label, latest_run)
                else:
                    print(f"{label}: no main-branch runs found")
            except RuntimeError as exc:
                print(f"{label}: unavailable ({exc})")
    return 0


def install_or_update_github_cli() -> None:
    """Install the current, checksum-verified GitHub CLI package from its official APT repo."""
    if shutil.which("apt-get") is None or os.geteuid() != 0:
        raise RuntimeError("Run setup as root inside Debian so the official GitHub CLI package can be installed.")

    _command(["apt-get", "update"], timeout=None)
    _command(
        ["apt-get", "install", "-y", "ca-certificates", "curl", "gnupg"],
        timeout=None,
    )

    keyring_path = Path("/etc/apt/keyrings/githubcli-archive-keyring.gpg")
    download_path = Path("/tmp/githubcli-archive-keyring.gpg")
    _command(["mkdir", "-p", "-m", "755", "/etc/apt/keyrings"])
    _command([
        "curl", "-fsSL", "-o", str(download_path),
        "https://cli.github.com/packages/githubcli-archive-keyring.gpg",
    ], timeout=None)

    keyring_digest = hashlib.sha256(download_path.read_bytes()).hexdigest()
    expected_digest = "6084d5d7bd8e288441e0e94fc6275570895da18e6751f70f057485dc2d1a811b"
    if keyring_digest != expected_digest:
        raise RuntimeError("GitHub CLI signing-key checksum did not match the official published SHA-256.")

    keyring_path.write_bytes(download_path.read_bytes())
    _command(["chmod", "go+r", str(keyring_path)])
    architecture = _command(["dpkg", "--print-architecture"]).stdout.strip()
    if not architecture:
        raise RuntimeError("Could not determine Debian package architecture.")

    source_file = Path("/etc/apt/sources.list.d/github-cli.list")
    source_file.write_text(
        f"deb [arch={architecture} signed-by={keyring_path}] https://cli.github.com/packages stable main" + chr(10),
        encoding="utf-8",
    )
    _command(["apt-get", "update"], timeout=None)
    _command(["apt-get", "install", "-y", "gh"], timeout=None)


def setup() -> int:
    # Debian's community gh package has had API compatibility problems.
    # Always prefer the official, signed GitHub CLI repository.
    install_or_update_github_cli()
    if _command(["gh", "auth", "status", "--hostname", "github.com"], check=False).returncode != 0:
        print("Starting one-time GitHub device sign-in. Authorize the displayed code in your browser.")
        try:
            # Do not capture this process: GitHub's one-time device code and
            # browser URL must remain visible and interactive in the Termux widget.
            result = subprocess.run(
                [
                    "gh", "auth", "login", "--hostname", "github.com",
                    "--git-protocol", "https", "--web", "--scopes", "repo,workflow",
                ],
                cwd=ROOT,
                text=True,
                check=False,
            )
        except FileNotFoundError as exc:
            raise RuntimeError("GitHub CLI disappeared before authentication began.") from exc
        if result.returncode != 0:
            return result.returncode
    # A pre-existing gh login can lack the workflow OAuth scope even though
    # auth status succeeds. Refresh scopes interactively before declaring setup done.
    try:
        scope_result = subprocess.run(
            [
                "gh", "auth", "refresh", "--hostname", "github.com",
                "--scopes", "repo,workflow",
            ],
            cwd=ROOT,
            text=True,
            check=False,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("GitHub CLI is unavailable while refreshing permissions.") from exc
    if scope_result.returncode != 0:
        return scope_result.returncode
    require_github_cli()
    print("Setup complete. GitHub Actions can now be dispatched from the tablet.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("setup", help="Install GitHub CLI and complete one-time device authentication")
    sub.add_parser("status", help="Show local data age and latest remote workflow runs")
    refresh = sub.add_parser("refresh", help="Dispatch the main EOD data/dashboard pipeline")
    refresh.add_argument("--watch", action="store_true", help="Wait for the cloud run to finish")
    args = parser.parse_args(argv)
    try:
        if args.command == "setup":
            return setup()
        if args.command == "status":
            return status()
        if args.command == "refresh":
            run = _dispatch_dashboard()
            return _watch(run) if args.watch else 0
    except RuntimeError as exc:
        print(f"ATHENA: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
