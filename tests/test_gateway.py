import pytest

from pas_common import gateway


def test_url_shape_has_no_auth():
    url = gateway.connector_url("exa", "conn123", "search")
    assert url == "https://api.sprites.dev/v1/gateway/exa/conn123/search"
    assert "token" not in url and "key" not in url


def test_live_openrouter_paths():
    url = gateway.connector_url("openrouter", "c", "v1/chat/completions")
    assert url.endswith("/gateway/openrouter/c/v1/chat/completions")
    assert gateway.connector_url("openrouter", "c", "/v1/models")
    with pytest.raises(ValueError):
        gateway.connector_url("openrouter", "c", "v1/files")


def test_slack_bot_live_path():
    url = gateway.connector_url("slack_bot", "c", "chat.postMessage")
    assert url.endswith("/gateway/slack_bot/c/chat.postMessage")
    with pytest.raises(ValueError):
        gateway.connector_url("slack_bot", "c", "channels.list")


def test_disallowed_path_rejected():
    with pytest.raises(ValueError):
        gateway.connector_url("exa", "conn123", "admin/users")
    with pytest.raises(ValueError):
        gateway.connector_url("slack_bot", "c", "api/chat.postMessage")


def test_unknown_provider_rejected():
    with pytest.raises(ValueError):
        gateway.connector_url("evil", "c", "x")


def test_s3_traversal_rejected():
    with pytest.raises(ValueError):
        gateway.connector_url("s3", "c", "../other-bucket/x")


def test_connection_root_allowed():
    assert gateway.connector_url("slack", "c").endswith("/gateway/slack/c")
