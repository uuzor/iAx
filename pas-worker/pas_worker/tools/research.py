"""Research tools: extract structured records, verify them. Task-only."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from pydantic import ValidationError

from pas_common.prompts import render_prompt
from pas_common.schemas import ExtractedRecord
from pas_worker.clients import parse_json_response
from pas_worker.store import Store
from pas_worker.tools import Runtime, tool
from pas_worker.tools.web import source_id
from pas_worker.verify_rules import decide_record, record_id

MAX_SOURCE_CHARS = 12000


@tool(
    "extract_records",
    "Extract scholarship/grant records from a fetched page. Needs fetch_page first.",
    {"url": "string (required)"},
    needs_job=True,
)
async def extract_records(rt: Runtime, args: dict) -> dict:
    assert rt.job_id
    url = args.get("url", "")
    sid = source_id(url)
    text = rt.store.get_state(rt.job_id, f"src_text:{sid}") or ""
    if not text:
        return {"error": "no fetched text for url; call fetch_page first"}
    prompt = render_prompt("extract", source_text=text[:MAX_SOURCE_CHARS])
    result = await rt.clients.chat(
        [{"role": "user", "content": prompt}], max_tokens=3000
    )
    if rt.usage is not None:
        rt.usage.add_chat(result.model, result.prompt_tokens, result.completion_tokens)
    try:
        data = parse_json_response(result.text)
    except ValueError:
        return {"error": "model returned bad JSON", "raw": result.text[:300]}
    items = data if isinstance(data, list) else [data]
    kept = []
    for item in items:
        try:
            kept.append(ExtractedRecord.model_validate(item))
        except ValidationError:
            continue
    if rt.usage is not None:
        rt.usage.records_extracted += len(kept)

    def writes(cur: Any) -> None:
        for rec in kept:
            Store.upsert_record(
                cur,
                {
                    "id": record_id(url, rec.title),
                    "job_id": rt.job_id,
                    "kind": "resource",
                    "title": rec.title,
                    "sponsor": rec.sponsor,
                    "deadline": rec.deadline,
                    "eligibility_json": json.dumps(rec.eligibility),
                    "amount": rec.amount,
                    "source_id": sid,
                    "quote": rec.quote,
                    "status": "flagged",
                    "eligibility_decision": "unknown",
                    "eligibility_confidence": None,
                    "flag_reason": "awaiting verify",
                },
            )

    rt.store.commit(rt.job_id, writes)
    rt.store.set_stage(rt.job_id, "extract")
    return {"records": len(kept), "titles": [r.title for r in kept]}


@tool(
    "verify_records",
    "Verify all staged records against quoted source text. Returns counts.",
    {},
    needs_job=True,
)
async def verify_records(rt: Runtime, args: dict) -> dict:
    assert rt.job_id
    records = rt.store.list_records(rt.job_id)
    if not records:
        return {"error": "no staged records; call extract_records first"}
    job_date = date.today()
    texts = {
        rec["source_id"]: rt.store.get_state(rt.job_id, f"src_text:{rec['source_id']}") or ""
        for rec in records
    }
    verdicts = [
        (rec, *decide_record(rec["quote"], texts[rec["source_id"]], rec["deadline"], job_date))
        for rec in records
    ]

    def writes(cur: Any) -> None:
        for rec, status, reason in verdicts:
            Store.upsert_record(cur, {**rec, "status": status.value, "flag_reason": reason})

    rt.store.commit(rt.job_id, writes)
    rt.store.set_stage(rt.job_id, "verify")
    counts = {"verified": 0, "flagged": 0, "dropped": 0}
    for _, status, _ in verdicts:
        counts[status.value] += 1
    if rt.usage is not None:
        rt.usage.records_verified += counts["verified"]
    return counts
