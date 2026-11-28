"""manifest.json builder. The manifest is the completion marker: a report folder
without manifest.json is incomplete and safe to re-run (architecture.md)."""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class ManifestEntry:
    path: str  # S3 key
    sha256: str
    bytes: int


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_manifest(
    job_id: str,
    entries: list[ManifestEntry],
    created_at: datetime | None = None,
) -> dict:
    if not entries:
        raise ValueError("manifest needs at least one entry")
    ts = (created_at or datetime.now(timezone.utc)).isoformat()
    return {
        "job_id": job_id,
        "created_at": ts,
        "files": [asdict(e) for e in entries],
    }


def manifest_is_complete(manifest: dict | None) -> bool:
    return bool(
        manifest
        and isinstance(manifest.get("files"), list)
        and len(manifest["files"]) > 0
    )
