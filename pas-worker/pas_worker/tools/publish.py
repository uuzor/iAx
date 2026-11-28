"""Publish tools: report writing, PDF render, store upload, notify. Task-only."""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
import re
from pathlib import Path
from typing import Any

from pas_common.keys import manifest_key, report_key
from pas_common.manifest import ManifestEntry, build_manifest
from pas_common.prompts import render_prompt
from pas_worker.store import Store, utcnow
from pas_worker.storage_s3 import put_verified
from pas_worker.tools import Runtime, tool

_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_BOLD = re.compile(r"\*\*(.+?)\*\*")

_CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".md": "text/markdown",
    ".json": "application/json",
    ".png": "image/png",
}


def _inline(text: str) -> str:
    text = html.escape(text, quote=False)
    text = _LINK.sub(r"\1 (\2)", text)
    return _BOLD.sub(r"<b>\1</b>", text)


def build_pdf(md_text: str, pdf_path: str | Path) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    story: list[Any] = []
    table_rows: list[list[str]] = []

    def flush_table() -> None:
        if not table_rows:
            return
        table = Table(table_rows, repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        story.extend([table, Spacer(1, 8)])
        table_rows.clear()

    for line in md_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|"):
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if all(set(c) <= set("-: ") for c in cells):
                continue
            table_rows.append([_inline(c) for c in cells])
            continue
        flush_table()
        if stripped.startswith("### "):
            story.append(Paragraph(_inline(stripped[4:]), styles["Heading3"]))
        elif stripped.startswith("## "):
            story.append(Paragraph(_inline(stripped[3:]), styles["Heading2"]))
        elif stripped.startswith("# "):
            story.append(Paragraph(_inline(stripped[2:]), styles["Heading1"]))
        elif stripped.startswith(("- ", "* ")):
            story.append(Paragraph(_inline(stripped[2:]), styles["Normal"], bulletText="•"))
        elif stripped:
            story.append(Paragraph(_inline(stripped), styles["Normal"]))
        else:
            story.append(Spacer(1, 6))
    flush_table()
    SimpleDocTemplate(str(pdf_path), pagesize=A4).build(story)


def artifact_id(s3_key: str) -> str:
    return "art-" + hashlib.sha256(s3_key.encode()).hexdigest()[:16]


@tool(
    "write_report",
    "Synthesize verified records into the Markdown report.",
    {},
    needs_job=True,
)
async def write_report(rt: Runtime, args: dict) -> dict:
    assert rt.job_id
    records = rt.store.list_records(rt.job_id)
    verified = [r for r in records if r["status"] == "verified"]
    flagged = [r for r in records if r["status"] == "flagged"]
    prompt = render_prompt(
        "synthesize",
        records_json=json.dumps(verified, default=str),
        flagged_json=json.dumps(flagged, default=str),
    )
    result = await rt.clients.chat(
        [{"role": "user", "content": prompt}], max_tokens=3500
    )
    if rt.usage is not None:
        rt.usage.add_chat(result.model, result.prompt_tokens, result.completion_tokens)

    def writes(cur: Any) -> None:
        Store.save_state(cur, rt.job_id, "report_md", result.text)

    rt.store.commit(rt.job_id, writes)
    rt.store.set_stage(rt.job_id, "synthesize")
    return {"verified": len(verified), "flagged": len(flagged), "chars": len(result.text)}


@tool(
    "render_files",
    "Render report.pdf, report.md, records.json to the work dir.",
    {},
    needs_job=True,
)
async def render_files(rt: Runtime, args: dict) -> dict:
    assert rt.job_id
    markdown = rt.store.get_state(rt.job_id, "report_md")
    if not markdown:
        return {"error": "no report; call write_report first"}
    records = rt.store.list_records(rt.job_id)
    outdir = Path(rt.workdir) / rt.job_id

    def build() -> list[str]:
        outdir.mkdir(parents=True, exist_ok=True)
        (outdir / "report.md").write_text(markdown)
        (outdir / "records.json").write_text(json.dumps(records, default=str, indent=1))
        build_pdf(markdown, outdir / "report.pdf")
        return [str(outdir / n) for n in ("report.pdf", "report.md", "records.json")]

    files = await asyncio.to_thread(build)

    def writes(cur: Any) -> None:
        Store.save_state(cur, rt.job_id, "local_files", json.dumps(files))

    rt.store.commit(rt.job_id, writes)
    rt.store.set_stage(rt.job_id, "render")
    return {"files": [Path(f).name for f in files]}


@tool(
    "publish_files",
    "Upload rendered files to the bucket with manifest.json last.",
    {},
    needs_job=True,
)
async def publish_files(rt: Runtime, args: dict) -> dict:
    assert rt.job_id
    if rt.object_store is None:
        return {"error": "no object store configured"}
    files = json.loads(rt.store.get_state(rt.job_id, "local_files") or "[]")
    if not files:
        return {"error": "no rendered files; call render_files first"}
    entries: list[ManifestEntry] = []
    for path in files:
        data = Path(path).read_bytes()
        key = report_key(rt.user_id, rt.job_id, Path(path).name)
        ctype = _CONTENT_TYPES.get(Path(path).suffix.lower(), "application/octet-stream")
        entry = await asyncio.to_thread(put_verified, rt.object_store, key, data, ctype)
        entries.append(entry)
        if rt.usage is not None:
            rt.usage.bytes_stored += entry.bytes
    manifest = build_manifest(rt.job_id, entries)
    manifest_bytes = json.dumps(manifest, indent=1).encode()
    manifest_entry = await asyncio.to_thread(
        put_verified, rt.object_store, manifest_key(rt.user_id, rt.job_id),
        manifest_bytes, "application/json",
    )
    now = utcnow()

    def writes(cur: Any) -> None:
        for entry in [*entries, manifest_entry]:
            Store.upsert_artifact(
                cur,
                {
                    "id": artifact_id(entry.path),
                    "job_id": rt.job_id,
                    "s3_key": entry.path,
                    "kind": Path(entry.path).suffix.lstrip("."),
                    "sha256": entry.sha256,
                    "bytes": entry.bytes,
                    "created_at": now,
                },
            )

    rt.store.commit(rt.job_id, writes)
    rt.store.set_stage(rt.job_id, "persist")
    return {"artifacts": [e.path for e in entries]}


@tool("notify", "Post a short message to the user's Slack channel.", {"text": "string (required)"}, needs_job=True)
async def notify(rt: Runtime, args: dict) -> dict:
    assert rt.job_id
    import os

    channel = os.environ.get("PAS_SLACK_CHANNEL", "")
    if not channel:
        return {"skipped": "no Slack channel configured"}
    existing = rt.store.get_notification(rt.job_id, "slack")
    if existing and existing["status"] == "sent":
        return {"duplicate": True}
    rt.store.enqueue_notification(f"notif-{rt.job_id}-slack", rt.job_id, "slack")
    ts = await rt.clients.slack_post(channel, args.get("text", "")[:2000])
    rt.store.mark_notification_sent(rt.job_id, "slack", ts)
    if rt.usage is not None:
        rt.usage.slack_posts += 1
    return {"sent": True}
