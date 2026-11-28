"""Scheduler service: daily profile runs via the same POST /jobs intake.

Runs as its own `sprite-env` service (no --http-port). Stdlib only so it
stays tiny and dependency-free.
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.request

log = logging.getLogger("pas.scheduler")

WORKER_URL = os.environ.get("PAS_WORKER_URL", "http://localhost:8080")
PROFILE_PATH = os.environ.get(
    "PAS_PROFILE", "/home/sprite/pas/profile.json"
)
INTERVAL_S = int(os.environ.get("PAS_SCHEDULE_INTERVAL_S", "86400"))


def submit(question: str, profile: dict) -> str:
    body = json.dumps(
        {"question": question, "kind": "research", "profile": profile}
    ).encode()
    req = urllib.request.Request(
        f"{WORKER_URL}/jobs",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)["job_id"]  # type: ignore[no-any-return]


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    while True:
        try:
            with open(PROFILE_PATH) as fh:
                profile = json.load(fh)
            question = profile.get(
                "daily_question", "Research new items for my profile."
            )
            job_id = submit(question, profile)
            log.info("scheduled job %s", job_id)
        except Exception:
            log.exception("scheduler iteration failed")
        time.sleep(INTERVAL_S)


if __name__ == "__main__":
    main()
