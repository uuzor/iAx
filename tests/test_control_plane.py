"""Control plane: signup, auth, ownership, usage aggregation (no network)."""

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.db import MemoryStore


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(main, "store", MemoryStore())
    monkeypatch.setattr(
        main, "ensure_user_sprite", lambda uid: (f"u-{uid}-main", f"https://{uid}.test")
    )

    async def fake_forward(user, method, path, payload=None):
        if path == "/jobs" and method == "POST":
            return {"job_id": "job-1", "status": "queued"}
        if path == "/bots" and method == "POST":
            return {"bot_id": "bot-1", "name": "Scout"}
        if path == "/bots":
            return {"bots": [{"id": "default", "name": "PAS"}, {"id": "bot-1", "name": "Scout"}]}
        if path == "/bots/bot-1":
            return {"id": "bot-1", "name": "Scout"}
        if path == "/jobs/job-1":
            return {"id": "job-1", "status": "done", "stage": "notify"}
        if path == "/jobs/job-1/usage":
            return {
                "job_id": "job-1",
                "status": "done",
                "usage": {"llm_calls": 3, "bytes_stored": 100, "models": {"m": 3}},
            }
        raise AssertionError(f"unexpected {method} {path}")

    monkeypatch.setattr(main, "_forward", fake_forward)
    return TestClient(main.app)


def test_signup_returns_key_once(client):
    r = client.post("/users", json={"user_id": "alice"})
    assert r.status_code == 201
    body = r.json()
    assert body["user_id"] == "alice"
    assert body["api_key"].startswith("pas_")
    assert body["sprite_name"] == "u-alice-main"
    # key is stored hashed: same key authenticates, listing users leaks nothing
    assert "key_hash" not in body


def test_jobs_need_auth_and_ownership(client):
    assert client.post("/jobs", json={"question": "q"}).status_code == 401
    alice = client.post("/users", json={"user_id": "alice"}).json()["api_key"]
    bob = client.post("/users", json={"user_id": "bob"}).json()["api_key"]

    sub = client.post(
        "/jobs", json={"question": "q"}, headers={"X-API-Key": alice}
    )
    assert sub.status_code == 202
    assert client.get("/jobs/job-1", headers={"X-API-Key": alice}).status_code == 200
    # bob cannot read alice's job
    assert client.get("/jobs/job-1", headers={"X-API-Key": bob}).status_code == 404


def test_idempotency_key_scoped_per_user(client):
    alice = client.post("/users", json={"user_id": "alice"}).json()["api_key"]
    headers = {"X-API-Key": alice, "Idempotency-Key": "k1"}
    first = client.post("/jobs", json={"question": "q"}, headers=headers).json()
    second = client.post("/jobs", json={"question": "other"}, headers=headers).json()
    assert first == second


def test_index_serves_dashboard(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Personal Agent Society" in r.text


def test_bots_ownership(client):
    alice = client.post("/users", json={"user_id": "alice"}).json()["api_key"]
    bob = client.post("/users", json={"user_id": "bob"}).json()["api_key"]
    bot_id = client.post("/bots", json={"name": "Scout"}, headers={"X-API-Key": alice}).json()["bot_id"]
    assert bot_id == "bot-1"
    mine = client.get("/bots", headers={"X-API-Key": alice}).json()["bots"]
    assert {b["id"] for b in mine} == {"default", "bot-1"}
    theirs = client.get("/bots", headers={"X-API-Key": bob}).json()["bots"]
    assert {b["id"] for b in theirs} == {"default"}
    assert client.get(f"/bots/{bot_id}", headers={"X-API-Key": bob}).status_code == 404
    assert client.put(f"/bots/{bot_id}", json={"name": "x"}, headers={"X-API-Key": bob}).status_code == 404


def test_usage_aggregates_from_worker(client):
    alice = client.post("/users", json={"user_id": "alice"}).json()["api_key"]
    headers = {"X-API-Key": alice}
    client.post("/jobs", json={"question": "q"}, headers=headers)
    usage = client.get("/usage", headers=headers).json()
    assert usage["user_id"] == "alice"
    assert usage["jobs"] == 1
    assert usage["totals"]["llm_calls"] == 3
    assert usage["totals"]["bytes_stored"] == 100
    assert usage["models"] == {"m": 3}
