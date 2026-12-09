#!/usr/bin/env python3
"""Collect official NSE corporate-announcement RSS metadata into an auditable event ledger.

This is a source-ingestion and evidence-indexing layer, not an automated buy/sell
classifier. Unresolved issuer matches and unreviewed event impact remain explicit.
"""
from __future__ import annotations

import argparse
import email.utils
import hashlib
import html
import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "catalysts"
NSE_MASTER_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
FEEDS = {
    "announcements": "https://archives.nseindia.com/content/RSS/Online_announcements.xml",
    "financial_results": "https://nsearchives.nseindia.com/content/RSS/Financial_Results.xml",
    "board_meetings": "https://nsearchives.nseindia.com/content/RSS/Board_Meetings.xml",
    "corporate_actions": "https://nsearchives.nseindia.com/content/RSS/Corporate_action.xml",
    "integrated_financials": "https://nsearchives.nseindia.com/content/RSS/Integrated_Filing_Financials.xml",
    "shareholding": "https://nsearchives.nseindia.com/content/RSS/Shareholding_Pattern.xml",
    "insider_trading": "https://nsearchives.nseindia.com/content/RSS/Insider_Trading.xml",
    "circulars": "https://nsearchives.nseindia.com/content/RSS/Circulars.xml",
}
HEADERS = {
    "User-Agent": "AthenaResearch/3.1 (public NSE RSS reader; contact: repository maintainer)",
    "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
}
EVENT_RULES = [
    ("earnings", ("financial results", "quarterly results", "annual results", "integrated filing")),
    ("order_or_contract", ("order", "contract", "letter of award", "loa", "work order")),
    ("board_or_management", ("board meeting", "appointment", "resignation", "change in director", "auditor")),
    ("fundraising_or_capital", ("qip", "preferential", "rights issue", "fund raising", "fundraising", "allotment")),
    ("debt_or_credit", ("default", "credit rating", "downgrade", "loan", "debt", "interest payment")),
    ("promoter_or_insider", ("insider trading", "promoter", "encumbrance", "pledge", "shareholding pattern")),
    ("corporate_action", ("dividend", "buyback", "split", "bonus", "demerger", "merger", "acquisition")),
    ("litigation_or_regulatory", ("sebi", "regulatory", "litigation", "court", "tribunal", "penalty", "fine")),
]
MONEY_RE = re.compile(r"(?:₹|INR|Rs\.?\s*)\s?[\d,]+(?:\.\d+)?\s?(?:crore|cr|lakh|lakhs|million|billion)?", re.I)
PERCENT_RE = re.compile(r"\b\d+(?:\.\d+)?\s?%")
TAG_RE = re.compile(r"<[^>]+>")
SYMBOL_RE = re.compile(r"(?<![A-Z0-9])[A-Z][A-Z0-9&.-]{1,19}(?![A-Z0-9])")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def clean_text(value: str | None) -> str:
    return re.sub(r"\s+", " ", html.unescape(TAG_RE.sub(" ", value or ""))).strip()


def parse_datetime(value: str | None) -> str | None:
    if not value:
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError):
        try:
            parsed = pd.Timestamp(value)
            if parsed.tzinfo is None:
                parsed = parsed.tz_localize("Asia/Kolkata")
            return parsed.tz_convert("UTC").isoformat()
        except Exception:
            return None


def classify_event(title: str, description: str, feed_name: str) -> str:
    text = f"{title} {description}".lower()
    for category, terms in EVENT_RULES:
        if any(term in text for term in terms):
            return category
    if feed_name == "financial_results":
        return "earnings"
    if feed_name == "board_meetings":
        return "board_or_management"
    if feed_name == "corporate_actions":
        return "corporate_action"
    if feed_name == "insider_trading":
        return "promoter_or_insider"
    return "other_disclosure"


def load_security_master(session: requests.Session) -> tuple[dict[str, dict], set[str]]:
    response = session.get(NSE_MASTER_URL, headers=HEADERS, timeout=(10, 30))
    response.raise_for_status()
    frame = pd.read_csv(pd.io.common.BytesIO(response.content), dtype=str)
    columns = {re.sub(r"[^A-Z0-9]", "", str(c).upper()): c for c in frame.columns}
    symbol_col = columns.get("SYMBOL")
    series_col = columns.get("SERIES")
    isin_col = columns.get("ISINNUMBER") or columns.get("ISIN")
    name_col = columns.get("NAMEOFCOMPANY") or columns.get("COMPANYNAME")
    if not all((symbol_col, series_col, isin_col)):
        raise ValueError("NSE security master missing SYMBOL/SERIES/ISIN fields")
    by_name: dict[str, dict] = {}
    symbols: set[str] = set()
    for row in frame.to_dict("records"):
        symbol = str(row.get(symbol_col, "")).strip().upper()
        series = str(row.get(series_col, "")).strip().upper()
        isin = str(row.get(isin_col, "")).strip().upper()
        name = str(row.get(name_col, "")).strip() if name_col else ""
        # Athena's sentiment universe is NSE main-board EQ only. Excluding
        # other series here prevents a non-EQ listing from winning a duplicate
        # company-name match in the current security master.
        if not symbol or series != "EQ" or not isin.startswith("INE"):
            continue
        symbols.add(symbol)
        if name:
            key = re.sub(r"[^A-Z0-9]", "", name.upper())
            candidate = {"symbol": symbol, "series": series, "isin": isin, "companyName": name}
            existing = by_name.get(key)
            if existing is None:
                by_name[key] = candidate
            elif existing.get("ambiguousIssuerName"):
                # Once a normalized legal name maps to multiple securities,
                # never let a later row silently restore one arbitrary mapping.
                continue
            elif str(existing.get("isin") or "") != isin:
                by_name[key] = {
                    "symbol": "", "series": "AMBIGUOUS", "isin": "",
                    "companyName": name, "ambiguousIssuerName": True,
                }
    return by_name, symbols


def match_issuer(title: str, description: str, by_name: dict, symbols: set[str]) -> tuple[list[dict], str]:
    title_key = re.sub(r"[^A-Z0-9]", "", title.upper())
    exact = by_name.get(title_key)
    if exact:
        if exact.get("ambiguousIssuerName"):
            return [], "ambiguous_company_name"
        return [exact], "exact_company_name"
    # Some feed items include the issuer name followed by a separator and details.
    # Collect every substring match before deciding; overlapping company names
    # must not be resolved by whichever NSE master row happens to be iterated first.
    name_matches = [
        security for name_key, security in by_name.items()
        if len(name_key) >= 8 and (title_key.startswith(name_key) or name_key in title_key)
    ]
    if name_matches:
        if any(security.get("ambiguousIssuerName") for security in name_matches):
            return [], "ambiguous_company_name"
        unique = {str(security.get("isin") or security.get("symbol") or ""): security
                  for security in name_matches}
        if len(unique) == 1:
            return [next(iter(unique.values()))], "company_name_in_title"
        return list(unique.values()), "multiple_company_name_matches_review"
    text = f"{title} {description}".upper()
    candidates = sorted({token for token in SYMBOL_RE.findall(text) if token in symbols})
    if len(candidates) == 1:
        return [{"symbol": candidates[0], "series": None, "isin": None, "companyName": None}], "single_symbol_token"
    if len(candidates) > 1:
        return [{"symbol": item, "series": None, "isin": None, "companyName": None} for item in candidates], "multiple_symbol_tokens_review"
    return [], "unmatched"


def parse_feed(xml_bytes: bytes, feed_name: str, feed_url: str, by_name: dict, symbols: set[str],
               collected_at: str) -> list[dict]:
    root = ET.fromstring(xml_bytes)  # stdlib parser; no external entity resolution
    entries = root.findall(".//item")
    if not entries:
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        entries = root.findall(".//atom:entry", ns)
    raw_hash = sha256(xml_bytes)
    output = []
    for entry in entries:
        def child_text(*names: str) -> str:
            for name in names:
                node = entry.find(name)
                if node is not None and node.text:
                    return node.text.strip()
            return ""
        title = clean_text(child_text("title", "{http://www.w3.org/2005/Atom}title"))
        description = clean_text(child_text("description", "summary", "{http://www.w3.org/2005/Atom}summary", "content"))
        link = child_text("link")
        if not link:
            atom_link = entry.find("{http://www.w3.org/2005/Atom}link")
            link = atom_link.attrib.get("href", "") if atom_link is not None else ""
        guid = child_text("guid", "id", "{http://www.w3.org/2005/Atom}id") or link or f"{title}|{description}"
        published = child_text("pubDate", "published", "updated", "{http://www.w3.org/2005/Atom}published",
                               "{http://www.w3.org/2005/Atom}updated")
        published_at = parse_datetime(published)
        issuers, match_status = match_issuer(title, description, by_name, symbols)
        category = classify_event(title, description, feed_name)
        fingerprint_source = "|".join((feed_url, guid, title, published_at or ""))
        event_id = sha256(fingerprint_source.encode("utf-8"))
        output.append({
            "schemaVersion": 1,
            "eventId": event_id,
            "feedName": feed_name,
            "feedUrl": feed_url,
            "feedSnapshotSha256": raw_hash,
            "guid": guid,
            "title": title,
            "description": description,
            "publishedAt": published_at,
            "collectedAt": collected_at,
            "sourceUrl": link if urlparse(link).scheme in {"http", "https"} else feed_url,
            "sourceHost": urlparse(link).hostname if urlparse(link).hostname else urlparse(feed_url).hostname,
            "issuers": issuers,
            "issuerMatchStatus": match_status,
            "eventCategory": category,
            "direction": "unassessed",
            "materiality": "unassessed",
            "reviewStatus": "pending",
            "moneyMentions": MONEY_RE.findall(f"{title} {description}"),
            "percentageMentions": PERCENT_RE.findall(f"{title} {description}"),
            "attachmentStatus": "not_downloaded",
        })
    return output


def collect(output_dir: Path = DATA, timeout: int = 30) -> dict:
    session = requests.Session()
    session.headers.update(HEADERS)
    by_name, symbols = load_security_master(session)
    collected_at = datetime.now(timezone.utc).isoformat()
    events_path = output_dir / "events.jsonl"
    output_dir.mkdir(parents=True, exist_ok=True)
    existing = set()
    if events_path.exists():
        for line in events_path.read_text(encoding="utf-8").splitlines():
            try:
                existing.add(json.loads(line)["eventId"])
            except (ValueError, KeyError):
                raise ValueError("Existing catalyst ledger contains an invalid JSONL row; refusing to append")
    feed_status = {}
    new_events = []
    for name, url in FEEDS.items():
        try:
            response = session.get(url, headers=HEADERS, timeout=(10, timeout))
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "").lower()
            if not response.content or response.content.lstrip().lower().startswith((b"<!doctype html", b"<html")):
                raise ValueError("feed returned HTML or an empty response, not RSS/XML")
            parsed = parse_feed(response.content, name, url, by_name, symbols, collected_at)
            snapshot_hash = sha256(response.content)
            raw_dir = output_dir / "raw" / datetime.now(timezone.utc).strftime("%Y%m%d")
            raw_dir.mkdir(parents=True, exist_ok=True)
            (raw_dir / f"{name}-{snapshot_hash[:16]}.xml").write_bytes(response.content)
            fresh = [event for event in parsed if event["eventId"] not in existing]
            new_events.extend(fresh)
            existing.update(event["eventId"] for event in fresh)
            feed_status[name] = {
                "status": "ok", "httpStatus": response.status_code, "contentType": content_type,
                "itemsSeen": len(parsed), "newItems": len(fresh), "snapshotSha256": snapshot_hash,
                "retrievedAt": collected_at,
            }
        except Exception as exc:
            feed_status[name] = {"status": "error", "errorType": type(exc).__name__,
                                 "message": str(exc)[:300], "retrievedAt": collected_at}
    if new_events:
        with events_path.open("a", encoding="utf-8") as handle:
            for event in new_events:
                handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
    manifest_path = output_dir / "manifest.json"
    manifest = {
        "schemaVersion": 1, "updatedAt": collected_at, "sourcePolicy": "Official NSE-hosted RSS feeds only",
        "securityMaster": {"url": NSE_MASTER_URL, "matchedCompanyNames": len(by_name),
                           "knownSymbols": len(symbols), "status": "loaded"},
        "feedStatus": feed_status, "newEventsThisRun": len(new_events),
        "ledgerEvents": len(existing),
        "limitations": [
            "RSS is a discovery feed, not a complete archival guarantee; reconcile with NSE corporate-filings CSV/XBRL.",
            "Issuer matching is exact/conservative; unresolved or multi-symbol items require review.",
            "Attachments are indexed by source link but not downloaded or cryptographically verified in this ingestion stage.",
            "Direction and materiality remain unassessed until evidence extraction and analyst validation.",
            "No third-party news is used as a substitute for exchange disclosure.",
        ],
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DATA)
    parser.add_argument("--timeout", type=int, default=30)
    args = parser.parse_args()
    manifest = collect(args.output, args.timeout)
    print(json.dumps({
        "newEvents": manifest["newEventsThisRun"],
        "ledgerEvents": manifest["ledgerEvents"],
        "feedsOk": sum(1 for value in manifest["feedStatus"].values() if value["status"] == "ok"),
        "feedsFailed": sum(1 for value in manifest["feedStatus"].values() if value["status"] != "ok"),
        "issuerNameMap": manifest["securityMaster"]["matchedCompanyNames"],
    }, indent=2))
    return 0 if any(v["status"] == "ok" for v in manifest["feedStatus"].values()) else 2


if __name__ == "__main__":
    raise SystemExit(main())
