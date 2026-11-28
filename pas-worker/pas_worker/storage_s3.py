"""S3 adapter behind a narrow interface. Only this file changes when the
S3 gateway probe (v1 §13) lands: how Python calls S3 through the signing
gateway, and whether presigned URLs are supported.
"""

from __future__ import annotations

from typing import Protocol

import httpx

from pas_common.gateway import GATEWAY_BASE
from pas_common.manifest import ManifestEntry, sha256_bytes


class S3Store(Protocol):
    def put(self, key: str, data: bytes, content_type: str) -> None: ...
    def get(self, key: str) -> bytes: ...
    def exists(self, key: str) -> bool: ...


class MemoryS3Store:
    """Dict-backed store for tests and laptop dev."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self.objects[key] = bytes(data)

    def get(self, key: str) -> bytes:
        return self.objects[key]

    def exists(self, key: str) -> bool:
        return key in self.objects


class GatewayS3Store:
    """Connector-backed store. Implemented after the gateway probe."""

    def __init__(self, connection_id: str) -> None:
        self.connection_id = connection_id

    def put(self, key: str, data: bytes, content_type: str) -> None:
        raise NotImplementedError("S3 gateway probe pending (v1 §13)")

    def get(self, key: str) -> bytes:
        raise NotImplementedError("S3 gateway probe pending (v1 §13)")

    def exists(self, key: str) -> bool:
        raise NotImplementedError("S3 gateway probe pending (v1 §13)")


class SupabaseStore:
    """Supabase Storage REST behind a custom_api gateway connector.

    Proven live 2026-11-28. The gateway injects the apikey header; the
    Sprite sends no credential. Gateway request limit is 8 MB.
    """

    def __init__(
        self,
        connection_id: str,
        bucket: str,
        client: httpx.Client | None = None,
    ) -> None:
        self.connection_id = connection_id
        self.bucket = bucket
        self._client = client or httpx.Client(timeout=60)
        self._gw = f"{GATEWAY_BASE}/custom_api/{connection_id}"
        self._root = f"{self._gw}/object"

    def put(self, key: str, data: bytes, content_type: str) -> None:
        r = self._client.post(
            f"{self._root}/{self.bucket}/{key}",
            content=data,
            headers={"Content-Type": content_type, "x-upsert": "true"},
        )
        r.raise_for_status()

    def get(self, key: str) -> bytes:
        r = self._client.get(f"{self._root}/{self.bucket}/{key}")
        r.raise_for_status()
        return r.content

    def exists(self, key: str) -> bool:
        r = self._client.head(f"{self._root}/{self.bucket}/{key}")
        return r.status_code == 200

    def sign(self, key: str, expires_in: int = 604800) -> str:
        """Time-limited download URL (v1 §2.5 presigned option)."""
        r = self._client.post(
            f"{self._gw}/object/sign/{self.bucket}/{key}",
            json={"expiresIn": expires_in},
        )
        r.raise_for_status()
        return r.json()["signedURL"]  # type: ignore[no-any-return]


def put_verified(
    store: S3Store, key: str, data: bytes, content_type: str
) -> ManifestEntry:
    """PUT then GET-and-hash-verify. Raises on mismatch."""
    store.put(key, data, content_type)
    roundtrip = store.get(key)
    digest = sha256_bytes(roundtrip)
    if digest != sha256_bytes(data):
        raise ValueError(f"S3 roundtrip mismatch for {key}")
    return ManifestEntry(path=key, sha256=digest, bytes=len(data))
