#!/usr/bin/env python3
"""Provision a user Sprite + connectors. Live since the 2026-11-28 probe.

Auth: SPRITE_TOKEN env (mint once via SpritesClient.create_token with your
fly macaroon + org slug). Never prints secrets.

Usage:
  SPRITE_TOKEN=... python scripts/provision_sprite.py --user demo --live \\
      --provision openrouter --api-key exa=$EXA_KEY --api-key ollama=$OLLAMA_KEY
  python scripts/provision_sprite.py --user demo --dry-run
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pas-common"))

from pas_common.gateway import ALLOWED_PATHS  # noqa: E402

API = "https://api.sprites.dev"


def policy_for(label: str, provider: str) -> dict:
    return {
        "sprite_labels": [label],
        "allowed_endpoints": ["/" + p.strip("/") for p in ALLOWED_PATHS[provider]],
    }


def plan(user: str) -> list[str]:
    label = f"user-{user}"
    return [
        f"ensure Sprite u-{user}-main with label {label}",
        "ensure managed connectors (provisioned, may need credit top-up)",
        "ensure BYOK connectors with label policy + endpoint allowlist",
        "sprite identity is the only credential inside the Sprite",
    ]


def live(
    user: str, provisions: list[str], api_keys: dict[str, str]
) -> int:
    import httpx
    from sprites import SpritesClient

    token = os.environ.get("SPRITE_TOKEN")
    if not token:
        print("SPRITE_TOKEN is not set", file=sys.stderr)
        return 2
    name, label = f"u-{user}-main", f"user-{user}"
    client = SpritesClient(token)
    try:
        sprite = client.create_sprite(name, labels=[label])
        print(f"sprite created: {sprite.name}")
    except Exception as exc:  # exists already
        print(f"sprite ensure: {str(exc)[:120]}")
        sprite = client.sprite(name)
    info = client.get_sprite(name)
    print(f"sprite url={info.url} status={info.status} labels={info.labels}")

    headers = {"Authorization": f"Bearer {token}"}
    existing = httpx.get(
        f"{API}/v1/oauth/connections", headers=headers, timeout=30
    ).json()
    have = {c["provider"]: c for c in existing.get("connections", [])}

    def set_policy(conn_id: str, provider: str) -> None:
        r = httpx.put(
            f"{API}/v1/oauth/connections/{conn_id}",
            headers=headers,
            json={"access_policy": policy_for(label, provider)},
            timeout=30,
        )
        r.raise_for_status()
        print(f"policy set: {provider} -> {label}")

    for provider in provisions:
        if provider in have:
            print(f"provisioned {provider} exists: {have[provider]['id']}")
            set_policy(have[provider]["id"], provider)
            continue
        r = httpx.post(
            f"{API}/v1/oauth/connections/provision",
            headers=headers,
            json={"provider": provider},
            timeout=30,
        )
        r.raise_for_status()
        conn_id = r.json()["connection"]["id"]
        print(f"provisioned {provider}: {conn_id} (check credits!)")
        set_policy(conn_id, provider)

    for provider, key in api_keys.items():
        if provider in have:
            print(f"BYOK {provider} exists: {have[provider]['id']}")
            set_policy(have[provider]["id"], provider)
            continue
        r = httpx.post(
            f"{API}/v1/oauth/connections/api_key",
            headers=headers,
            json={
                "provider": provider,
                "api_key": key,
                "access_policy": policy_for(label, provider),
            },
            timeout=30,
        )
        r.raise_for_status()
        print(f"BYOK {provider} created: {r.json()['connection']['id']}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user", required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--provision", action="append", default=[])
    parser.add_argument("--api-key", action="append", default=[],
                        help="PROVIDER=KEY, repeatable")
    args = parser.parse_args()

    for step in plan(args.user):
        print(f" - {step}")
    if args.dry_run and not args.live:
        return 0
    if not args.live:
        print("pass --live to execute (or --dry-run to preview)")
        return 2
    pairs = dict(a.split("=", 1) for a in args.api_key)
    return live(args.user, args.provision, pairs)


if __name__ == "__main__":
    raise SystemExit(main())
