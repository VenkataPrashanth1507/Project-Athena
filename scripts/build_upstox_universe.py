#!/usr/bin/env python3
"""Build the union of point-in-time AMFI Small/Mid ISINs for Upstox ingestion."""
from __future__ import annotations
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ELIGIBLE = {"Small Cap", "Mid Cap"}

def build(root: Path, output: Path) -> dict:
    manifest_path = root / "data/amfi_history/manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    by_isin = defaultdict(lambda: {"symbols": set(), "classes": set(), "snapshots": set()})
    snapshot_count = 0
    for record in manifest.get("snapshots", []):
        sid = str(record.get("snapshot_id") or "")
        path = root / "data/amfi_history" / f"{sid}.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("snapshot_id") != sid or payload.get("sha256") != record.get("sha256"):
            raise ValueError(f"AMFI snapshot provenance mismatch: {sid}")
        if len(payload.get("rows", [])) != int(record.get("row_count", -1)):
            raise ValueError(f"AMFI snapshot row count mismatch: {sid}")
        snapshot_count += 1
        for row in payload["rows"]:
            isin = str(row.get("isin") or "").strip().upper()
            category = str(row.get("category") or "").strip()
            symbol = str(row.get("nse_symbol") or "").strip().upper()
            if len(isin) != 12 or not isin.startswith("INE") or category not in ELIGIBLE:
                continue
            item = by_isin[isin]
            item["classes"].add(category)
            item["snapshots"].add(sid)
            if symbol:
                item["symbols"].add(symbol)
    if not by_isin:
        raise ValueError("No eligible point-in-time Small/Mid ISINs found")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["isin", "symbol", "historical_classes", "amfi_snapshots"])
        writer.writeheader()
        for isin, item in sorted(by_isin.items()):
            writer.writerow({
                "isin": isin,
                "symbol": "|".join(sorted(item["symbols"])),
                "historical_classes": "|".join(sorted(item["classes"])),
                "amfi_snapshots": "|".join(sorted(item["snapshots"])),
            })
    return {
        "snapshot_count": snapshot_count,
        "unique_small_mid_isins": len(by_isin),
        "output": str(output.relative_to(root)),
        "classification_basis": "union of historical AMFI Small Cap and Mid Cap ISINs; not a current-only universe",
    }

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, default=ROOT / "data/upstox/point_in_time_small_mid_universe.csv")
    args = parser.parse_args()
    result = build(args.root.resolve(), args.output if args.output.is_absolute() else args.root / args.output)
    print(json.dumps(result, indent=2))

if __name__ == "__main__":
    main()
