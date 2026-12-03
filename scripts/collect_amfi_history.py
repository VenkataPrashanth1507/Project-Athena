#!/usr/bin/env python3
"""Archive official AMFI half-year market-cap classifications for point-in-time research."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw" / "amfi_market_cap"
OUT_DIR = ROOT / "data" / "amfi_history"
MANIFEST_PATH = OUT_DIR / "manifest.json"

# Official Excel links exposed by AMFI's Categorisation of Stocks page.
# data_as_of is the six-month measurement-window end, not the publication date.
SNAPSHOTS = [
    {"id":"2017H2","data_as_of":"2017-12-31","data_window":"Jul-Dec 2017","url":"https://www.amfiindia.com/Themes/Theme1/downloads/Avg.%20Market%20Capitalization%20of%20listed%20companies%20during%20-Jul-Dec%202017.xlsx","filename":"AMFI_Market_Capitalization_2017H2.xlsx"},
    {"id":"2018H1","data_as_of":"2018-06-30","data_window":"Jan-Jun 2018","url":"https://www.amfiindia.com/Themes/Theme1/downloads/Avg.%20Market%20Capitalization%20of%20listed%20companies%20during%20-Jan-June%202018.xlsx","filename":"AMFI_Market_Capitalization_2018H1.xlsx"},
    {"id":"2018H2","data_as_of":"2018-12-31","data_window":"Jul-Dec 2018","url":"https://www.amfiindia.com/Themes/Theme1/downloads/Avg.%20Market%20Capitalization%20of%20listed%20companies%20during%20Jul-Dec%202018.xlsx","filename":"AMFI_Market_Capitalization_2018H2.xlsx"},
    {"id":"2019H1","data_as_of":"2019-06-30","data_window":"Jan-Jun 2019","url":"https://www.amfiindia.com/Themes/Theme1/downloads/Avg.%20Market%20Capitalization%20of%20listed%20companies%20during%20-Jan-June%202019.xlsx","filename":"AMFI_Market_Capitalization_2019H1.xlsx"},
    {"id":"2019H2","data_as_of":"2019-12-31","data_window":"Jul-Dec 2019","url":"https://www.amfiindia.com/Themes/Theme1/downloads/Avg.%20Market%20Capitalization%20of%20listed%20companies%20during%20Jul-Dec%202019.xlsx","filename":"AMFI_Market_Capitalization_2019H2.xlsx"},
    {"id":"2020H1","data_as_of":"2020-06-30","data_window":"Jan-Jun 2020","url":"https://www.amfiindia.com/Themes/Theme1/downloads/Average%20Market%20Capitalization%20of%20Listed%20Companies%20during%20Jan%20-%20Jun%202020_Final.xlsx","filename":"AMFI_Market_Capitalization_2020H1.xlsx"},
    {"id":"2020H2","data_as_of":"2020-12-31","data_window":"Jul-Dec 2020","url":"https://www.amfiindia.com/Themes/Theme1/downloads/Average%20Market%20Capitalization%20of%20Listed%20Companies%20during%20Jul%20-%20Dec%202020_Final.xlsx","filename":"AMFI_Market_Capitalization_2020H2.xlsx"},
    {"id":"2021H1","data_as_of":"2021-06-30","data_window":"Jan-Jun 2021","url":"https://www.amfiindia.com/Themes/Theme1/downloads/Average%20Market%20Capitalization%20of%20List%20Companies%20during%20Jan-June%202021.xlsx","filename":"AMFI_Market_Capitalization_2021H1.xlsx"},
    {"id":"2021H2","data_as_of":"2021-12-31","data_window":"Jul-Dec 2021","url":"https://www.amfiindia.com/Themes/Theme1/downloads/Average%20Market%20Capitalisation%20of%20Listed%20Companies%20during%20Jul%20-%20Dec%202021.xlsx","filename":"AMFI_Market_Capitalization_2021H2.xlsx"},
    {"id":"2022H1","data_as_of":"2022-06-30","data_window":"Jan-Jun 2022","url":"https://www.amfiindia.com/Themes/Theme1/downloads/AverageMarketCapitalizationoflistedcompaniesduringthesixmonthsended30June2022.xlsx","filename":"AMFI_Market_Capitalization_2022H1.xlsx"},
    {"id":"2022H2","data_as_of":"2022-12-31","data_window":"Jul-Dec 2022","url":"https://www.amfiindia.com/Themes/Theme1/downloads/AverageMarketCapitalizationoflistedcompaniesduringthesixmonthsended31Dec2022.xlsx","filename":"AMFI_Market_Capitalization_2022H2.xlsx"},
    {"id":"2023H1","data_as_of":"2023-06-30","data_window":"Jan-Jun 2023","url":"https://www.amfiindia.com/Themes/Theme1/downloads/AverageMarketCapitalizationoflistedcompaniesduringthesixmonthsended30Jun2023.xlsx","filename":"AMFI_Market_Capitalization_2023H1.xlsx"},
    {"id":"2023H2","data_as_of":"2023-12-31","data_window":"Jul-Dec 2023","url":"https://www.amfiindia.com/Themes/Theme1/downloads/AverageMarketCapitalizationoflistedcompaniesduringthesixmonthsended31Dec2023.xlsx","filename":"AMFI_Market_Capitalization_2023H2.xlsx"},
    {"id":"2024H1","data_as_of":"2024-06-30","data_window":"Jan-Jun 2024","url":"https://www.amfiindia.com/uploads/Average_Market_Capitalization_30_Jun2024_2a1ab4c1d8.xlsx","filename":"Average_Market_Capitalization_30_Jun_2024.xlsx"},
    {"id":"2024H2","data_as_of":"2024-12-31","data_window":"Jul-Dec 2024","url":"https://www.amfiindia.com/Themes/Theme1/downloads/AverageMarketCapitalizationoflistedcompaniesduringthesixmonthsended31Dec2024.xlsx","filename":"AverageMarketCapitalization31Dec2024.xlsx"},
    {"id":"2025H1","data_as_of":"2025-06-30","data_window":"Jan-Jun 2025","url":"https://www.amfiindia.com/Themes/Theme1/downloads/AverageMarketCapitalization30Jun2025.xlsx","filename":"AverageMarketCapitalization30Jun2025.xlsx"},
    {"id":"2025H2","data_as_of":"2025-12-31","data_window":"Jul-Dec 2025","url":"https://www.amfiindia.com/Themes/Theme1/downloads/AverageMarketCapitalization31Dec2025.xlsx","filename":"AverageMarketCapitalization31Dec2025.xlsx"},
    {"id":"2026H1","data_as_of":"2026-06-30","data_window":"Jan-Jun 2026","url":"https://portal.amfiindia.com/spages/AverageMarketCapitalization30Jun2026.xlsx","filename":"AverageMarketCapitalization30Jun2026.xlsx"},
]

def _norm(value: object) -> str:
    if value is None or pd.isna(value):
        return ""
    return re.sub(r"[^A-Z0-9]+", "", str(value).upper())

def normalize_workbook(raw: pd.DataFrame, snapshot: dict) -> list[dict]:
    """Normalize AMFI classifications by ISIN, deduplicating repeated aliases.

    Repeated source rows are accepted only when the ISIN, market-cap category and
    any non-empty NSE symbol agree. All printed ranks are retained for audit.
    Conflicting security identity/category values remain a hard failure.
    """
    header_idx = next(
        (idx for idx, row in raw.iterrows()
         if any("NSE" in _norm(v) and "SYMBOL" in _norm(v) for v in row.values)
         and any("ISIN" in _norm(v) for v in row.values)
         and any("CATEGOR" in _norm(v) for v in row.values)),
        None,
    )
    if header_idx is None:
        raise ValueError("AMFI header with NSE Symbol, ISIN and category was not found")
    data = raw.iloc[header_idx + 1:].copy()
    data.columns = [str(v).strip() for v in raw.iloc[header_idx].values]
    columns = {_norm(c): c for c in data.columns}
    isin_col = next((c for k,c in columns.items() if k in {"ISIN","ISINNUMBER"}), None)
    symbol_col = next((c for k,c in columns.items() if "NSE" in k and "SYMBOL" in k), None)
    category_col = next((c for k,c in columns.items() if "CATEGOR" in k or "CLASSIFICATION" in k), None)
    rank_col = next((c for k,c in columns.items() if k in {"SRNO","SERIALNO","RANK","AMFIRANK"}), None)
    if not all((isin_col, symbol_col, category_col)):
        raise ValueError("Required AMFI columns are missing")

    seen: dict[str, dict] = {}
    ranks_by_isin: dict[str, set[int]] = {}
    source_count_by_isin: dict[str, int] = {}
    for _, row in data.iterrows():
        isin = str(row.get(isin_col, "")).strip().upper()
        symbol_value = str(row.get(symbol_col, "")).strip().upper()
        symbol = symbol_value if symbol_value not in {"", "-", "NAN", "NONE"} else None
        category = str(row.get(category_col, "")).strip().title()
        if not re.fullmatch(r"INE[A-Z0-9]{9}", isin):
            continue
        if category not in {"Large Cap", "Mid Cap", "Small Cap"}:
            continue
        try:
            rank = int(float(row.get(rank_col))) if rank_col and pd.notna(row.get(rank_col)) else None
        except (TypeError, ValueError):
            rank = None

        previous = seen.get(isin)
        if previous:
            previous_symbol = previous.get("nse_symbol")
            if previous["category"] != category:
                raise ValueError("Conflicting duplicate ISIN category in AMFI workbook: " + isin)
            if previous_symbol and symbol and previous_symbol != symbol:
                raise ValueError("Conflicting duplicate ISIN NSE symbol in AMFI workbook: " + isin)
            if not previous_symbol and symbol:
                previous["nse_symbol"] = symbol
            source_count_by_isin[isin] += 1
            if rank is not None:
                ranks_by_isin[isin].add(rank)
            continue

        seen[isin] = {
            "isin": isin,
            "nse_symbol": symbol,
            "category": category,
            "amfi_printed_rank": rank,
        }
        source_count_by_isin[isin] = 1
        ranks_by_isin[isin] = {rank} if rank is not None else set()

    rows = []
    for isin, entry in seen.items():
        ranks = sorted(ranks_by_isin[isin])
        entry["amfi_printed_ranks"] = ranks
        entry["amfi_printed_rank"] = ranks[0] if ranks else None
        entry["source_row_count"] = source_count_by_isin[isin]
        rows.append(entry)
    if len(rows) < 1000:
        raise ValueError("AMFI workbook has fewer than 1,000 unique valid ISIN/category rows")
    return rows


def _pdf_alternative(snapshot: dict) -> str | None:
    """Return the matching official AMFI PDF link for manual recovery."""
    url = str(snapshot.get("url", ""))
    if url.lower().endswith(".xlsx"):
        return url[:-5] + ".pdf"
    return None


def collect() -> dict:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers.update({
        "User-Agent":"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36",
        "Accept":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,application/octet-stream,*/*",
        "Referer":"https://www.amfiindia.com/otherdata/categorisation-of-stocks",
    })
    records, missing = [], []
    for snapshot in SNAPSHOTS:
        raw_path = RAW_DIR / snapshot["filename"]
        try:
            if raw_path.exists():
                content = raw_path.read_bytes()
                source_method = "existing_archived_workbook"
            else:
                response = session.get(snapshot["url"], timeout=60)
                response.raise_for_status()
                content = response.content
                source_method = "downloaded_from_official_amfi"
            if len(content) < 10000 or content[:2] != b"PK":
                raise ValueError("response is not a valid XLSX workbook")
            # Preserve valid original XLSX bytes before parsing so parser failures remain diagnosable.
            if not raw_path.exists():
                raw_path.write_bytes(content)
            raw = pd.read_excel(BytesIO(content), engine="openpyxl", header=None)
            rows = normalize_workbook(raw, snapshot)
            as_of = date.fromisoformat(snapshot["data_as_of"])
            valid_from = as_of + timedelta(days=6)
            valid_to = date(valid_from.year, 6 if valid_from.month == 1 else 12, 30 if valid_from.month == 1 else 31)
            categories = {name:sum(1 for item in rows if item["category"] == name)
                          for name in ("Large Cap","Mid Cap","Small Cap")}
            digest = hashlib.sha256(content).hexdigest()
            payload = {
                "snapshot_id":snapshot["id"],"data_as_of":snapshot["data_as_of"],
                "data_window":snapshot["data_window"],"valid_from_conservative":valid_from.isoformat(),
                "valid_to":valid_to.isoformat(),"transition_days_excluded":5,
                "source_url":snapshot["url"],"source_method":source_method,
                "sha256":digest,"raw_bytes":len(content),"row_count":len(rows),
                "category_counts":categories,
                "classification_basis":"Official AMFI category column keyed by ISIN; NSE symbol retained for historical matching.",
                "rows":rows,
            }
            out_path = OUT_DIR / (snapshot["id"] + ".json")
            out_path.write_text(json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
            records.append({k:payload[k] for k in (
                "snapshot_id","data_as_of","data_window","valid_from_conservative","valid_to",
                "transition_days_excluded","source_url","source_method","sha256","raw_bytes","row_count","category_counts"
            )})
        except Exception as exc:
            missing.append({
                "snapshot_id": snapshot["id"],
                "data_as_of": snapshot["data_as_of"],
                "data_window": snapshot["data_window"],
                "excel_url": snapshot["url"],
                "pdf_alternative_url": _pdf_alternative(snapshot),
                "error_type": type(exc).__name__,
                "error": str(exc),
                "raw_path": raw_path.relative_to(ROOT).as_posix() if raw_path.exists() else None,
                "raw_sha256": hashlib.sha256(raw_path.read_bytes()).hexdigest() if raw_path.exists() else None,
                "raw_bytes": raw_path.stat().st_size if raw_path.exists() else None,
                "action_required": "Download the official source file and provide it for ingestion; do not substitute current classifications for this historical period.",
            })
            print(json.dumps({"snapshot_failed": snapshot["id"], "error": str(exc), "excel_url": snapshot["url"]}, ensure_ascii=False))

    manifest = {
        "source":"Association of Mutual Funds in India — Categorisation of Stocks",
        "source_page":"https://www.amfiindia.com/otherdata/categorisation-of-stocks",
        "policy":"Conservative point-in-time assignment begins six calendar days after each half-year measurement date; first five transition days are deliberately excluded.",
        "expected_snapshot_count":len(SNAPSHOTS),
        "received_snapshot_count":len(records),
        "complete":len(records) == len(SNAPSHOTS) and not missing,
        "missing_snapshots":missing,
        "snapshots":records,
    }
    MANIFEST_PATH.write_text(json.dumps(manifest,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    acquisition_path = OUT_DIR / "acquisition_report.json"
    acquisition_path.write_text(json.dumps({
        "status":"complete" if manifest["complete"] else "partial",
        "source_page":manifest["source_page"],
        "expected_snapshot_count":len(SNAPSHOTS),
        "received_snapshot_count":len(records),
        "missing_snapshots":missing,
    },ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    return manifest

if __name__ == "__main__":
    result = collect()
    print(json.dumps({
        "status": "complete" if result["complete"] else "partial",
        "snapshots_received": result["received_snapshot_count"],
        "snapshots_expected": result["expected_snapshot_count"],
        "rows": sum(x["row_count"] for x in result["snapshots"]),
        "missing": result["missing_snapshots"],
        "manifest": str(MANIFEST_PATH),
        "acquisition_report": str(OUT_DIR / "acquisition_report.json"),
    }, indent=2))
    # Continue to the artifact-upload step even if a public source has disappeared.
    # The independent TDG audit will still REJECT incomplete historical coverage.
