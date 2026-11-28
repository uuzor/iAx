import sqlite3

import pytest

from pas_worker.store import Store, utcnow


def _source():
    return {
        "id": "src-1",
        "url": "https://example.org/ada",
        "accessed_at": utcnow(),
        "sha256": "s" * 64,
        "s3_key": None,
        "domain": "example.org",
        "is_primary": 1,
    }


def _record(job_id="job-1", **over):
    row = {
        "id": "record-1",
        "job_id": job_id,
        "kind": "scholarship",
        "title": "Ada",
        "sponsor": None,
        "deadline": None,
        "eligibility_json": "{}",
        "amount": None,
        "source_id": "src-1",
        "quote": "q",
        "status": "verified",
        "eligibility_decision": "unknown",
        "eligibility_confidence": None,
        "flag_reason": None,
    }
    row.update(over)
    return row


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "state.db")
    s.init_db()
    s.init_db()  # re-apply is safe
    return s


def test_double_create_job_is_one_row(store):
    store.create_job("job-1", "research", "q?")
    store.create_job("job-1", "research", "q?")
    assert store.get_job("job-1")["status"] == "queued"


def test_checkpoint_is_atomic(store):
    store.create_job("job-1", "research", "q?")
    store.checkpoint(
        "job-1", "fetch", lambda cur: Store.upsert_source(cur, _source())
    )

    def writes(cur):
        Store.upsert_record(cur, _record())
        raise RuntimeError("boom mid-stage")

    with pytest.raises(RuntimeError):
        store.checkpoint("job-1", "extract", writes)
    job = store.get_job("job-1")
    assert job["stage"] == "fetch"  # stage did NOT advance to extract
    with store._connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM records").fetchone()[0] == 0


def test_rerun_stage_upserts_no_duplicates(store):
    store.create_job("job-1", "research", "q?")
    store.checkpoint(
        "job-1", "fetch", lambda cur: Store.upsert_source(cur, _source())
    )
    for _ in range(2):
        store.checkpoint(
            "job-1", "extract", lambda cur: Store.upsert_record(cur, _record())
        )
    with store._connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM records").fetchone()[0] == 1
    assert store.get_job("job-1")["stage"] == "extract"


def test_outbox_double_enqueue_sends_once(store):
    store.create_job("job-1", "research", "q?")
    assert store.enqueue_notification("n-1", "job-1", "slack") is True
    assert store.enqueue_notification("n-2", "job-1", "slack") is False
    assert len(store.pending_notifications()) == 1
    store.mark_notification_sent("job-1", "slack", "ts-1")
    assert store.pending_notifications() == []


def test_resumable_jobs_lists_active(store):
    store.create_job("job-1", "research", "q?")
    store.create_job("job-2", "research", "q?")
    store.set_status("job-1", "running")
    store.set_status("job-2", "done", finished=True)
    ids = [j["id"] for j in store.resumable_jobs()]
    assert ids == ["job-1"]


def test_artifact_s3_key_unique(store):
    store.create_job("job-1", "research", "q?")
    art = {
        "id": "a-1",
        "job_id": "job-1",
        "s3_key": "pas/u/reports/job-1/report.pdf",
        "kind": "pdf",
        "sha256": "x",
        "bytes": 1,
        "created_at": utcnow(),
    }
    with store._connect() as conn:
        Store.upsert_artifact(conn.cursor(), art)
        Store.upsert_artifact(conn.cursor(), {**art, "id": "a-2"})
        count = conn.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0]
    assert count == 1
