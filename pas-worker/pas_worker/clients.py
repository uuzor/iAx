"""Gateway API clients. Async, retried, credential-free.

The gateway injects every credential from the connector; these clients send
none. Request shapes verified live 2026-11-28 (see architecture.md).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import re
from dataclasses import dataclass
from typing import Any

import httpx

from pas_common.gateway import connector_url
from pas_common.limits import JobLimits

log = logging.getLogger("pas.clients")

DEFAULT_MODEL = "google/gemma-4-26b-a4b-it:free"


class GatewayError(RuntimeError):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class ChatResult:
    text: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0


_FALLBACK_STATUSES = frozenset({429, 500, 502, 503, 504})


def parse_json_response(raw: str) -> Any:
    """Parse LLM JSON, tolerating fences, prose, and reasoning preamble."""
    text = raw.strip()
    if "```" in text:
        match = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
        if match:
            text = match.group(1).strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    # Last resort: first { ... last } (or [ ... last ]) blob.
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        start, end = text.find(open_ch), text.rfind(close_ch)
        if 0 <= start < end:
            try:
                return json.loads(text[start : end + 1])
            except ValueError:
                continue
    return json.loads(text)  # re-raise the original error


class GatewayClients:
    def __init__(
        self,
        *,
        llm_conn: str,
        llm_provider: str = "openrouter",
        llm_chat_path: str = "v1/chat/completions",
        exa_conn: str | None = None,
        slack_conn: str | None = None,
        model: str = DEFAULT_MODEL,
        fallbacks: tuple[str, ...] = (),
        limits: JobLimits | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.llm_conn = llm_conn
        self.llm_provider = llm_provider
        self.llm_chat_path = llm_chat_path
        self.exa_conn = exa_conn
        self.slack_conn = slack_conn
        self.model = model
        self.fallbacks = fallbacks
        self.limits = limits or JobLimits()
        self._client = client or httpx.AsyncClient(timeout=120)
        self._owned = client is None

    @classmethod
    def from_env(cls, limits: JobLimits | None = None) -> "GatewayClients":
        provider = os.environ.get("PAS_LLM_PROVIDER", "openrouter")
        if provider == "nvidia":
            return cls(
                llm_conn=os.environ["PAS_CONN_NVIDIA"],
                llm_provider="custom_api",
                llm_chat_path="chat/completions",
                exa_conn=os.environ.get("PAS_CONN_EXA"),
                slack_conn=os.environ.get("PAS_CONN_SLACK_BOT"),
                model=os.environ.get("PAS_NVIDIA_MODEL", "moonshotai/kimi-k3.1-pro"),
                fallbacks=tuple(
                    m.strip()
                    for m in os.environ.get("PAS_NVIDIA_FALLBACKS", "").split(",")
                    if m.strip()
                ),
                limits=limits,
            )
        return cls(
            llm_conn=os.environ["PAS_CONN_OPENROUTER"],
            exa_conn=os.environ.get("PAS_CONN_EXA"),
            slack_conn=os.environ.get("PAS_CONN_SLACK_BOT"),
            model=os.environ.get("PAS_OPENROUTER_MODEL", DEFAULT_MODEL),
            fallbacks=tuple(
                m.strip()
                for m in os.environ.get("PAS_OPENROUTER_FALLBACKS", "").split(",")
                if m.strip()
            ),
            limits=limits,
        )

    async def aclose(self) -> None:
        if self._owned:
            await self._client.aclose()

    async def _post(self, url: str, payload: dict, timeout: float | None = None) -> dict:
        last: GatewayError | None = None
        for attempt in range(self.limits.gateway_retries + 1):
            try:
                if timeout is not None:
                    r = await self._client.post(url, json=payload, timeout=timeout)
                else:
                    r = await self._client.post(url, json=payload)
                if r.status_code < 400:
                    return r.json()  # type: ignore[no-any-return]
                err = GatewayError(f"{r.status_code}: {r.text[:200]}", r.status_code)
                if r.status_code not in _FALLBACK_STATUSES:
                    raise err  # fatal 4xx: retrying is pointless
                last = err
            except GatewayError as exc:
                if exc.status not in _FALLBACK_STATUSES:
                    raise
                last = exc
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last = GatewayError(str(exc)[:200], None)
            base = 8.0 if last and last.status == 429 else 1.0
            delay = base * (2**attempt) + random.uniform(0, 0.5)
            log.warning("gateway retry %d after %.1fs: %r", attempt, delay, last)
            await asyncio.sleep(delay)
        status = last.status if last else None
        raise GatewayError(f"gateway gave up on {url}: {last}", status)

    async def chat(
        self,
        messages: list[dict[str, str]],
        max_tokens: int = 2000,
        json_mode: bool = False,
        model: str | None = None,
    ) -> ChatResult:
        """Chat with primary model, then fallbacks on capacity/credit errors."""
        url = connector_url(self.llm_provider, self.llm_conn, self.llm_chat_path)
        last: Exception | None = None
        for model in (model or self.model, *self.fallbacks):
            payload: dict[str, Any] = {
                "model": model,
                "messages": messages,
                "max_tokens": max_tokens,
            }
            if json_mode:
                payload["response_format"] = {"type": "json_object"}
            try:
                # Long generations need room: ~25 tok/s floor + 60s base.
                data = await self._post(url, payload, timeout=60.0 + max_tokens / 25.0)
                used = data.get("usage", {}) or {}
                msg = data["choices"][0]["message"]
                # Reasoning models may leave content null; their thinking
                # still carries the answer shape for blob extraction.
                text = msg.get("content") or msg.get("reasoning_content") or ""
                return ChatResult(
                    text=text,
                    model=data.get("model", model),
                    prompt_tokens=int(used.get("prompt_tokens", 0) or 0),
                    completion_tokens=int(used.get("completion_tokens", 0) or 0),
                )
            except GatewayError as exc:
                text = str(exc)
                if "credits_exhausted" in text or exc.status in _FALLBACK_STATUSES:
                    log.warning(
                        "model %s unusable, trying fallback: %s", model, text[:120]
                    )
                    last = exc
                    continue
                raise
        raise GatewayError(f"all chat models exhausted: {last}")

    async def exa_search(
        self, query: str, objective: str, num_results: int = 5
    ) -> list[dict[str, Any]]:
        if not self.exa_conn:
            raise GatewayError("no Exa connector configured")
        url = connector_url("exa", self.exa_conn, "search")
        data = await self._post(
            url,
            {
                "query": query,
                "type": "auto",
                "contents": {"highlights": True},
                "objective": objective,
                "numResults": min(num_results, self.limits.max_searches),
            },
        )
        return data.get("results", [])  # type: ignore[no-any-return]

    async def exa_contents(self, ids: list[str]) -> list[dict[str, Any]]:
        if not self.exa_conn:
            raise GatewayError("no Exa connector configured")
        url = connector_url("exa", self.exa_conn, "contents")
        data = await self._post(url, {"ids": ids, "text": True})
        return data.get("results", [])  # type: ignore[no-any-return]

    async def slack_post(self, channel: str, text: str) -> str:
        if not self.slack_conn:
            raise GatewayError("no Slack connector configured")
        url = connector_url("slack_bot", self.slack_conn, "chat.postMessage")
        data = await self._post(url, {"channel": channel, "text": text})
        if not data.get("ok", False):
            raise GatewayError(f"slack refused: {str(data)[:200]}")
        return str(data.get("ts", ""))
