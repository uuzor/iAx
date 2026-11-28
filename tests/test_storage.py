import httpx
import pytest

from pas_common import prompts
from pas_worker.storage_s3 import (
    GatewayS3Store,
    MemoryS3Store,
    SupabaseStore,
    put_verified,
)


def test_prompts_load_and_render():
    for name in ("plan", "extract", "synthesize"):
        assert len(prompts.load_prompt(name)) > 50
    rendered = prompts.render_prompt("plan", question="q?", profile="{}")
    assert "q?" in rendered
    with pytest.raises(ValueError):
        prompts.load_prompt("nope")


def test_put_verified_roundtrip():
    store = MemoryS3Store()
    entry = put_verified(store, "pas/u/reports/j/report.pdf", b"%PDF", "pdf")
    assert entry.bytes == 4
    assert store.exists("pas/u/reports/j/report.pdf")


def test_gateway_store_blocked_until_probe():
    store = GatewayS3Store("conn-1")
    with pytest.raises(NotImplementedError):
        store.put("k", b"v", "bin")


def test_supabase_store_roundtrip():
    objects: dict[str, bytes] = {}
    seen_headers: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(dict(request.headers))
        key = request.url.path.split("/object/pas-reports/", 1)[1]
        if request.method == "POST":
            objects[key] = request.content
            return httpx.Response(200, json={"Key": key})
        if request.method == "GET":
            return httpx.Response(200, content=objects[key])
        if request.method == "HEAD":
            return httpx.Response(200 if key in objects else 404)
        return httpx.Response(405)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    store = SupabaseStore("conn-1", "pas-reports", client=client)
    assert not store.exists("a/b.txt")
    entry = put_verified(store, "a/b.txt", b"hello", "text/plain")
    assert entry.bytes == 5
    assert store.get("a/b.txt") == b"hello"
    assert store.exists("a/b.txt")
    # The gateway injects credentials: the Sprite must send none.
    for headers in seen_headers:
        lowered = {k.lower() for k in headers}
        assert "authorization" not in lowered
        assert "apikey" not in lowered
        assert "x-api-key" not in lowered
