"""Sprites gateway URL builder. Identity comes from the Sprite; no auth headers.

Per-connector path allowlists encode the v0.1 §3 endpoint restrictions so a
prompt-injected URL can never reach an admin path through our client.
"""

from __future__ import annotations

import re

GATEWAY_BASE = "https://api.sprites.dev/v1/gateway"

_SAFE_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

# provider -> allowed upstream paths (relative to the connection root).
# Verified live against api.sprites.dev usage snippets where marked LIVE.
ALLOWED_PATHS: dict[str, tuple[str, ...]] = {
    "exa": ("search", "contents"),
    "tavily": ("search", "extract"),
    "firecrawl": ("v2/scrape",),
    "ollama": ("api/chat", "api/tags", "v1/chat/completions"),  # LIVE 2026-11-28
    "openrouter": ("v1/chat/completions", "v1/models"),  # LIVE 2026-11-28
    "pinecone": ("query", "vectors/upsert"),
    "typesafeai": ("v1/systemone",),
    "apify": ("v2/acts",),  # named actor runs only; checked by caller
    "slack_bot": ("chat.postMessage",),  # LIVE 2026-11-28: no /api prefix
    "pushover": ("1/messages.json",),
    "resend": ("emails",),
    "s3": (),  # object keys are dynamic; callers use keys.py, never raw paths
    "custom_api": (),  # same: dynamic paths, traversal-guarded below
}


def check_path(provider: str, path: str) -> str:
    """Return normalized path or raise if outside the provider allowlist."""
    clean = path.strip("/ ")
    prefixes = ALLOWED_PATHS.get(provider)
    if prefixes is None:
        raise ValueError(f"unknown provider: {provider!r}")
    if provider in ("s3", "custom_api"):
        if not clean or ".." in clean:
            raise ValueError(f"unsafe {provider} path: {path!r}")
        return clean
    for prefix in prefixes:
        base = prefix.strip("/")
        if clean == base or clean.startswith(base + "/"):
            return clean
    raise ValueError(f"path {path!r} not allowed for {provider}")


def connector_url(provider: str, connection_id: str, path: str = "") -> str:
    """Build a gateway URL. Never attaches credentials."""
    if not _SAFE_SEGMENT.match(provider):
        raise ValueError(f"unsafe provider: {provider!r}")
    if not _SAFE_SEGMENT.match(connection_id):
        raise ValueError(f"unsafe connection_id: {connection_id!r}")
    if path:
        clean = check_path(provider, path)
        return f"{GATEWAY_BASE}/{provider}/{connection_id}/{clean}"
    return f"{GATEWAY_BASE}/{provider}/{connection_id}"
