"""Tool registry + research/publish/task tools with fakes (no network)."""

import json
from datetime import date

import httpx
import pytest

from pas_common.limits import JobLimits
from pas_worker.clients import ChatResult, GatewayClients, parse_json_response
from pas_worker.storage_s3 import MemoryS3Store
from pas_worker.store import Store
from pas_worker.tools import Runtime, dispatch, tools_for
from pas_worker.tools.web import source_id
from pas_worker.usage import Usage

import pas_worker.tools.publish  # noqa: F401
import pas_worker.tools.research  # noqa: F401
import pas_worker.tools.tasks  # noqa: F401
import pas_worker.tools.web  # noqa: F401

SOURCE_TEXT = (
    "The Ada Fund offers $5,000. Applications close March 1, 2027. "
    "Open to CS undergraduates with GPA above 3.0."
)
EXTRACT_JSON = json.dumps(
    [
        {
            "title": "Ada Grant",
            "sponsor": "Ada Fund",
            "deadline": "2027-03-01",
            "eligibility": {"gpa": ">=3.0"},
            "amount": "$5,000",
            "quote": "Applications close March 1, 2027.",
        }
    ]
)


class FakeClients:
    def __init__(self, chat_text="# Report\n"):
        self.chat_text = chat_text
        self.chats = 0

    async def chat(self, messages, max_tokens=2000, **kwargs):
        self.chats += 1
        return ChatResult(text=self.chat_text, model="fake",
                          prompt_tokens=10, completion_tokens=20)

    async def exa_search(self, query, objective, num_results=5):
        return [{"url": "https://example.org/ada", "title": "Ada",
                 "highlights": ["$5,000"]}]

    async def exa_contents(self, ids):
        return [{"text": SOURCE_TEXT}]


@pytest.fixture()
def rt(tmp_path):
    store = Store(tmp_path / "state.db")
    store.init_db()
    store.create_job("job-1", "research", "grants?")
    return Runtime(
        store=store,
        clients=FakeClients(),
        limits=JobLimits(),
        usage=Usage(),
        object_store=MemoryS3Store(),
        user_id="u1",
        workdir=str(tmp_path / "work"),
        job_id="job-1",
    )


async def test_web_search_persists_sources(rt):
    out = await dispatch(rt, "web_search", {"query": "q", "objective": "o"}, tools_for(None))
    assert len(out["results"]) == 1
    assert rt.store.get_source(source_id("https://example.org/ada")) is not None
    assert rt.usage.exa_searches == 1


async def test_fetch_page_stores_text(rt):
    out = await dispatch(rt, "fetch_page", {"url": "https://example.org/ada"}, tools_for(None))
    assert "Ada Fund" in out["text"]
    sid = source_id("https://example.org/ada")
    assert rt.store.get_state("job-1", f"src_text:{sid}") == SOURCE_TEXT
    assert rt.usage.pages_fetched == 1


async def test_extract_and_verify(rt):
    await dispatch(rt, "fetch_page", {"url": "https://example.org/ada"}, tools_for(None))
    rt.clients.chat_text = EXTRACT_JSON
    out = await dispatch(rt, "extract_records", {"url": "https://example.org/ada"}, tools_for(None))
    assert out["records"] == 1
    counts = await dispatch(rt, "verify_records", {}, tools_for(None))
    assert counts == {"verified": 1, "flagged": 0, "dropped": 0}
    assert rt.usage.records_verified == 1


async def test_extract_needs_fetch_first(rt):
    out = await dispatch(rt, "extract_records", {"url": "https://example.org/x"}, tools_for(None))
    assert "error" in out


async def test_report_render_publish(rt):
    await dispatch(rt, "fetch_page", {"url": "https://example.org/ada"}, tools_for(None))
    rt.clients.chat_text = EXTRACT_JSON
    await dispatch(rt, "extract_records", {"url": "https://example.org/ada"}, tools_for(None))
    await dispatch(rt, "verify_records", {}, tools_for(None))
    rt.clients.chat_text = "# Report\n\n- Ada Grant.\n"
    rep = await dispatch(rt, "write_report", {}, tools_for(None))
    assert rep["verified"] == 1
    files = await dispatch(rt, "render_files", {}, tools_for(None))
    assert files["files"] == ["report.pdf", "report.md", "records.json"]
    pub = await dispatch(rt, "publish_files", {}, tools_for(None))
    assert len(pub["artifacts"]) == 3
    assert len(rt.store.list_artifacts("job-1")) == 4  # + manifest
    assert rt.object_store.objects["pas/u1/reports/job-1/report.pdf"].startswith(b"%PDF")
    assert rt.usage.bytes_stored > 0


async def test_spawn_and_status_tasks(tmp_path):
    store = Store(tmp_path / "s.db")
    store.init_db()
    submitted = []

    async def submit(goal):
        submitted.append(goal)
        store.create_job("job-9", "research", goal)
        return "job-9"

    rt = Runtime(store=store, clients=FakeClients(), limits=JobLimits(),
                 usage=Usage(), submit_task=submit)
    out = await dispatch(rt, "spawn_task", {"goal": "deep dive"}, tools_for(None))
    assert out["job_id"] == "job-9"
    status = await dispatch(rt, "task_status", {"job_id": "job-9"}, tools_for(None))
    assert status["status"] == "queued"


async def test_dispatch_guards():
    rt = Runtime(store=None, clients=FakeClients(), limits=JobLimits())
    assert "error" in await dispatch(rt, "nope", {}, tools_for(None))
    assert "error" in await dispatch(rt, "verify_records", {}, tools_for(None))
    limited = tools_for(["web_search"])
    assert "error" in await dispatch(rt, "fetch_page", {"url": "x"}, limited)
    ok = await dispatch(rt, "web_search", {"query": "q"}, limited)
    assert len(ok["results"]) == 1


async def test_chat_falls_back_on_exhausted_credit():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body["model"])
        if body["model"] == "primary":
            return httpx.Response(403, json={"error": {"metadata": {"reason": "credits_exhausted"}}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})

    clients = GatewayClients(
        llm_conn="c", model="primary", fallbacks=("fallback",),
        limits=JobLimits(gateway_retries=0),
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    result = await clients.chat([{"role": "user", "content": "x"}])
    assert result.text == "hi" and result.model == "fallback"
    assert calls == ["primary", "fallback"]


async def test_chat_falls_back_after_429(monkeypatch):
    import pas_worker.clients as clients_mod

    sleeps = []

    async def fake_sleep(s):
        sleeps.append(s)

    monkeypatch.setattr(clients_mod.asyncio, "sleep", fake_sleep)
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body["model"])
        if body["model"] == "primary":
            return httpx.Response(429, json={"error": {"message": "slow down"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "fb"}}]})

    clients = GatewayClients(
        llm_conn="c", model="primary", fallbacks=("fallback",),
        limits=JobLimits(gateway_retries=1),
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    result = await clients.chat([{"role": "user", "content": "x"}])
    assert result.text == "fb"
    assert calls[0] == "primary" and calls[-1] == "fallback"
    assert sleeps and all(s >= 8.0 for s in sleeps[:2])


def test_parse_json_response_shapes():
    assert parse_json_response('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json_response('[{"a": 1}]') == [{"a": 1}]
    assert parse_json_response('Thinking…\n{"q": []}\nDone.') == {"q": []}
