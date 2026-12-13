#!/usr/bin/env python3
"""Run Athena's original released rankers from a compact Radar snapshot."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
DASHBOARD = ROOT / "dashboard"
IST = timezone(timedelta(hours=5, minutes=30))
REPO = "VenkataPrashanth1507/Project-Athena"
MAX_FILE_BYTES = 12_000_000


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def gh_token():
    if not shutil.which("gh"):
        return None
    try:
        result = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=12, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    value = result.stdout.strip()
    return value if result.returncode == 0 and value else None


def fetch_main_commit(token: str) -> str | None:
    """Resolve main once so every private input in a run comes from one commit."""
    url = f"https://api.github.com/repos/{REPO}/commits/main"
    req = Request(url, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "Athena-Tablet-Console",
    })
    try:
        with urlopen(req, timeout=20) as response:
            body = response.read(128_000)
        commit = json.loads(body.decode("utf-8")).get("sha")
    except (HTTPError, URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return commit if isinstance(commit, str) and re.fullmatch(r"[0-9a-f]{40}", commit) else None


def fetch_private_file(path: str, token: str, commit: str):
    url = f"https://api.github.com/repos/{REPO}/contents/{quote(path, safe='/')}?ref={commit}"
    req = Request(url, headers={
        "Authorization": f"Bearer {token}",
        # GitHub's documented raw media type returns file bytes directly.
        # The previous raw+json variant could yield a non-file response on
        # Android's urllib client, which then failed JSON validation.
        "Accept": "application/vnd.github.raw",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "Athena-Tablet-Console",
    })
    try:
        with urlopen(req, timeout=25) as response:
            body = response.read(MAX_FILE_BYTES + 1)
    except (HTTPError, URLError, TimeoutError, OSError):
        return None
    if len(body) > MAX_FILE_BYTES:
        return None
    # Remove an optional UTF-8 BOM before JSON validation and caching.
    body = body.removeprefix(bytes.fromhex("efbbbf"))
    # Contents API may return either raw bytes or a base64 JSON envelope.
    if body.lstrip().startswith(b"{"):
        try:
            envelope = json.loads(body.decode("utf-8"))
            if envelope.get("encoding") == "base64" and envelope.get("content"):
                return base64.b64decode(envelope["content"])
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            pass
    return body


def load_inputs(no_refresh: bool):
    warnings = []
    bundled = {
        "dashboard/dashboard_data.json": DASHBOARD / "dashboard_data.json",
        "data/model_challenger/current.json": ROOT / "data/model_challenger/current.json",
        "data/upstox/manifest.json": ROOT / "data/upstox/manifest.json",
    }
    cache = ROOT / ".tablet_cache" / "inputs"
    cache.mkdir(parents=True, exist_ok=True)
    token = None if no_refresh else gh_token()
    manifest_path = cache / "snapshot.json"
    source = "bundled private snapshot"

    # Refresh the three inputs as one commit-consistent set. Never partially
    # replace the cache: separate repository revisions can describe different
    # market sessions and model-readiness states.
    if token:
        commit = fetch_main_commit(token)
        if not commit:
            warnings.append("Could not resolve an immutable private-main commit; existing verified cache or bundled files retained.")
        else:
            fetched = {}
            refresh_error = None
            for remote in bundled:
                content = fetch_private_file(remote, token, commit)
                if content is None:
                    refresh_error = f"Could not fetch {remote} from private-main commit {commit[:12]}."
                    break
                try:
                    json.loads(content.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    refresh_error = f"Invalid JSON received for {remote} at private-main commit {commit[:12]}."
                    break
                fetched[remote] = content
            if refresh_error is None and len(fetched) == len(bundled):
                file_hashes = {}
                for remote, content in fetched.items():
                    destination = cache / Path(remote).name
                    temporary = destination.with_suffix(destination.suffix + ".tmp")
                    temporary.write_bytes(content)
                    temporary.replace(destination)
                    file_hashes[remote] = hashlib.sha256(content).hexdigest()
                write_json(manifest_path, {
                    "schemaVersion": 1,
                    "commit": commit,
                    "refreshedAt": datetime.now(IST).isoformat(),
                    "files": file_hashes,
                })
            else:
                warnings.append((refresh_error or "Private-input refresh was incomplete.") + " No partial refresh was accepted.")

    # A cache is usable only when all three files match the same committed
    # manifest. Older unmanifested caches are deliberately ignored.
    cache_manifest = read_json(manifest_path, {})
    cached_files = cache_manifest.get("files") if isinstance(cache_manifest, dict) else {}
    cache_valid = isinstance(cached_files, dict) and len(cached_files) == len(bundled)
    if cache_valid:
        for remote in bundled:
            cached = cache / Path(remote).name
            expected = cached_files.get(remote)
            if not cached.is_file() or not isinstance(expected, str):
                cache_valid = False
                break
            try:
                actual = hashlib.sha256(cached.read_bytes()).hexdigest()
            except OSError:
                cache_valid = False
                break
            if actual != expected:
                cache_valid = False
                break

    def choose(remote: str, bundled_path: Path):
        cached = cache / Path(remote).name
        return cached if cache_valid else bundled_path

    if cache_valid:
        commit_label = str(cache_manifest.get("commit") or "unknown")
        source = (
            f"private GitHub snapshot @{commit_label[:12]}"
            if re.fullmatch(r"[0-9a-f]{40}", commit_label)
            else "verified cached private snapshot"
        )
    elif not no_refresh and not token:
        warnings.append("GitHub CLI is not authenticated. Bundled snapshot used; private refresh was not available.")
    elif any((cache / Path(remote).name).exists() for remote in bundled):
        warnings.append("Unverified or incomplete old cache ignored; bundled snapshot used.")

    payload = read_json(choose("dashboard/dashboard_data.json", bundled["dashboard/dashboard_data.json"]))
    model = read_json(choose("data/model_challenger/current.json", bundled["data/model_challenger/current.json"]), {})
    upstox = read_json(choose("data/upstox/manifest.json", bundled["data/upstox/manifest.json"]), {})
    if not isinstance(payload, dict) or not isinstance(payload.get("summary"), dict):
        raise RuntimeError("Compact dashboard snapshot is missing or invalid.")
    if not isinstance(payload.get("radar"), list) or not payload["radar"]:
        raise RuntimeError("Compact dashboard snapshot contains no Radar rows.")
    return payload, model or {}, upstox or {}, source, warnings


def snapshot_freshness(payload: dict, max_age_days: int, today: date | None = None) -> dict:
    raw = str((payload.get("summary") or {}).get("latest") or "")
    try:
        session = date.fromisoformat(raw)
    except ValueError:
        return {"asOf": raw or None, "ageDays": None, "fresh": False, "message": "No valid latest exchange-session date."}
    today = today or datetime.now(IST).date()
    age = (today - session).days
    return {
        "asOf": raw,
        "ageDays": age,
        "fresh": 0 <= age <= max_age_days,
        "maxAgeDays": max_age_days,
        "checkedOn": today.isoformat(),
        "message": f"Latest verified session {raw} is {age} calendar days old." if age >= 0 else f"Snapshot is future-dated ({raw}).",
    }


def finite(value):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def percent(value):
    number = finite(value)
    return None if number is None else round(number * 100, 3)


def number(value, digits=2):
    number = finite(value)
    return None if number is None else round(number, digits)


def binary(value):
    if value is True:
        return 1.0
    if value is False:
        return 0.0
    token = str(value).strip().lower()
    if token in {"1", "true", "yes", "y"}:
        return 1.0
    if token in {"0", "false", "no", "n"}:
        return 0.0
    return float("nan")


def build_v2_suggestions(payload: dict):
    """Run the production six-agent V2 ensemble on the dashboard's gated cross-section."""
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    import pandas as pd
    from discovery_ensemble import build_discovery_ensemble

    frame = pd.DataFrame(payload.get("radar") or [])
    required = {
        "symbol", "series", "isin", "assetClass", "marketCapClass", "ret1", "ret5",
        "ret20", "relVol", "relTurn", "breakout", "open", "high", "low", "close",
    }
    missing = required - set(frame.columns)
    if missing:
        raise RuntimeError("Radar snapshot missing V2 fields: " + ", ".join(sorted(missing)))

    frame["SYMBOL"] = frame["symbol"].astype("string").str.strip().str.upper()
    frame["SERIES"] = frame["series"].astype("string").str.strip().str.upper()
    frame["ISIN"] = frame["isin"].astype("string").str.strip().str.upper()
    frame["ASSET_CLASS"] = frame["assetClass"].astype("string").str.strip()
    frame["MARKET_CAP_CLASS"] = frame["marketCapClass"].astype("string").str.strip()
    frame["SERIES_GROUP"] = frame.get("group", frame["series"]).astype("string")
    for src, dst in (("ret1", "RET1"), ("ret5", "RET5"), ("ret20", "RET20")):
        frame[dst] = pd.to_numeric(frame[src], errors="coerce") / 100.0
    frame["REL_VOL20"] = pd.to_numeric(frame["relVol"], errors="coerce")
    frame["REL_TURN20"] = pd.to_numeric(frame["relTurn"], errors="coerce")
    frame["BREAK20"] = frame["breakout"].map(binary)

    for src, dst in (
        ("open", "OPEN_PRICE"), ("high", "HIGH_PRICE"), ("low", "LOW_PRICE"),
        ("close", "CLOSE_PRICE"), ("volatility20", "VOLATILITY20"),
        ("volume", "TTL_TRD_QNTY"), ("turnover", "TURNOVER_CR"),
        ("delivery", "DELIV_PER"), ("deliveryPremium", "DELIV_PREMIUM"),
        ("medianTurnover", "LIQUIDITY_MED20_CR"), ("score", "RADAR_SCORE"),
        ("evidenceComponents", "EVIDENCE_COMPONENTS"),
    ):
        frame[dst] = pd.to_numeric(frame[src], errors="coerce") if src in frame else float("nan")

    for src, dst in (("liquidity", "LIQUIDITY_BAND"), ("evidence", "EVIDENCE_LABEL"), ("discovery", "DISCOVERY_CLASS")):
        frame[dst] = frame.get(src, pd.Series("", index=frame.index)).astype("string")

    eligible = frame.loc[
        frame["ASSET_CLASS"].eq("Equity")
        & frame["SERIES"].isin(["EQ", "BZ"])
        & frame["MARKET_CAP_CLASS"].isin(["Small Cap", "Mid Cap"])
        & frame["ISIN"].str.fullmatch(r"INE[A-Z0-9]{9}", na=False)
        & frame["SYMBOL"].notna()
        & frame["SYMBOL"].str.len().gt(0)
    ].copy()
    if len(eligible) < 25:
        raise RuntimeError(f"Only {len(eligible)} fully identified Small/Mid-cap EQ/BZ rows passed the V2 input gate.")

    def record(row):
        return {
            "symbol": str(row.SYMBOL), "series": str(row.SERIES), "isin": str(row.ISIN),
            "group": str(row.SERIES_GROUP), "assetClass": str(row.ASSET_CLASS),
            "marketCapClass": str(row.MARKET_CAP_CLASS),
            "open": number(row.OPEN_PRICE), "high": number(row.HIGH_PRICE),
            "low": number(row.LOW_PRICE), "close": number(row.CLOSE_PRICE),
            "volatility20": number(row.VOLATILITY20, 6),
            "ret1": percent(row.RET1), "ret5": percent(row.RET5), "ret20": percent(row.RET20),
            "ret60": number(getattr(row, "ret60", None)), "ret120": number(getattr(row, "ret120", None)),
            "volume": number(row.TTL_TRD_QNTY, 0), "turnover": number(row.TURNOVER_CR),
            "relVol": number(row.REL_VOL20), "relTurn": number(row.REL_TURN20),
            "delivery": number(row.DELIV_PER), "deliveryPremium": number(row.DELIV_PREMIUM),
            "breakout": bool(row.BREAK20) if finite(row.BREAK20) is not None else None,
            "liquidity": str(row.LIQUIDITY_BAND), "medianTurnover": number(row.LIQUIDITY_MED20_CR),
            "score": number(row.RADAR_SCORE, 1), "evidence": str(row.EVIDENCE_LABEL),
            "evidenceComponents": int(number(row.EVIDENCE_COMPONENTS, 0) or 0),
            "discovery": str(row.DISCOVERY_CLASS),
            "fwd1": None, "fwd5": None, "fwd10": None,
        }

    return build_discovery_ensemble(eligible, record, limit=50)


def run_existing_rankers(payload: dict, allow_stale_for_qa: bool = False):
    """Call the original V2, V3, Precision-first, RRF and mean-rank implementations."""
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    suggestions = build_v2_suggestions(payload)
    run_payload = dict(payload)
    run_payload["suggestions"] = suggestions

    cache_dir = ROOT / ".tablet_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    temp_dashboard = cache_dir / "dashboard_data_run.json"
    write_json(temp_dashboard, run_payload)

    import run_parallel_shadow
    original = run_parallel_shadow.DASHBOARD_DATA
    original_qa_override = getattr(run_parallel_shadow, "ALLOW_STALE_FOR_QA", False)
    run_parallel_shadow.DASHBOARD_DATA = temp_dashboard
    run_parallel_shadow.ALLOW_STALE_FOR_QA = bool(allow_stale_for_qa)
    try:
        rc = run_parallel_shadow.main()
    finally:
        run_parallel_shadow.DASHBOARD_DATA = original
        run_parallel_shadow.ALLOW_STALE_FOR_QA = original_qa_override
    if rc != 0:
        raise RuntimeError(f"Athena V3/Precision-first runner exited with {rc}.")

    import build_daily_focus_list
    import build_consensus_rankings
    original_argv = sys.argv[:]
    try:
        sys.argv = ["build_daily_focus_list.py"]
        if build_daily_focus_list.main() != 0:
            raise RuntimeError("Athena RRF focus-list build failed.")
        sys.argv = ["build_consensus_rankings.py"]
        if build_consensus_rankings.main() != 0:
            raise RuntimeError("Athena mean-rank consensus build failed.")
    finally:
        sys.argv = original_argv

    shadow = read_json(ROOT / "data/shadow/current.json")
    focus = read_json(ROOT / "data/focus/current.json")
    consensus = read_json(DASHBOARD / "consensus_rankings.json")
    if not all(isinstance(x, dict) for x in (shadow, focus, consensus)):
        raise RuntimeError("One or more Athena prediction outputs are missing or invalid.")
    return shadow, focus, consensus


def rank_rows(shadow: dict):
    output = {}
    specs = (
        ("V2 Discovery Ensemble", "v2Top50", "rank", "symbol", "series", "marketCapClass", "v2DiscoveryScore", "evidenceFamilies"),
        ("V3 Prediction Engine", "v3Top50", "V3_RANK", "SYMBOL", "SERIES", "MARKET_CAP_CLASS", "V3_SCORE", "V3_FEATURE_COVERAGE"),
        ("Precision-first", "precisionFirstTop50", "PRECISION_RANK", "SYMBOL", "SERIES", "MARKET_CAP_CLASS", "PRECISION_SCORE", "PRECISION_EVIDENCE_FAMILIES"),
    )
    for label, key, rank_key, symbol_key, series_key, cap_key, score_key, support_key in specs:
        rows = []
        for row in (shadow.get(key) or [])[:10]:
            if not isinstance(row, dict):
                continue
            rows.append({
                "rank": row.get(rank_key), "symbol": row.get(symbol_key),
                "series": row.get(series_key), "marketCapClass": row.get(cap_key),
                "score": row.get(score_key), "support": row.get(support_key),
            })
        output[label] = rows
    return output


def price_map(payload: dict):
    return {
        f"{str(row.get('symbol') or '').upper()}|{str(row.get('series') or '').upper()}": {
            "close": row.get("close"), "ret1": row.get("ret1"),
            "ret5": row.get("ret5"), "ret20": row.get("ret20"),
            "relVol": row.get("relVol"), "relTurn": row.get("relTurn"),
            "liquidity": row.get("liquidity"),
        }
        for row in payload.get("radar", []) if isinstance(row, dict) and row.get("symbol")
    }


def attach_prices(rows, prices, as_of):
    result = []
    for item in rows or []:
        if not isinstance(item, dict):
            continue
        row = dict(item)
        key = f"{str(row.get('symbol') or '').upper()}|{str(row.get('series') or 'EQ').upper()}"
        row["marketSnapshot"] = prices.get(key)
        row["marketSnapshotAsOf"] = as_of
        result.append(row)
    return result


def ml_summary(model_payload: dict, upstox_payload: dict):
    report = model_payload.get("report") or {}
    walk = report.get("walk_forward") or {}
    methods = walk.get("methods") or {}
    labels = (
        ("Ridge", "ridge"), ("Extra Trees", "extra_trees"),
        ("Random Forest", "random_forest"),
        ("Histogram Gradient Boosting", "hist_gradient_boosting"),
        ("ML Ensemble", "ensemble"),
    )
    rows = []
    for label, key in labels:
        metrics = methods.get(key) or {}
        rows.append({
            "name": label, "testSessions": metrics.get("test_sessions"),
            "top5PctPrecisionAtK": metrics.get("top_5pct_precision_at_k"),
            "top1PctPrecisionAtK": metrics.get("top_1pct_precision_at_k"),
            "meanForwardReturnPctGross": metrics.get("mean_forward_return_pct_gross"),
            "rankIcSpearman": metrics.get("rank_ic_spearman"),
            "ndcgAtK": metrics.get("ndcg_at_k"),
        })
    fit = report.get("latest_fit") or {}
    gate = report.get("release_gate") or {}
    return {
        "reportAsOf": model_payload.get("asOf"),
        "reportStatus": report.get("status", "not_available"),
        "trainingStarted": bool(report.get("training_started")),
        "trainingReadyNow": bool(upstox_payload.get("training_ready")),
        "trainingStatus": upstox_payload.get("status"),
        "trainingBlockers": upstox_payload.get("training_blockers") or [],
        "forecastDate": fit.get("forecast_date"),
        "latestFitStatus": fit.get("status"),
        "latestFitCandidates": [
            row for row in fit.get("candidates", [])
            if isinstance(row, dict) and str(row.get("SYMBOL") or "").strip()
        ][:5],
        "releaseReady": bool(gate.get("ready")),
        "releaseReasons": gate.get("reasons") or [],
        "probabilitiesAllowed": bool(report.get("probabilities_allowed")),
        "predictedReturnsAllowed": bool(report.get("predicted_returns_allowed")),
        "methods": rows,
    }


def validate_outputs(as_of: str, shadow: dict, focus: dict, consensus: dict):
    """Fail closed on stale, malformed, duplicate, ineligible or non-research outputs."""
    blockers = []
    try:
        date.fromisoformat(as_of)
    except (TypeError, ValueError):
        blockers.append("Market snapshot date is not a valid ISO exchange-session date.")

    for name, payload in (("shadow", shadow), ("focus", focus), ("mean-rank consensus", consensus)):
        if not isinstance(payload, dict):
            blockers.append(f"{name} output is missing or is not an object.")
        elif payload.get("asOf") != as_of:
            blockers.append(f"{name} output date does not match market snapshot {as_of}.")

    if not isinstance(shadow, dict):
        shadow = {}
    if shadow.get("status") != "shadow_rankings_only":
        blockers.append("Shadow output is not a valid research-only ranking snapshot.")
    if shadow.get("predictedReturns") is not False or shadow.get("probabilities") is not False:
        blockers.append("Shadow output violates the rank-only contract.")

    rank_specs = (
        ("v2Top50", "rank", "symbol", "series", "isin", "marketCapClass"),
        ("v3Top50", "V3_RANK", "SYMBOL", "SERIES", "ISIN", "MARKET_CAP_CLASS"),
        ("precisionFirstTop50", "PRECISION_RANK", "SYMBOL", "SERIES", "ISIN", "MARKET_CAP_CLASS"),
    )
    for array_key, rank_key, symbol_key, series_key, isin_key, cap_key in rank_specs:
        rows = shadow.get(array_key)
        if not isinstance(rows, list) or not rows:
            blockers.append(f"Active ranker output missing or empty: {array_key}.")
            continue
        seen_symbols, seen_ranks = set(), set()
        for row in rows:
            if not isinstance(row, dict):
                blockers.append(f"{array_key} contains a non-object row.")
                break
            symbol = str(row.get(symbol_key) or "").strip().upper()
            series = str(row.get(series_key) or "").strip().upper()
            isin = str(row.get(isin_key) or "").strip().upper()
            cap_class = str(row.get(cap_key) or "").strip()
            if (
                not re.fullmatch(r"[A-Z0-9&._-]{1,32}", symbol)
                or series not in {"EQ", "BZ"}
                or not re.fullmatch(r"INE[A-Z0-9]{9}", isin)
                or cap_class not in {"Small Cap", "Mid Cap"}
            ):
                blockers.append(f"{array_key} contains an invalid or ineligible security identity.")
                break
            try:
                rank = int(row.get(rank_key))
                if float(row.get(rank_key)) != rank or rank < 1:
                    raise ValueError
            except (TypeError, ValueError, OverflowError):
                blockers.append(f"{array_key} contains an invalid rank value.")
                break
            identity = (symbol, series)
            if identity in seen_symbols or rank in seen_ranks:
                blockers.append(f"{array_key} contains duplicate security or rank entries.")
                break
            seen_symbols.add(identity)
            seen_ranks.add(rank)

    if not isinstance(focus, dict):
        focus = {}
    if focus.get("status") not in {"shortlist_ready", "no_qualifying_candidates"}:
        blockers.append("RRF focus list did not produce a valid completed status.")
    candidates = focus.get("candidates")
    if not isinstance(candidates, list):
        blockers.append("RRF focus candidates are not a valid list.")
        candidates = []
    if len(candidates) > 5:
        blockers.append("RRF focus list exceeds the five-candidate limit.")
    focus_ids = set()
    for row in candidates:
        if not isinstance(row, dict):
            blockers.append("RRF focus list contains a non-object candidate.")
            continue
        symbol = str(row.get("symbol") or "").strip().upper()
        series = str(row.get("series") or "").strip().upper()
        isin = str(row.get("isin") or "").strip().upper()
        cap_class = str(row.get("marketCapClass") or "").strip()
        identity = (symbol, series)
        if (
            not re.fullmatch(r"[A-Z0-9&._-]{1,32}", symbol)
            or series != "EQ"
            or not re.fullmatch(r"INE[A-Z0-9]{9}", isin)
            or cap_class not in {"Small Cap", "Mid Cap"}
        ):
            blockers.append("RRF output contains an invalid or ineligible security identity.")
        if identity in focus_ids:
            blockers.append("RRF output contains duplicate candidates.")
        focus_ids.add(identity)
        try:
            support = int(row.get("rankerSupport"))
        except (TypeError, ValueError, OverflowError):
            support = 0
        if support < 2 or support > 3:
            blockers.append("RRF candidate lacks valid multi-ranker corroboration.")
        if row.get("paperTradeEligible") is not False:
            blockers.append("RRF candidate is not explicitly marked research-only.")
        if str(row.get("entryStatus") or "").startswith("blocked_"):
            blockers.append("RRF focus list contains a candidate that failed its entry-quality gate.")

    if not isinstance(consensus, dict):
        consensus = {}
    consensus_status = consensus.get("status")
    if consensus_status not in {"available", "no_qualifying_consensus_candidates"}:
        blockers.append("Mean-rank consensus did not produce a valid result.")
    consensus_rows = consensus.get("candidates")
    if not isinstance(consensus_rows, list):
        blockers.append("Mean-rank consensus candidates are not a valid list.")
        consensus_rows = []
    if consensus_status == "available" and not consensus_rows:
        blockers.append("Mean-rank consensus claims availability but contains no candidates.")
    consensus_ids, consensus_ranks = set(), set()
    for row in consensus_rows:
        if not isinstance(row, dict):
            blockers.append("Mean-rank consensus contains a non-object candidate.")
            continue
        symbol = str(row.get("symbol") or "").strip().upper()
        series = str(row.get("series") or "").strip().upper()
        isin = str(row.get("isin") or "").strip().upper()
        cap_class = str(row.get("marketCapClass") or "").strip()
        identity = (symbol, series)
        if (
            not re.fullmatch(r"[A-Z0-9&._-]{1,32}", symbol)
            or series != "EQ"
            or not re.fullmatch(r"INE[A-Z0-9]{9}", isin)
            or cap_class not in {"Small Cap", "Mid Cap"}
        ):
            blockers.append("Mean-rank consensus contains an invalid or ineligible security identity.")
        if identity in consensus_ids:
            blockers.append("Mean-rank consensus contains duplicate candidates.")
        consensus_ids.add(identity)
        try:
            rank = int(row.get("cumulativeRank"))
            mean_rank = float(row.get("meanRank"))
            support = int(row.get("modelSupport"))
            if rank < 1 or support < 2 or support > 3 or not math.isfinite(mean_rank) or mean_rank <= 0:
                raise ValueError
        except (TypeError, ValueError, OverflowError):
            blockers.append("Mean-rank consensus contains invalid rank or support values.")
            continue
        if rank in consensus_ranks:
            blockers.append("Mean-rank consensus contains duplicate cumulative ranks.")
        consensus_ranks.add(rank)
    return list(dict.fromkeys(blockers))


def assemble_results(payload, shadow, focus, consensus, model_payload, upstox_payload,
                     source, freshness, warnings, historical_override):
    as_of = str((payload.get("summary") or {}).get("latest") or "")
    blockers = []
    if not freshness.get("fresh") and not historical_override:
        blockers.append("Market snapshot is stale or invalid; no live ranking is allowed.")
    if shadow and focus and consensus:
        blockers.extend(validate_outputs(as_of, shadow, focus, consensus))
    else:
        blockers.append("One or more ranking layers did not produce a result.")
    status = "BLOCKED" if blockers else (
        "HISTORICAL_TEST" if historical_override else "READY_RESEARCH_ONLY"
    )
    prices = price_map(payload)
    return {
        "schemaVersion": 1,
        "project": "Athena Tablet Prediction Console",
        "generatedAt": datetime.now(IST).isoformat(),
        "status": status,
        "source": source,
        "freshness": freshness,
        "dataQuality": {
            "latestSession": as_of,
            "eligibleRadarRows": len(payload.get("radar") or []),
            "verifiedHistoricalSessions": (payload.get("summary") or {}).get("sessions"),
            "marketCapMapStatus": (payload.get("marketCap") or {}).get("status"),
            "marketCapMapAsOf": (payload.get("marketCap") or {}).get("asOf"),
        },
        "rankings": rank_rows(shadow or {}),
        "rrfFocus": {
            "status": (focus or {}).get("status"),
            "asOf": (focus or {}).get("asOf"),
            "availableRankers": (focus or {}).get("availableRankers", []),
            "candidates": attach_prices((focus or {}).get("candidates", []), prices, as_of),
            "riskReview": attach_prices((focus or {}).get("riskBlockedCandidates", []), prices, as_of),
            "entryQualifiedCandidateCount": (focus or {}).get("entryQualifiedCandidateCount"),
            "riskBlockedCandidateCount": (focus or {}).get("riskBlockedCandidateCount"),
        },
        "meanRankConsensus": {
            "status": (consensus or {}).get("status"),
            "asOf": (consensus or {}).get("asOf"),
            "availableRankers": (consensus or {}).get("availableRankers", []),
            "candidates": attach_prices(((consensus or {}).get("candidates") or [])[:10], prices, as_of),
        },
        "mlChallengers": ml_summary(model_payload, upstox_payload),
        "blockers": blockers,
        "warnings": warnings,
        "safety": {
            "researchOnly": True, "probabilitiesAllowed": False,
            "predictedReturnsAllowed": False, "paperTradeEligible": False,
            "executionApproved": False,
            "message": (
                "Research rankings only. Scores are not probabilities or expected returns. "
                "No entry price, stop-loss, target, paper-trade approval or order placement is generated. "
                "The separate live Trade Filter remains mandatory."
            ),
        },
    }


def render_html(data: dict):
    template = (ROOT / "tablet/console.html").read_text(encoding="utf-8")
    encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    encoded = encoded.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return template.replace("__ATHENA_DATA__", encoded)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-age-days", type=int, default=3)
    parser.add_argument("--allow-stale", action="store_true",
                        help="Run a historical snapshot for QA only; results are labelled HISTORICAL QA.")
    parser.add_argument("--no-refresh", action="store_true",
                        help="Skip private GitHub refresh and use the bundled compact snapshot.")
    parser.add_argument("--output-dir", type=Path, default=None)
    args = parser.parse_args()
    if args.max_age_days < 0:
        parser.error("--max-age-days must be non-negative")

    try:
        payload, model_payload, upstox_payload, source, warnings = load_inputs(args.no_refresh)
        freshness = snapshot_freshness(payload, args.max_age_days)
        historical = bool(args.allow_stale)
        shadow = focus = consensus = None
        if freshness["fresh"] or args.allow_stale:
            shadow, focus, consensus = run_existing_rankers(payload, allow_stale_for_qa=args.allow_stale)
        else:
            warnings.append(
                "Prediction run blocked because the latest market snapshot is stale. "
                "Refresh private main and run again; old ranks are not presented as current."
            )
        result = assemble_results(
            payload, shadow, focus, consensus, model_payload, upstox_payload,
            source, freshness, warnings, historical,
        )
    except Exception as exc:
        result = {
            "schemaVersion": 1, "project": "Athena Tablet Prediction Console",
            "generatedAt": datetime.now(IST).isoformat(), "status": "BLOCKED",
            "source": "local tablet runner",
            "freshness": {"fresh": False, "asOf": None, "message": "Prediction run failed before results could be validated."},
            "dataQuality": {}, "rankings": {},
            "rrfFocus": {"candidates": [], "riskReview": []},
            "meanRankConsensus": {"candidates": []},
            "mlChallengers": {}, "blockers": [f"{type(exc).__name__}: {exc}"],
            "warnings": [], "safety": {
                "researchOnly": True, "probabilitiesAllowed": False,
                "predictedReturnsAllowed": False, "paperTradeEligible": False,
                "executionApproved": False, "message": "No candidate output is approved for execution.",
            },
        }

    output_dir = args.output_dir or (ROOT / "tablet_output")
    output_dir = output_dir.expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    html_path = output_dir / "athena_predictions.html"
    json_path = output_dir / "athena_predictions.json"
    html_path.write_text(render_html(result), encoding="utf-8")
    write_json(json_path, result)
    print(json.dumps({
        "status": result.get("status"),
        "asOf": (result.get("freshness") or {}).get("asOf"),
        "focusCandidates": len((result.get("rrfFocus") or {}).get("candidates", [])),
        "html": str(html_path), "json": str(json_path),
        "blockers": result.get("blockers", []),
        "warnings": result.get("warnings", []),
    }, ensure_ascii=False, indent=2))
    return 0 if result.get("status") in {"READY_RESEARCH_ONLY", "HISTORICAL_TEST"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
