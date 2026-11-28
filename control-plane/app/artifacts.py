"""Artifact download links (stub). Decision pending (v1 §2.5):

- presigned URL if the S3 connector supports it, else
- proxy URL: check session + ownership, stream object from the bucket.
"""

from __future__ import annotations


async def download_link(user_id: str, job_id: str, filename: str) -> str:
    raise NotImplementedError("presigned-vs-proxy probe pending (v1 §2.5)")
