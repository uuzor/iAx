"""Session auth (stub). Phase 1: real accounts + ownership checks.

Every route that serves user data must call verify_session and check the
returned user owns the requested job/artifact. Until then, routes are open
and the demo runs single-user.
"""

from __future__ import annotations


def verify_session(session_token: str) -> str:
    """Return user_id for a valid session. Raises until accounts land."""
    raise NotImplementedError("accounts land in Phase 1")
