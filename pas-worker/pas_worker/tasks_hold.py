"""Tasks API hold: keeps the Sprite awake during a job.

No-op (with a warning) when the Sprite socket is absent, so the worker
still runs on a laptop for dev. Heartbeat runs on its own thread so a
stuck stage can never starve it.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import threading

log = logging.getLogger("pas.tasks_hold")

SOCK = "/.sprite/api.sock"


def _api(method: str, path: str, body: dict | None = None) -> None:
    payload = json.dumps(body).encode() if body is not None else b""
    req = (
        f"{method} {path} HTTP/1.1\r\nHost: sprite\r\n"
        f"Content-Type: application/json\r\nContent-Length: {len(payload)}\r\n"
        f"Connection: close\r\n\r\n"
    ).encode() + payload
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(10)
        sock.connect(SOCK)
        sock.sendall(req)
        sock.recv(4096)


class Hold:
    def __init__(self, job_id: str, interval: int = 60) -> None:
        self.name = f"job-{job_id}"
        self._stop = threading.Event()
        self._live = os.path.exists(SOCK)
        if not self._live:
            log.warning("no Sprite socket; hold %s is a no-op", self.name)
            return
        _api("POST", "/v1/tasks", {"name": self.name, "expire": "5m"})
        self._thread = threading.Thread(
            target=self._beat, args=(interval,), daemon=True
        )
        self._thread.start()

    def _beat(self, interval: int) -> None:
        while not self._stop.wait(interval):
            try:
                _api("PUT", f"/v1/tasks/{self.name}", {"expire": "5m"})
            except OSError:
                log.exception("heartbeat failed for %s", self.name)

    def close(self) -> None:
        self._stop.set()
        if self._live:
            try:
                _api("DELETE", f"/v1/tasks/{self.name}")
            except OSError:
                log.exception("hold release failed for %s", self.name)

    def __enter__(self) -> "Hold":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def hold(job_id: str, interval: int = 60) -> Hold:
    return Hold(job_id, interval)
