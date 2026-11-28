"""Control plane: users, per-user routing, ownership, usage aggregation.

Auth: X-API-Key per user (issued at signup, stored hashed). Every job is
owned by the user who submitted it; reads check ownership. Usage is pulled
live from each user's Sprite (GET /jobs/<id>/usage on the worker), so no
inbound networking to the laptop is ever needed.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.db import User, open_store
from app.provisioning import ensure_user_sprite
from pas_common.schemas import JobSubmitRequest

app = FastAPI(title="pas-control-plane")
store = open_store()

# React dashboard (web/dist). Built with `npm run build` in web/.
WEB_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"
if (WEB_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(WEB_DIST / "index.html")


class SignupRequest(BaseModel):
    user_id: str | None = None


class SignupResponse(BaseModel):
    user_id: str
    api_key: str
    sprite_name: str
    sprite_url: str


async def current_user(
    x_api_key: Annotated[str | None, Header()] = None,
) -> User:
    if not x_api_key:
        raise HTTPException(status_code=401, detail="missing X-API-Key")
    user = store.auth(x_api_key)
    if user is None:
        raise HTTPException(status_code=401, detail="invalid API key")
    return user


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/users", status_code=201)
async def signup(req: SignupRequest) -> SignupResponse:
    user_id = (req.user_id or f"u{uuid.uuid4().hex[:8]}").strip()
    if not user_id or store.get_user(user_id):
        raise HTTPException(status_code=409, detail="user exists or invalid id")
    try:
        sprite_name, sprite_url = ensure_user_sprite(user_id)
    except KeyError:
        raise HTTPException(status_code=500, detail="SPRITE_TOKEN not configured")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"provisioning failed: {exc}")
    user, raw_key = store.create_user(user_id, sprite_name, sprite_url)
    return SignupResponse(
        user_id=user.id, api_key=raw_key,
        sprite_name=user.sprite_name, sprite_url=user.sprite_url,
    )


async def _forward(user: User, method: str, path: str, payload: dict | None = None) -> dict:
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.request(
                method, f"{user.sprite_url}{path}", json=payload
            )
            resp.raise_for_status()
            return resp.json()
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=exc.response.status_code, detail="worker error")
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"worker unreachable: {exc}")


async def _forward_bytes(user: User, path: str) -> tuple[bytes, str]:
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.get(f"{user.sprite_url}{path}")
            resp.raise_for_status()
            return resp.content, resp.headers.get("content-type", "application/octet-stream")
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=exc.response.status_code, detail="worker error")
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"worker unreachable: {exc}")


@app.post("/jobs", status_code=202)
async def submit_job(
    req: JobSubmitRequest,
    user: User = Depends(current_user),
    idempotency_key: Annotated[str | None, Header()] = None,
) -> dict:
    if idempotency_key and (hit := store.idem_get(user.id, idempotency_key)):
        return hit
    body = await _forward(user, "POST", "/jobs", req.model_dump())
    store.own_job(user.id, body["job_id"])
    if idempotency_key:
        store.idem_put(user.id, idempotency_key, body)
    return body


@app.get("/jobs/{job_id}")
async def get_job(job_id: str, user: User = Depends(current_user)) -> dict:
    if store.job_owner(job_id) != user.id:
        raise HTTPException(status_code=404, detail="unknown job")
    return await _forward(user, "GET", f"/jobs/{job_id}")


@app.get("/jobs/{job_id}/usage")
async def job_usage(job_id: str, user: User = Depends(current_user)) -> dict:
    if store.job_owner(job_id) != user.id:
        raise HTTPException(status_code=404, detail="unknown job")
    return await _forward(user, "GET", f"/jobs/{job_id}/usage")


@app.get("/jobs/{job_id}/records")
async def job_records(job_id: str, user: User = Depends(current_user)) -> dict:
    if store.job_owner(job_id) != user.id:
        raise HTTPException(status_code=404, detail="unknown job")
    return await _forward(user, "GET", f"/jobs/{job_id}/records")


@app.get("/jobs/{job_id}/artifacts")
async def job_artifacts(job_id: str, user: User = Depends(current_user)) -> dict:
    if store.job_owner(job_id) != user.id:
        raise HTTPException(status_code=404, detail="unknown job")
    return await _forward(user, "GET", f"/jobs/{job_id}/artifacts")


@app.get("/jobs/{job_id}/artifacts/{filename}")
async def job_artifact(job_id: str, filename: str, user: User = Depends(current_user)):
    from fastapi.responses import Response

    if store.job_owner(job_id) != user.id or "/" in filename:
        raise HTTPException(status_code=404, detail="unknown job")
    data, media = await _forward_bytes(user, f"/jobs/{job_id}/artifacts/{filename}")
    return Response(content=data, media_type=media)


@app.post("/chats", status_code=201)
async def create_chat(req: dict | None = None, user: User = Depends(current_user)) -> dict:
    body = await _forward(user, "POST", "/chats", req or {})
    store.own_chat(user.id, body["chat_id"])
    return body


@app.get("/chats")
async def list_chats(user: User = Depends(current_user)) -> dict:
    body = await _forward(user, "GET", "/chats")
    mine = [c for c in body.get("chats", []) if store.chat_owner(c["id"]) == user.id]
    return {"chats": mine}


@app.get("/chats/{chat_id}")
async def get_chat(chat_id: str, user: User = Depends(current_user)) -> dict:
    if store.chat_owner(chat_id) != user.id:
        raise HTTPException(status_code=404, detail="unknown chat")
    return await _forward(user, "GET", f"/chats/{chat_id}")


@app.post("/chats/{chat_id}/messages")
async def post_chat_message(chat_id: str, req: dict, user: User = Depends(current_user)):
    from fastapi.responses import StreamingResponse

    if store.chat_owner(chat_id) != user.id:
        raise HTTPException(status_code=404, detail="unknown chat")

    async def relay():
        try:
            async with httpx.AsyncClient(timeout=300) as client:
                async with client.stream(
                    "POST", f"{user.sprite_url}/chats/{chat_id}/messages", json=req
                ) as resp:
                    resp.raise_for_status()
                    async for chunk in resp.aiter_bytes():
                        yield chunk
        except httpx.HTTPError as exc:
            yield f'data: {{"type": "error", "message": "worker unreachable: {exc}"}}\n\n'.encode()

    return StreamingResponse(relay(), media_type="text/event-stream")


@app.get("/jobs/{job_id}/events")
async def job_events(job_id: str, user: User = Depends(current_user)) -> dict:
    if store.job_owner(job_id) != user.id:
        raise HTTPException(status_code=404, detail="unknown job")
    return await _forward(user, "GET", f"/jobs/{job_id}/events")


@app.post("/bots", status_code=201)
async def create_bot(req: dict, user: User = Depends(current_user)) -> dict:
    body = await _forward(user, "POST", "/bots", req)
    store.own_bot(user.id, body["bot_id"])
    return body


@app.get("/bots")
async def list_bots(user: User = Depends(current_user)) -> dict:
    body = await _forward(user, "GET", "/bots")
    mine = [
        b for b in body.get("bots", [])
        if b["id"] == "default" or store.bot_owner(b["id"]) == user.id
    ]
    return {"bots": mine}


@app.get("/bots/{bot_id}")
async def get_bot(bot_id: str, user: User = Depends(current_user)) -> dict:
    if bot_id != "default" and store.bot_owner(bot_id) != user.id:
        raise HTTPException(status_code=404, detail="unknown bot")
    return await _forward(user, "GET", f"/bots/{bot_id}")


@app.put("/bots/{bot_id}")
async def update_bot(bot_id: str, req: dict, user: User = Depends(current_user)) -> dict:
    if bot_id == "default" or store.bot_owner(bot_id) != user.id:
        raise HTTPException(status_code=404, detail="unknown bot")
    return await _forward(user, "PUT", f"/bots/{bot_id}", req)


@app.delete("/bots/{bot_id}", status_code=204)
async def delete_bot(bot_id: str, user: User = Depends(current_user)):
    if bot_id == "default" or store.bot_owner(bot_id) != user.id:
        raise HTTPException(status_code=404, detail="unknown bot")
    await _forward(user, "DELETE", f"/bots/{bot_id}")
    return None


@app.get("/usage")
async def user_usage(user: User = Depends(current_user)) -> dict:
    """Aggregate usage across the user's jobs by pulling the worker."""
    totals: dict[str, float] = {}
    models: dict[str, int] = {}
    jobs_out: list[dict] = []
    for job_id in store.user_jobs(user.id):
        try:
            detail = await _forward(user, "GET", f"/jobs/{job_id}/usage")
        except HTTPException:
            continue
        usage = detail.get("usage", {}) or {}
        jobs_out.append({"job_id": job_id, "status": detail.get("status"), "usage": usage})
        for key, value in usage.items():
            if key == "models" and isinstance(value, dict):
                for model, count in value.items():
                    models[model] = models.get(model, 0) + int(count or 0)
            elif isinstance(value, (int, float)):
                totals[key] = totals.get(key, 0) + value
    return {"user_id": user.id, "jobs": len(jobs_out), "totals": totals, "models": models, "by_job": jobs_out}


def main() -> None:
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)


if __name__ == "__main__":
    main()
