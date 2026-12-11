"""Fail-closed checks for the proposed public-core export staging directory.

This is a hygiene gate, not a substitute for secret scanning or legal/IP review.
It intentionally permits only small text/source files under public-core/.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "public-core"
ALLOWED_SUFFIXES = {".md", ".py", ".toml", ".yml", ".yaml", ".txt"}
MAX_FILE_BYTES = 200_000
FORBIDDEN_NAME_PARTS = (
    ".env", "credential", "secret", "token", "dashboard_data",
    "forecast", "ranking", "watchlist", "upstox", "market_data",
    "model_weight", "performance", "bhavcopy",
)
SECRET_PATTERNS = (
    re.compile(r"(?i)\bgh[pousr]_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"(?i)\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"(?i)\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"(?i)-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"(?i)\bUPSTOX_ANALYTICS_TOKEN\s*[:=]\s*['\"]?[^\s'\"]{8,}"),
    re.compile(r"(?i)\b(?:api[_-]?key|access[_-]?token|client[_-]?secret)\s*[:=]\s*['\"]?[^\s'\"]{12,}"),
)


def audit() -> list[str]:
    errors: list[str] = []
    if not PUBLIC.is_dir():
        return ["public-core/ directory is missing"]
    files = sorted(p for p in PUBLIC.rglob("*") if p.is_file())
    if not files:
        return ["public-core/ contains no files"]
    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        lower = path.name.lower()
        if path.is_symlink():
            errors.append(f"{rel}: symlinks are not permitted")
            continue
        if path.suffix.lower() not in ALLOWED_SUFFIXES:
            errors.append(f"{rel}: file type is not allowed")
        if any(part in lower for part in FORBIDDEN_NAME_PARTS):
            errors.append(f"{rel}: filename suggests private or operational content")
        size = path.stat().st_size
        if size > MAX_FILE_BYTES:
            errors.append(f"{rel}: exceeds {MAX_FILE_BYTES} byte staging limit")
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            errors.append(f"{rel}: not UTF-8 text")
            continue
        for pattern in SECRET_PATTERNS:
            if pattern.search(content):
                errors.append(f"{rel}: possible credential or private key pattern")
                break
    return errors


if __name__ == "__main__":
    findings = audit()
    if findings:
        print("PUBLIC CORE BOUNDARY: FAIL")
        for finding in findings:
            print(f"- {finding}")
        sys.exit(1)
    print("PUBLIC CORE BOUNDARY: PASS (hygiene check only; release review still required)")
