"""Task tools: spawn background agent runs, check them."""

from __future__ import annotations

from typing import Any

from pas_worker.tools import Runtime, tool


@tool(
    "spawn_task",
    "Start a background agent run for a long goal (e.g. a verified report). Returns job_id.",
    {"goal": "string (required)"},
)
async def spawn_task(rt: Runtime, args: dict) -> dict:
    if rt.submit_task is None:
        return {"error": "task submission unavailable in this context"}
    goal = args.get("goal", "").strip()
    if not goal:
        return {"error": "empty goal"}
    job_id = await rt.submit_task(goal)
    return {"job_id": job_id, "status": "queued"}


@tool(
    "task_status",
    "Check a background task: status, activity, and results when done.",
    {"job_id": "string (required)"},
)
async def task_status(rt: Runtime, args: dict) -> dict:
    job = rt.store.get_job(args.get("job_id", ""))
    if not job:
        return {"error": "unknown job"}
    out: dict[str, Any] = {"status": job["status"], "stage": job["stage"]}
    if job["status"] == "done":
        recs = rt.store.list_records(job["id"])
        arts = rt.store.list_artifacts(job["id"])
        out["verified"] = sum(1 for r in recs if r["status"] == "verified")
        out["flagged"] = sum(1 for r in recs if r["status"] == "flagged")
        out["files"] = [a["s3_key"].rsplit("/", 1)[-1] for a in arts]
    return out
