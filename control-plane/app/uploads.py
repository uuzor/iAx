"""Upload intake (stub). Flow per v1 §2.6:

1. User uploads file here.
2. Control plane writes documents/<doc_id>/original.<ext> via the connector.
3. Control plane queues an extraction job on the user's Sprite.
"""

from __future__ import annotations


async def intake_upload(
    user_id: str, filename: str, data: bytes
) -> dict[str, str]:
    raise NotImplementedError("upload intake lands after the S3 probe")
