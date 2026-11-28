"""Tool registry: every agent capability is a Tool, not a pipeline stage.

A Tool has a name, a JSON-arg schema (shown to the model), and an async
handler. Bots allowlist tools by name ([] = all). Tools that persist run
state require rt.job_id (task runs); in chat they return ephemeral output.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Runtime:
    store: Any
    clients: Any
    limits: Any
    usage: Any = None
    object_store: Any = None
    user_id: str = "demo"
    workdir: str = "/tmp/pas-work"
    job_id: str | None = None  # set for background task runs only
    submit_task: Callable[[str], Awaitable[str]] | None = None


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    handler: Callable[[Runtime, dict], Awaitable[dict]]
    needs_job: bool = False


REGISTRY: dict[str, Tool] = {}


def tool(
    name: str, description: str, parameters: dict, needs_job: bool = False
):
    def deco(fn: Callable[[Runtime, dict], Awaitable[dict]]) -> Tool:
        REGISTRY[name] = Tool(name, description, parameters, fn, needs_job)
        return REGISTRY[name]

    return deco


def tools_for(allowlist: list[str] | None) -> dict[str, Tool]:
    if not allowlist:
        return dict(REGISTRY)
    return {n: t for n, t in REGISTRY.items() if n in allowlist}


async def dispatch(
    rt: Runtime, name: str, args: dict, available: dict[str, Tool]
) -> dict:
    t = available.get(name)
    if t is None:
        return {"error": f"unknown or disabled tool: {name}"}
    if t.needs_job and not rt.job_id:
        return {"error": f"{name} needs a background task; call spawn_task first"}
    try:
        return await t.handler(rt, args or {})
    except Exception as exc:  # noqa: BLE001 - tools report, never raise
        return {"error": f"{type(exc).__name__}: {str(exc)[:300]}"}


def tool_specs(available: dict[str, Tool]) -> str:
    lines = []
    for t in available.values():
        lines.append(f"- {t.name} {t.parameters} — {t.description}")
    return "\n".join(lines)
