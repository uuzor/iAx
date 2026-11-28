"""research-worker: async HTTP intake (:8080) + single-consumer job loop.

Scaffold status: intake, queue, loop, checkpoints, and resume are wired.
Stage runners are stubs (NotImplementedError) until arch Step 2, so jobs
 submitted now will reach the first stage and be marked failed with the
stage recorded — which is exactly what the resume path replays from.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from contextlib import asynccontextmanager
from datetime import date
from typing import Any

from fastapi import FastAPI, HTTPException, Response

from pas_common.limits import JobLimits
from pas_common.schemas import JobSubmitRequest, JobSubmitResponse
from pas_worker.agent import load_bot, new_bot_id, new_chat_id, run_chat, run_task
from pas_worker.clients import GatewayClients
from pas_worker.store import Store
from pas_worker.storage_s3 import MemoryS3Store, SupabaseStore
from pas_worker.tasks_hold import hold
from pas_worker.tools import Runtime
from pas_worker.usage import Usage

log = logging.getLogger("pas.worker")

limits = JobLimits.from_env()
store = Store(os.environ.get("PAS_STATE_DB", "/home/sprite/pas/state.db"))
queue: asyncio.Queue[str] = asyncio.Queue(maxsize=limits.queue_depth)
_consumers: list[asyncio.Task] = []


def _make_object_store() -> Any:
    conn = os.environ.get("PAS_CONN_SUPABASE")
    bucket = os.environ.get("PAS_S3_BUCKET", "pas-reports")
    if conn:
        return SupabaseStore(conn, bucket)
    log.warning("no PAS_CONN_SUPABASE; object writes stay in memory")
    return MemoryS3Store()


def _runtime(job_id: str | None, clients: GatewayClients, usage: Usage) -> Runtime:
    return Runtime(
        store=store,
        clients=clients,
        limits=limits,
        usage=usage,
        object_store=_make_object_store(),
        user_id=os.environ.get("PAS_USER_ID", "demo"),
        workdir=os.environ.get("PAS_WORK_DIR", "/home/sprite/pas/tmp"),
        job_id=job_id,
        submit_task=None,
    )


async def run_job(job_id: str) -> None:
    """Background agent run. The model drives tools; no fixed chain."""
    job = await asyncio.to_thread(store.get_job, job_id)
    if job is None:
        return
    try:
        clients = GatewayClients.from_env(limits)
    except KeyError as exc:
        log.error("job %s: missing connector env %s", job_id, exc)
        await asyncio.to_thread(store.set_status, job_id, "failed")
        return
    usage = Usage()
    rt = _runtime(job_id, clients, usage)
    await asyncio.to_thread(store.set_status, job_id, "running")
    await asyncio.to_thread(store.set_stage, job_id, "agent")
    log.info("job %s started: %s", job_id, (job.get("question") or "")[:80])
    h = hold(job_id)
    try:
        summary = await asyncio.wait_for(
            run_task(rt, job_id, job.get("question") or ""),
            timeout=limits.stage_timeout_s * 3,
        )
        await asyncio.to_thread(store.set_state, job_id, "summary", summary)
        await asyncio.to_thread(store.set_status, job_id, "done", True)
        log.info("job %s done", job_id)
    except Exception:
        log.exception("job %s failed", job_id)
        await asyncio.to_thread(store.set_status, job_id, "failed")
    finally:
        h.close()
        try:
            store.set_state(job_id, "usage", json.dumps(usage.to_dict()))
        except Exception:
            log.exception("job %s: usage persist failed", job_id)
        await clients.aclose()


async def _consumer() -> None:
    while True:
        job_id = await queue.get()
        try:
            await run_job(job_id)
        finally:
            queue.task_done()


@asynccontextmanager
async def lifespan(app: FastAPI):
    from pas_worker.tools import REGISTRY

    assert REGISTRY, "tool registry empty: tool modules not imported"
    log.info("tools registered: %s", sorted(REGISTRY))
    store.init_db()
    for job in store.resumable_jobs():
        try:
            queue.put_nowait(job["id"])
            log.info("resumed job %s at stage %s", job["id"], job["stage"])
        except asyncio.QueueFull:
            log.warning("queue full, job %s left for next boot", job["id"])
    for _ in range(max(1, limits.max_concurrent_jobs)):
        _consumers.append(asyncio.create_task(_consumer()))
    yield
    for task in _consumers:
        task.cancel()


app = FastAPI(title="pas-worker", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/jobs", status_code=202)
def submit_job(req: JobSubmitRequest, response: Response) -> JobSubmitResponse:
    job_id = f"job-{uuid.uuid4().hex[:12]}"
    store.create_job(job_id, req.kind.value, req.question)
    try:
        queue.put_nowait(job_id)
    except asyncio.QueueFull:
        raise HTTPException(status_code=429, detail="worker queue full")
    return JobSubmitResponse(job_id=job_id, status="queued")  # type: ignore[arg-type]


@app.get("/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    job = store.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="unknown job")
    return job


@app.get("/jobs/{job_id}/usage")
def get_job_usage(job_id: str) -> dict:
    job = store.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="unknown job")
    raw = store.get_state(job_id, "usage")
    return {
        "job_id": job_id,
        "status": job["status"],
        "stage": job["stage"],
        "usage": json.loads(raw) if raw else None,
    }


@app.get("/jobs/{job_id}/records")
def get_job_records(job_id: str) -> dict:
    job = store.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="unknown job")
    records = store.list_records(job_id)
    out = []
    for rec in records:
        src = store.get_source(rec["source_id"]) or {}
        out.append({**rec, "source_url": src.get("url"), "source_domain": src.get("domain")})
    return {"job_id": job_id, "status": job["status"], "records": out}


@app.get("/jobs/{job_id}/artifacts")
def list_job_artifacts(job_id: str) -> dict:
    job = store.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="unknown job")
    return {"job_id": job_id, "artifacts": store.list_artifacts(job_id)}


@app.post("/chats", status_code=201)
def create_chat(req: dict | None = None) -> dict:
    chat_id = new_chat_id()
    bot_id = (req or {}).get("bot_id", "default") or "default"
    title = (req or {}).get("title", "") or ""
    store.create_conversation(chat_id, bot_id=bot_id, title=title)
    return {"chat_id": chat_id, "bot_id": bot_id}


@app.get("/chats")
def list_chats() -> dict:
    return {"chats": store.list_conversations()}


@app.get("/chats/{chat_id}")
def get_chat(chat_id: str) -> dict:
    conv = store.get_conversation(chat_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="unknown chat")
    return {
        "chat_id": chat_id,
        "bot_id": conv.get("bot_id", "default"),
        "messages": store.list_messages(chat_id),
    }


@app.post("/chats/{chat_id}/messages")
async def post_chat_message(chat_id: str, req: dict):
    from fastapi.responses import StreamingResponse

    content = (req.get("content") or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="empty content")
    conv = store.get_conversation(chat_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="unknown chat")
    try:
        clients = GatewayClients.from_env(limits)
    except KeyError as exc:
        raise HTTPException(status_code=500, detail=f"missing connector env {exc}")

    async def submit_task(goal: str) -> str:
        job_id = f"job-{uuid.uuid4().hex[:12]}"
        store.create_job(job_id, "research", goal)
        try:
            queue.put_nowait(job_id)
        except asyncio.QueueFull:
            raise RuntimeError("worker queue full")
        return job_id

    rt = _runtime(None, clients, Usage())
    rt.submit_task = submit_task
    bot = load_bot(store, conv.get("bot_id", "default"))

    async def events():
        try:
            async for event in run_chat(rt, bot, chat_id, content):
                yield f"data: {json.dumps(event)}\n\n"
        finally:
            await clients.aclose()

    return StreamingResponse(events(), media_type="text/event-stream")


@app.get("/jobs/{job_id}/events")
def get_job_events(job_id: str) -> dict:
    job = store.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="unknown job")
    return {"job_id": job_id, "status": job["status"], "events": store.list_task_events(job_id)}


@app.post("/bots", status_code=201)
def create_bot(req: dict) -> dict:
    name = (req.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="name required")
    bot_id = new_bot_id()
    store.create_bot(
        bot_id,
        name,
        instructions=req.get("instructions", "") or "",
        tools=req.get("tools") or [],
        model=req.get("model", "") or "",
    )
    return {"bot_id": bot_id, "name": name}


@app.get("/bots")
def list_bots() -> dict:
    bots = [
        {"id": "default", "name": "PAS", "instructions": "", "tools": [], "model": ""},
        *[
            {
                "id": b["id"],
                "name": b["name"],
                "instructions": b["instructions"],
                "tools": json.loads(b["tools_json"] or "[]"),
                "model": b["model"],
            }
            for b in store.list_bots()
        ],
    ]
    return {"bots": bots}


@app.get("/bots/{bot_id}")
def get_bot(bot_id: str) -> dict:
    if bot_id == "default":
        return {"id": "default", "name": "PAS", "instructions": "", "tools": [], "model": ""}
    bot = store.get_bot(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="unknown bot")
    return bot


@app.put("/bots/{bot_id}")
def update_bot(bot_id: str, req: dict) -> dict:
    if bot_id == "default":
        raise HTTPException(status_code=400, detail="default bot is read-only")
    bot = store.get_bot(bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="unknown bot")
    store.create_bot(
        bot_id,
        req.get("name", bot["name"]),
        instructions=req.get("instructions", bot["instructions"]),
        tools=req.get("tools", json.loads(bot["tools_json"] or "[]")),
        model=req.get("model", bot["model"]),
    )
    return {"bot_id": bot_id}


@app.delete("/bots/{bot_id}", status_code=204)
def delete_bot(bot_id: str):
    if bot_id == "default":
        raise HTTPException(status_code=400, detail="default bot is read-only")
    store.delete_bot(bot_id)
    return None


@app.get("/jobs/{job_id}/artifacts/{filename}")
def get_job_artifact(job_id: str, filename: str):
    from fastapi.responses import Response

    job = store.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="unknown job")
    if "/" in filename or filename not in {a["s3_key"].rsplit("/", 1)[-1] for a in store.list_artifacts(job_id)}:
        raise HTTPException(status_code=404, detail="unknown artifact")
    key = next(a["s3_key"] for a in store.list_artifacts(job_id) if a["s3_key"].endswith("/" + filename))
    try:
        data = _make_object_store().get(key)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"store read failed: {exc}")
    media = {"pdf": "application/pdf", "md": "text/markdown", "json": "application/json"}.get(
        filename.rsplit(".", 1)[-1], "application/octet-stream"
    )
    return Response(content=data, media_type=media)


def main() -> None:
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8080)


if __name__ == "__main__":
    main()
