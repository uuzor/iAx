"""OpenAI Agents SDK harness.

Models point at the Sprites gateway (OpenAI-compatible endpoints); the
gateway injects every credential. Registry tools bind as FunctionTools
(strict_mode off: third-party endpoints don't do strict schemas).
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from agents import Agent, Runner, function_tool
from agents.models.openai_chatcompletions import OpenAIChatCompletionsModel
from openai import AsyncOpenAI

from pas_common.gateway import connector_url
from pas_worker.tools import Runtime, dispatch, tools_for

log = logging.getLogger("pas.harness")

NVIDIA_DEFAULT = "moonshotai/kimi-k3.1-pro"
OPENROUTER_DEFAULT = "google/gemma-4-26b-a4b-it:free"


def gateway_model(model_id: str, provider: str, conn_id: str) -> OpenAIChatCompletionsModel:
    client = AsyncOpenAI(
        base_url=connector_url(provider, conn_id), api_key="sprites-gateway", timeout=120.0
    )
    return OpenAIChatCompletionsModel(model=model_id, openai_client=client)


def _provider_config() -> tuple[str, str, str, list[str]]:
    provider = os.environ.get("PAS_LLM_PROVIDER", "openrouter")
    if provider == "nvidia":
        return (
            "custom_api",
            os.environ["PAS_CONN_NVIDIA"],
            os.environ.get("PAS_NVIDIA_MODEL", NVIDIA_DEFAULT),
            [m.strip() for m in os.environ.get("PAS_NVIDIA_FALLBACKS", "").split(",") if m.strip()],
        )
    return (
        "openrouter",
        os.environ["PAS_CONN_OPENROUTER"],
        os.environ.get("PAS_OPENROUTER_MODEL", OPENROUTER_DEFAULT),
        [m.strip() for m in os.environ.get("PAS_OPENROUTER_FALLBACKS", "").split(",") if m.strip()],
    )


def model_chain() -> list[tuple[str, OpenAIChatCompletionsModel]]:
    """(model_id, model) in fallback order, from env."""
    provider, conn, first, rest = _provider_config()
    return [(m, gateway_model(m, provider, conn)) for m in [first, *rest]]


def override_head(chain: list, model_id: str) -> list:
    """Put a bot-specific model first, keeping env fallbacks behind it."""
    provider, conn, _, _ = _provider_config()
    return [(model_id, gateway_model(model_id, provider, conn))] + chain


def bind_tools(rt: Runtime, allowlist: list[str] | None) -> list:
    available = tools_for(allowlist or None)

    async def call(name: str, args: dict) -> str:
        return json.dumps(await dispatch(rt, name, args, available))

    bound = []
    if "web_search" in available:
        @function_tool(strict_mode=False)
        async def web_search(query: str, objective: str = "") -> str:
            """Search the live web. Returns titles, URLs, highlights."""
            return await call("web_search", {"query": query, "objective": objective})

        bound.append(web_search)
    if "fetch_page" in available:
        @function_tool(strict_mode=False)
        async def fetch_page(url: str) -> str:
            """Fetch one page's full text (truncated)."""
            return await call("fetch_page", {"url": url})

        bound.append(fetch_page)
    if "extract_records" in available:
        @function_tool(strict_mode=False)
        async def extract_records(url: str) -> str:
            """Extract structured records from an already-fetched page."""
            return await call("extract_records", {"url": url})

        bound.append(extract_records)
    if "verify_records" in available:
        @function_tool(strict_mode=False)
        async def verify_records() -> str:
            """Verify staged records against quoted source text."""
            return await call("verify_records", {})

        bound.append(verify_records)
    if "write_report" in available:
        @function_tool(strict_mode=False)
        async def write_report() -> str:
            """Synthesize verified records into the Markdown report."""
            return await call("write_report", {})

        bound.append(write_report)
    if "render_files" in available:
        @function_tool(strict_mode=False)
        async def render_files() -> str:
            """Render report.pdf, report.md, records.json to disk."""
            return await call("render_files", {})

        bound.append(render_files)
    if "publish_files" in available:
        @function_tool(strict_mode=False)
        async def publish_files() -> str:
            """Upload rendered files to the bucket with manifest last."""
            return await call("publish_files", {})

        bound.append(publish_files)
    if "notify" in available:
        @function_tool(strict_mode=False)
        async def notify(text: str) -> str:
            """Post a short message to the user's Slack channel."""
            return await call("notify", {"text": text})

        bound.append(notify)
    if "spawn_task" in available:
        @function_tool(strict_mode=False)
        async def spawn_task(goal: str) -> str:
            """Start a background agent run for a long goal. Returns job_id."""
            return await call("spawn_task", {"goal": goal})

        bound.append(spawn_task)
    if "task_status" in available:
        @function_tool(strict_mode=False)
        async def task_status(job_id: str) -> str:
            """Check a background task's status and results."""
            return await call("task_status", {"job_id": job_id})

        bound.append(task_status)
    return bound


def _retryable(exc: BaseException) -> bool:
    text = str(exc).lower()
    return "429" in text or "500" in text or "502" in text or "503" in text or "rate" in text or "overloaded" in text


def map_event(event: Any) -> dict | None:
    """SDK stream event -> our SSE event. None = skip. Never raises."""
    try:
        data = getattr(event, "data", None)
        if data is not None:
            delta = getattr(data, "delta", None)
            if isinstance(delta, str) and delta:
                return {"type": "token", "text": delta}
        item = getattr(event, "item", None)
        if item is not None:
            raw = getattr(item, "raw_item", None)
            name = None
            args: Any = {}
            if raw is not None:
                fn = getattr(raw, "function", None)
                name = getattr(raw, "name", None) or (getattr(fn, "name", None) if fn else None)
                raw_args = getattr(raw, "arguments", None) or (
                    getattr(fn, "arguments", None) if fn else None
                )
                if isinstance(raw_args, str) and raw_args:
                    try:
                        args = json.loads(raw_args)
                    except ValueError:
                        args = {"_raw": raw_args[:300]}
            item_type = str(getattr(item, "type", ""))
            if name and ("tool_call" in item_type or "function" in item_type or True):
                summary = next(
                    (str(v)[:120] for k, v in (args.items() if isinstance(args, dict) else []) if k in ("query", "url", "goal", "job_id", "question")),
                    name,
                ) if isinstance(args, dict) else name
                return {"type": "tool", "name": name, "status": f"{name}: {summary}"}
    except Exception as exc:  # noqa: BLE001 - mapping must not break streams
        log.warning("unmapped stream event %r: %s", type(event).__name__, exc)
    return None


async def run_agent_streamed(agent: Agent, history: list, models: list, max_turns: int = 10):
    """Yield our SSE events. Falls back across models only before first output."""
    last: Exception | None = None
    for model_id, model in models:
        agent.model = model
        yielded_any = False
        try:
            result = Runner.run_streamed(agent, history, max_turns=max_turns)
            async for event in result.stream_events():
                mapped = map_event(event)
                if mapped is not None:
                    yielded_any = True
                    yield mapped
            final = result.final_output
            used = getattr(getattr(result, "context_wrapper", None), "usage", None)
            yield {
                "type": "done",
                "reply": final if isinstance(final, str) else "",
                "model": model_id,
                "prompt_tokens": int(getattr(used, "input_tokens", 0) or 0),
                "completion_tokens": int(getattr(used, "output_tokens", 0) or 0),
            }
            return
        except Exception as exc:
            last = exc
            # Fall back silently only before first output; mid-stream
            # failures surface honestly instead of duplicating content.
            if not yielded_any and _retryable(exc):
                log.warning("model %s failed, trying fallback: %s", model_id, str(exc)[:150])
                continue
            raise
    raise RuntimeError(f"all models exhausted: {last}")
