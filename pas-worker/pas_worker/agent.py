"""Agent entry points on the SDK harness: chat sessions + background tasks."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from agents import Agent

from pas_worker.harness import bind_tools, model_chain, override_head, run_agent_streamed
from pas_worker.store import Store
from pas_worker.tools import Runtime

import pas_worker.tools.publish  # noqa: F401 - register tools
import pas_worker.tools.research  # noqa: F401
import pas_worker.tools.tasks  # noqa: F401
import pas_worker.tools.web  # noqa: F401

CHAT_INSTRUCTIONS = """You are {name}, a personal assistant in a chat app.
Answer directly when you know the answer or one quick search settles it.
Call spawn_task ONLY for deep multi-source goals that deserve a background
run with verified results (takes minutes; tell the user it started and give
the job id, then stop — they will ask for updates).
Never invent facts, links, deadlines, or amounts. If unsure, search.
"""

TASK_INSTRUCTIONS = """You are an autonomous research agent. There is no user
in the loop; do not ask questions. Work this checklist in order, moving on
even with partial results — a thin published report beats an abandoned run:

1. web_search 2-4 queries on the goal (vary phrasing; stop at 4).
2. fetch_page the 4-8 most promising official/primary URLs.
3. extract_records for each fetched page.
4. verify_records exactly once.
5. write_report, then render_files, then publish_files.
6. notify with a 3-line summary (verified count + file names).

HARD RULES:
- You are NOT done until publish_files has SUCCEEDED. Never write your
  final message before that. Status updates are not final messages.
- If a tool errors, retry once differently, then continue the checklist.
- If verify yields zero verified records, still write/publish the report
  with the flagged section — the user decides, not you.
- Final message format: what was produced, verified/flagged counts, and
  the exact published file names.
- After notify succeeds, STOP calling tools and write the final message
  immediately. No more searches after publishing.
"""


@dataclass
class Bot:
    id: str = "default"
    name: str = "PAS"
    instructions: str = ""
    allowlist: list[str] = field(default_factory=list)  # [] = all tools
    model: str = ""  # "" = provider default


def load_bot(store: Store, bot_id: str) -> Bot:
    if not bot_id or bot_id == "default":
        return Bot()
    row = store.get_bot(bot_id)
    if not row:
        return Bot()
    try:
        allowlist = json.loads(row.get("tools_json") or "[]")
    except ValueError:
        allowlist = []
    return Bot(
        id=row["id"],
        name=row.get("name") or bot_id,
        instructions=row.get("instructions") or "",
        allowlist=allowlist,
        model=row.get("model") or "",
    )


def _chat_history(store: Store, conv_id: str) -> list[dict[str, str]]:
    messages = []
    for m in store.list_messages(conv_id):
        if m["role"] == "tool":
            messages.append({"role": "user", "content": f"[tool {m['tool_name']} result] {m['content']}"})
        else:
            messages.append({"role": m["role"], "content": m["content"]})
    return messages


def _build(rt: Runtime, bot: Bot, base_instructions: str) -> tuple[Agent, list]:
    instructions = base_instructions
    if bot.instructions:
        instructions += f"\nBot instructions (always follow):\n{bot.instructions}\n"
    tools = bind_tools(rt, bot.allowlist or None)
    chain = model_chain()
    if bot.model:
        chain = override_head(chain, bot.model)
    agent = Agent(name=bot.name, instructions=instructions, model=chain[0][1], tools=tools)
    return agent, chain


async def run_chat(
    rt: Runtime, bot: Bot, conv_id: str, content: str
) -> AsyncIterator[dict]:
    """Chat turn with history persistence. Yields token | tool | done | error."""
    rt.store.add_message(conv_id, "user", content)
    agent, chain = _build(rt, bot, CHAT_INSTRUCTIONS.format(name=bot.name))
    history = _chat_history(rt.store, conv_id)
    try:
        async for event in run_agent_streamed(agent, history, chain):
            if event["type"] == "tool":
                rt.store.add_message(conv_id, "assistant", event["status"])
            elif event["type"] == "done":
                rt.store.add_message(conv_id, "assistant", event["reply"])
                if rt.usage is not None:
                    rt.usage.add_chat(
                        event.get("model", ""), event.get("prompt_tokens", 0), event.get("completion_tokens", 0)
                    )
            yield event
    except Exception as exc:
        yield {"type": "error", "message": f"model error: {exc}"}


TASK_ROUNDS = 3


async def run_task(rt: Runtime, job_id: str, goal: str, max_rounds: int = TASK_ROUNDS) -> str:
    """Background agent run with a finish gate: returns only after publish.

    Persists activity to task_events. Raises RuntimeError when rounds run
    out with nothing published, so the job is marked failed honestly.
    """
    bot = Bot(id="task", name="researcher")
    agent, chain = _build(rt, bot, TASK_INSTRUCTIONS)
    history = [{"role": "user", "content": f"Goal: {goal}"}]
    last_error = ""
    for _ in range(max(1, max_rounds)):
        finished = False
        try:
            async for event in run_agent_streamed(agent, history, chain, max_turns=25):
                kind = {"token": "message", "tool": "tool", "done": "message", "error": "message"}.get(
                    event["type"], "message"
                )
                if event["type"] == "token":
                    continue
                rt.store.add_task_event(job_id, kind, json.dumps(event)[:4000])
                if event["type"] == "done":
                    if rt.usage is not None:
                        rt.usage.add_chat(
                            event.get("model", ""), event.get("prompt_tokens", 0), event.get("completion_tokens", 0)
                        )
                    history.append({"role": "assistant", "content": event["reply"]})
                    if rt.store.list_artifacts(job_id):
                        return event["reply"]
                    history.append(
                        {
                            "role": "user",
                            "content": "NOT DONE: nothing is published yet. Continue the checklist now: "
                            "verify_records, then write_report, render_files, publish_files. "
                            "Do not write a final message until publish_files succeeds.",
                        }
                    )
                    finished = True
                    break
                elif event["type"] == "error":
                    last_error = event["message"]
                    finished = True
                    break
        except Exception as exc:
            last_error = f"model error: {exc}"
            rt.store.add_task_event(job_id, "message", json.dumps({"type": "error", "message": last_error[:500]}))
            finished = True
        if finished:
            history.append({"role": "user", "content": f"Continuing after: {last_error or 'unpublished finish'}. Keep going."})
    raise RuntimeError(last_error or "agent finished without publishing")


def new_chat_id() -> str:
    import uuid

    return f"chat-{uuid.uuid4().hex[:10]}"


def new_bot_id() -> str:
    import uuid

    return f"bot-{uuid.uuid4().hex[:8]}"
