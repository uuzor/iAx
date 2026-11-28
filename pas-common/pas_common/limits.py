"""Per-job caps in one place. Env-overridable with PAS_ prefix."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class JobLimits:
    max_searches: int = 10
    max_pages: int = 30
    max_fetch_concurrency: int = 8
    max_llm_concurrency: int = 4
    max_concurrent_jobs: int = 1  # v0; raise in phase 1
    queue_depth: int = 4
    stage_timeout_s: int = 600
    gateway_retries: int = 2

    @classmethod
    def from_env(cls) -> "JobLimits":
        return cls(
            max_searches=_env_int("PAS_MAX_SEARCHES", 10),
            max_pages=_env_int("PAS_MAX_PAGES", 30),
            max_fetch_concurrency=_env_int("PAS_MAX_FETCH_CONCURRENCY", 8),
            max_llm_concurrency=_env_int("PAS_MAX_LLM_CONCURRENCY", 4),
            max_concurrent_jobs=_env_int("PAS_MAX_CONCURRENT_JOBS", 1),
            queue_depth=_env_int("PAS_QUEUE_DEPTH", 4),
            stage_timeout_s=_env_int("PAS_STAGE_TIMEOUT_S", 600),
            gateway_retries=_env_int("PAS_GATEWAY_RETRIES", 2),
        )
