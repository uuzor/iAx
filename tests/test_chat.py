"""SDK harness: mapping, bindings, chat/task persistence (no network).

True SDK wire behavior is proven live on the sprite (e2e); here we pin the
mapping, tool binding, history persistence, and usage recording.
"""

import json
from types import SimpleNamespace

import pytest

from pas_worker import agent as agent_mod
from pas_worker import harness as harness_mod
from pas_worker.agent import Bot, load_bot, run_chat, run_task
from pas_worker.harness import bind_tools, map_event, model_chain
from pas_worker.store import Store
from pas_worker.tools import Runtime
from pas_worker.usage import Usage


@pytest.fixture()
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("PAS_LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("PAS_CONN_OPENROUTER", "c")
    store = Store(tmp_path / "state.db")
    store.init_db()
    store.create_conversation("chat-1")
    submitted = []

    async def submit(goal):
        submitted.append(goal)
        store.create_job("job-9", "research", goal)
        return "job-9"

    rt = Runtime(store=store, clients=None, limits=None, usage=Usage(), submit_task=submit)
    return rt, store, submitted


def scripted(monkeypatch, turns):
    """Turns: list of event-lists, one per agent turn... here: single run script."""

    async def fake_run_streamed(agent, history, chain, max_turns=10):
        for event in turns:
            yield event

    monkeypatch.setattr(agent_mod, "run_agent_streamed", fake_run_streamed)
    return None


async def test_run_chat_persists_and_streams(setup, monkeypatch):
    rt, store, _ = setup
    scripted(monkeypatch, [
        {"type": "token", "text": "Hel"},
        {"type": "token", "text": "lo!"},
        {"type": "done", "reply": "Hello!", "model": "m", "prompt_tokens": 5, "completion_tokens": 3},
    ])
    events = [e async for e in run_chat(rt, Bot(), "chat-1", "hi")]
    assert events[-1]["type"] == "done"
    assert "".join(e["text"] for e in events if e["type"] == "token") == "Hello!"
    assert [m["role"] for m in store.list_messages("chat-1")] == ["user", "assistant"]
    assert rt.usage.llm_calls == 1
    assert rt.usage.prompt_tokens == 5


async def test_run_chat_tool_events_persisted_as_activity(setup, monkeypatch):
    rt, store, _ = setup
    scripted(monkeypatch, [
        {"type": "tool", "name": "web_search", "status": "searching…"},
        {"type": "done", "reply": "Found it.", "model": "m", "prompt_tokens": 1, "completion_tokens": 1},
    ])
    events = [e async for e in run_chat(rt, Bot(), "chat-1", "grants?")]
    assert events[0]["name"] == "web_search"
    roles = [m["role"] for m in store.list_messages("chat-1")]
    assert roles == ["user", "assistant", "assistant"]


async def test_run_task_persists_events_and_usage(setup, monkeypatch):
    rt, store, _ = setup
    store.create_job("job-1", "research", "ada grants")
    store.checkpoint("job-1", "persist", lambda cur: Store.upsert_artifact(cur, {
        "id": "a-1", "job_id": "job-1", "s3_key": "pas/u1/reports/job-1/report.pdf",
        "kind": "pdf", "sha256": "x", "bytes": 1, "created_at": "now",
    }))
    rt.job_id = "job-1"
    scripted(monkeypatch, [
        {"type": "tool", "name": "web_search", "status": "searching…"},
        {"type": "token", "text": "partial"},
        {"type": "done", "reply": "Summary.", "model": "m", "prompt_tokens": 9, "completion_tokens": 2},
    ])
    summary = await run_task(rt, "job-1", "ada grants")
    assert summary == "Summary."
    kinds = [e["kind"] for e in store.list_task_events("job-1")]
    assert kinds == ["tool", "message"]  # tokens reassemble into done
    assert rt.usage.completion_tokens == 2


async def test_run_task_fails_without_publish(setup, monkeypatch):
    rt, store, _ = setup
    store.create_job("job-1", "research", "ada grants")
    rt.job_id = "job-1"
    scripted(monkeypatch, [
        {"type": "done", "reply": "Status, not final.", "model": "m",
         "prompt_tokens": 1, "completion_tokens": 1},
    ])
    with pytest.raises(RuntimeError, match="without publishing"):
        await run_task(rt, "job-1", "ada grants", max_rounds=1)


def test_map_event_token_and_tool():
    delta = SimpleNamespace(delta="hi")
    assert map_event(SimpleNamespace(data=delta)) == {"type": "token", "text": "hi"}
    fn = SimpleNamespace(name="web_search", arguments='{"query": "ada"}')
    raw = SimpleNamespace(name=None, function=fn)
    item = SimpleNamespace(type="tool_call_item", raw_item=raw)
    mapped = map_event(SimpleNamespace(item=item))
    assert mapped["type"] == "tool" and mapped["name"] == "web_search"
    assert "ada" in mapped["status"]
    # Real SDK shape: name/arguments directly on the raw item.
    real = SimpleNamespace(type="tool_call_item",
                           raw_item=SimpleNamespace(name="fetch_page", arguments='{"url": "https://x/y"}'))
    mapped = map_event(SimpleNamespace(item=real))
    assert mapped["name"] == "fetch_page" and "https://x/y" in mapped["status"]
    assert map_event(SimpleNamespace()) is None
    assert map_event(SimpleNamespace(data=SimpleNamespace(delta=123))) is None


def test_bind_tools_allowlist(setup):
    rt, _, _ = setup
    assert len(bind_tools(rt, None)) == 10
    assert [t.name for t in bind_tools(rt, ["web_search"])] == ["web_search"]


def test_agent_import_registers_tools():
    import pas_worker.agent  # noqa: F401
    from pas_worker.tools import REGISTRY

    assert len(REGISTRY) == 10, f"registry has {len(REGISTRY)} tools"


def test_model_chain_and_override(setup, monkeypatch):
    chain = model_chain()
    assert chain[0][0] == "google/gemma-4-26b-a4b-it:free"
    assert "chatcompletions" in str(type(chain[0][1]).__name__).lower()
    monkeypatch.setenv("PAS_LLM_PROVIDER", "nvidia")
    monkeypatch.setenv("PAS_CONN_NVIDIA", "nv")
    chain = model_chain()
    assert chain[0][0] == "moonshotai/kimi-k3.1-pro"
    from pas_worker.harness import override_head

    chain = override_head(chain, "custom-model")
    assert chain[0][0] == "custom-model"


def test_load_bot_defaults_and_custom(tmp_path):
    store = Store(tmp_path / "s.db")
    store.init_db()
    assert load_bot(store, "default").name == "PAS"
    store.create_bot("b1", "Scout", instructions="Be terse.", tools=["web_search"], model="m")
    bot = load_bot(store, "b1")
    assert (bot.name, bot.allowlist, bot.model) == ("Scout", ["web_search"], "m")


def test_bots_crud_endpoints(tmp_path, monkeypatch):
    import pas_worker.worker as worker_mod

    store = Store(tmp_path / "state.db")
    store.init_db()
    monkeypatch.setattr(worker_mod, "store", store)
    from fastapi.testclient import TestClient

    with TestClient(worker_mod.app) as client:
        assert client.get("/bots").json()["bots"][0]["id"] == "default"
        bot_id = client.post("/bots", json={"name": "Scout"}).json()["bot_id"]
        assert client.get(f"/bots/{bot_id}").json()["name"] == "Scout"
        assert client.post("/bots", json={"name": ""}).status_code == 400
        assert client.delete(f"/bots/{bot_id}").status_code == 204
        assert client.get(f"/bots/{bot_id}").status_code == 404


def test_chat_sse_endpoint(tmp_path, monkeypatch):
    import pas_worker.worker as worker_mod

    store = Store(tmp_path / "state.db")
    store.init_db()
    monkeypatch.setattr(worker_mod, "store", store)

    async def fake_run_chat(rt, bot, conv_id, content):
        yield {"type": "token", "text": "Streamed!"}
        yield {"type": "done", "reply": "Streamed!", "model": "m",
               "prompt_tokens": 1, "completion_tokens": 1}

    monkeypatch.setattr(worker_mod, "run_chat", fake_run_chat)

    class FakeClients:
        async def aclose(self):
            return None

    class FakeGateway:
        @classmethod
        def from_env(cls, limits=None):
            return FakeClients()

    monkeypatch.setattr(worker_mod, "GatewayClients", FakeGateway)
    from fastapi.testclient import TestClient

    with TestClient(worker_mod.app) as client:
        chat_id = client.post("/chats", json={}).json()["chat_id"]
        r = client.post(f"/chats/{chat_id}/messages", json={"content": "hello"})
        assert r.status_code == 200
        events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
        assert events[-1]["reply"] == "Streamed!"
