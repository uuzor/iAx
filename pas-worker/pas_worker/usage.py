"""Per-job usage counters. Lives in ctx["usage"]; stages mutate it.

Serialized into job_state ("usage" key) when the job ends so the control
plane can pull it per job without any inbound networking to the laptop.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class Usage:
    llm_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    models: dict[str, int] = field(default_factory=dict)
    exa_searches: int = 0
    exa_contents: int = 0
    pages_fetched: int = 0
    records_extracted: int = 0
    records_verified: int = 0
    bytes_stored: int = 0
    slack_posts: int = 0

    def add_chat(self, model: str, prompt_tokens: int, completion_tokens: int) -> None:
        self.llm_calls += 1
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens
        self.models[model] = self.models.get(model, 0) + 1

    def to_dict(self) -> dict:
        return asdict(self)
