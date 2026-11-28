"""Web tools: search + fetch. Persist sources/texts on task runs."""

from __future__ import annotations

import hashlib
import json
from typing import Any
from urllib.parse import urlparse

from pas_worker.store import Store, utcnow
from pas_worker.tools import Runtime, tool


def source_id(url: str) -> str:
    return "src-" + hashlib.sha256(url.strip().encode()).hexdigest()[:24]


@tool(
    "web_search",
    "Search the live web. Returns titles, URLs, highlights.",
    {"query": "string (required)", "objective": "string (required)"},
)
async def web_search(rt: Runtime, args: dict) -> dict:
    results = await rt.clients.exa_search(
        args.get("query", ""), args.get("objective", ""), num_results=5
    )
    if rt.usage is not None:
        rt.usage.exa_searches += 1
    items = []
    for r in results[:5]:
        url = r.get("url") or ""
        if not url:
            continue
        items.append(
            {
                "title": r.get("title", ""),
                "url": url,
                "highlights": (r.get("highlights") or [])[:3],
            }
        )
    if rt.job_id:
        now = utcnow()

        def writes(cur: Any) -> None:
            for item in items:
                Store.upsert_source(
                    cur,
                    {
                        "id": source_id(item["url"]),
                        "url": item["url"],
                        "accessed_at": now,
                        "sha256": hashlib.sha256(item["url"].encode()).hexdigest(),
                        "s3_key": None,
                        "domain": urlparse(item["url"]).hostname or "",
                        "is_primary": 0,
                    },
                )

        rt.store.commit(rt.job_id, writes)
        rt.store.set_stage(rt.job_id, "search")
    return {"results": items}


@tool(
    "fetch_page",
    "Fetch one page's full text (truncated to ~8000 chars).",
    {"url": "string (required)"},
)
async def fetch_page(rt: Runtime, args: dict) -> dict:
    url = args.get("url", "")
    got = await rt.clients.exa_contents([url])
    if rt.usage is not None:
        rt.usage.exa_contents += 1
    text = (got[0].get("text", "") if got else "").strip()[:8000]
    if rt.job_id and len(text) >= 50:
        sid = source_id(url)
        if rt.usage is not None:
            rt.usage.pages_fetched += 1
        # Read BEFORE commit: the store lock is not reentrant.
        row = rt.store.get_source(sid) or {}

        def writes(cur: Any) -> None:
            Store.upsert_source(
                cur,
                {
                    "id": sid,
                    "url": url,
                    "accessed_at": row.get("accessed_at") or utcnow(),
                    "sha256": hashlib.sha256(text.encode()).hexdigest(),
                    "s3_key": row.get("s3_key"),
                    "domain": row.get("domain") or urlparse(url).hostname or "",
                    "is_primary": row.get("is_primary", 0),
                },
            )
            Store.save_state(cur, rt.job_id, f"src_text:{sid}", text)

        rt.store.commit(rt.job_id, writes)
        rt.store.set_stage(rt.job_id, "fetch")
    return {"url": url, "text": text}
