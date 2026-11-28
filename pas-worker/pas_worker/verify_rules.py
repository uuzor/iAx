"""Verify rules: pure functions. No I/O, no LLM calls.

- Quote must occur in the stored source text, else DROPPED.
- Deadline must be in the future vs the job date, else FLAGGED.
- Unparseable/missing deadline is FLAGGED (unknown), never silently verified.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime

from pas_common.schemas import RecordStatus

_WS = re.compile(r"\s+")


def normalize(text: str) -> str:
    return _WS.sub(" ", text).strip().casefold()


def quote_in_source(quote: str, source_text: str) -> bool:
    q = normalize(quote)
    return bool(q) and q in normalize(source_text)


def parse_deadline(deadline: str | None) -> date | None:
    if not deadline:
        return None
    text = deadline.strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d %b %Y", "%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    try:  # ISO datetime prefix, e.g. 2026-12-01T23:59:00
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def deadline_is_future(deadline: str | None, job_date: date) -> bool | None:
    """True = future, False = past, None = unknown (missing/unparseable)."""
    parsed = parse_deadline(deadline)
    if parsed is None:
        return None
    return parsed > job_date


def record_id(source_url: str, title: str) -> str:
    digest = hashlib.sha256(
        f"{source_url.strip()}\0{normalize(title)}".encode()
    ).hexdigest()
    return f"record-{digest}"


def decide_record(
    quote: str,
    source_text: str,
    deadline: str | None,
    job_date: date,
) -> tuple[RecordStatus, str | None]:
    """Return (status, flag_reason). Dropped records carry no reason."""
    if not quote_in_source(quote, source_text):
        return RecordStatus.DROPPED, None
    verdict = deadline_is_future(deadline, job_date)
    if verdict is False:
        return RecordStatus.FLAGGED, "deadline is in the past"
    if verdict is None:
        return RecordStatus.FLAGGED, "deadline unknown or unparseable"
    return RecordStatus.VERIFIED, None
