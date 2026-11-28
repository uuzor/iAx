from datetime import date

from pas_common.schemas import RecordStatus
from pas_worker.verify_rules import (
    decide_record,
    parse_deadline,
    quote_in_source,
    record_id,
)

JOB_DATE = date(2026, 11, 28)
SOURCE = "The Ada Fund offers $5,000. Applications close March 1, 2027. Open to CS undergrads."


def test_quote_match_verifies():
    status, reason = decide_record(
        "Applications close March 1, 2027.", SOURCE, "2027-03-01", JOB_DATE
    )
    assert status is RecordStatus.VERIFIED
    assert reason is None


def test_quote_mismatch_drops():
    status, _ = decide_record(
        "Winners receive a car.", SOURCE, "2027-03-01", JOB_DATE
    )
    assert status is RecordStatus.DROPPED


def test_quote_match_ignores_whitespace_case():
    assert quote_in_source("  applications   CLOSE march 1, 2027. ", SOURCE)


def test_past_deadline_flagged():
    status, reason = decide_record(
        "Applications close March 1, 2027.", SOURCE, "2026-01-01", JOB_DATE
    )
    assert status is RecordStatus.FLAGGED
    assert "past" in reason


def test_unknown_deadline_flagged():
    status, reason = decide_record(
        "Applications close March 1, 2027.", SOURCE, "soon-ish", JOB_DATE
    )
    assert status is RecordStatus.FLAGGED
    assert "unknown" in reason


def test_deadline_formats():
    assert parse_deadline("2027-03-01") == date(2027, 3, 1)
    assert parse_deadline("March 1, 2027") == date(2027, 3, 1)
    assert parse_deadline("garbage") is None


def test_record_id_deterministic():
    assert record_id("https://x/y", "Ada") == record_id("https://x/y", "ada ")
    assert record_id("https://x/y", "Ada") != record_id("https://x/y", "Bob")
