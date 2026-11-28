"""Pipeline stage state machine. Single source of truth for both planes."""

from enum import Enum


class Stage(str, Enum):
    QUEUED = "queued"
    PLAN = "plan"
    SEARCH = "search"
    FETCH = "fetch"
    EXTRACT = "extract"
    VERIFY = "verify"
    SYNTHESIZE = "synthesize"
    RENDER = "render"
    PERSIST = "persist"
    NOTIFY = "notify"
    DONE = "done"
    FAILED = "failed"


ORDER: tuple[Stage, ...] = (
    Stage.QUEUED,
    Stage.PLAN,
    Stage.SEARCH,
    Stage.FETCH,
    Stage.EXTRACT,
    Stage.VERIFY,
    Stage.SYNTHESIZE,
    Stage.RENDER,
    Stage.PERSIST,
    Stage.NOTIFY,
    Stage.DONE,
)

# Forward-only, plus FAILED from any active stage and resume (FAILED -> stage).
ALLOWED_TRANSITIONS: dict[Stage, frozenset[Stage]] = {
    s: frozenset({nxt, Stage.FAILED})
    for s, nxt in zip(ORDER, ORDER[1:])
} | {
    Stage.DONE: frozenset(),
    Stage.FAILED: frozenset(ORDER[1:-1]),  # resume into any active stage
}


def can_transition(frm: Stage, to: Stage) -> bool:
    return to in ALLOWED_TRANSITIONS[frm]


def next_stage(stage: Stage) -> Stage | None:
    """Next forward stage, or None when DONE/FAILED."""
    try:
        i = ORDER.index(stage)
    except ValueError:
        return None
    return ORDER[i + 1] if i + 1 < len(ORDER) else None
