"""Per-user provisioning: one labeled Sprite each, shared connectors.

Hackathon tenancy: connectors are ORG-shared (one Exa key, one Slack bot),
and each new user label is appended to their sprite_labels policy. Files
stay isolated by the pas/<user_id>/ key prefix. Phase 1 moves to per-user
connectors and bucket-scoped credentials without changing this interface.
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger("pas.provisioning")

API = "https://api.sprites.dev"

# Connector IDs shared across users (identifiers, not secrets).
SHARED_CONNS = (
    "PAS_CONN_OPENROUTER",
    "PAS_CONN_EXA",
    "PAS_CONN_SUPABASE",
    "PAS_CONN_SLACK_BOT",
)


def ensure_user_sprite(user_id: str) -> tuple[str, str]:
    """Create (or reuse) u-<id>-main with label user-<id>. Returns (name, url)."""
    from sprites import SpritesClient

    token = os.environ["SPRITE_TOKEN"]
    name, label = f"u-{user_id}-main", f"user-{user_id}"
    client = SpritesClient(token)
    try:
        sprite = client.create_sprite(name, labels=[label])
        log.info("sprite created: %s", sprite.name)
    except Exception as exc:
        log.info("sprite ensure %s: %s", name, str(exc)[:120])
    info = client.get_sprite(name)
    _extend_policies(token, label)
    return info.name, info.url


def _extend_policies(token: str, label: str) -> None:
    import httpx

    headers = {"Authorization": f"Bearer {token}"}
    for env_var in SHARED_CONNS:
        conn_id = os.environ.get(env_var)
        if not conn_id:
            continue
        r = httpx.get(
            f"{API}/v1/oauth/connections/{conn_id}", headers=headers, timeout=30
        )
        r.raise_for_status()
        policy = r.json().get("connection", {}).get("access_policy", {}) or {}
        labels = list(policy.get("sprite_labels", []) or [])
        if label in labels:
            continue
        labels.append(label)
        policy["sprite_labels"] = labels
        r = httpx.put(
            f"{API}/v1/oauth/connections/{conn_id}",
            headers=headers,
            json={"access_policy": policy},
            timeout=30,
        )
        r.raise_for_status()
        log.info("connector %s extended to %s", conn_id, label)
