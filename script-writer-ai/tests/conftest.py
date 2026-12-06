"""Keep the test suite away from real settings, real files and real services.

The app reads a local .env file and saves reviews to a real file, so without this a developer's webhook,
keys and saved reviews would leak into the tests, and the tests could send real messages or make real
requests. Every setting is pinned, the reviews file is a temporary one, and any real network use fails
loudly instead of happening."""
import asyncio
import socket

import pytest
import requests

LOCAL_HOSTS = ("127.0.0.1", "::1", "localhost", "")


def _is_local(host) -> bool:
    return not isinstance(host, str) or host in LOCAL_HOSTS or host.startswith("/")


@pytest.fixture(autouse=True)
def isolated_from_real_services(monkeypatch, tmp_path):
    # The app only fills a setting from .env when it is not set at all, so an empty value wins.
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("APP_PASSWORD", "")
    monkeypatch.setenv("PEXELS_API_KEY", "")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-flash-lite-latest")
    monkeypatch.setenv("GEMINI_FALLBACK_MODELS", "gemini-flash-latest")
    monkeypatch.setenv("VERSIONS_PER_REQUEST", "1")                  # the production default
    monkeypatch.setenv("FEEDBACK_FILE", str(tmp_path / "reviews" / "feedback.csv"))
    monkeypatch.setattr("llm._UNAVAILABLE", set())                   # no model stays "missing" across tests

    def blocked(*args, **kwargs):
        raise AssertionError("A test tried to make a real network request.")

    # Tests that need a fake post replace these themselves; anything else is stopped here.
    monkeypatch.setattr(requests, "post", blocked)
    monkeypatch.setattr("feedback.post_discord_async", blocked)

    # Several layers, because Windows and Linux open connections differently (asyncio on Windows does not
    # go through socket.connect), and a test must never reach a real server on either.
    real_connect, real_getaddrinfo = socket.socket.connect, socket.getaddrinfo
    real_create_connection = asyncio.base_events.BaseEventLoop.create_connection

    def local_connect(self, address, *args, **kwargs):
        host = address[0] if isinstance(address, tuple) else address
        if not _is_local(host):
            raise AssertionError(f"A test tried to open a real network connection to {host}.")
        return real_connect(self, address, *args, **kwargs)

    def local_getaddrinfo(host, *args, **kwargs):
        if not _is_local(host):
            raise AssertionError(f"A test tried to look up a real server name ({host}).")
        return real_getaddrinfo(host, *args, **kwargs)

    async def local_create_connection(self, protocol_factory, host=None, *args, **kwargs):
        if not _is_local(host):
            raise AssertionError(f"A test tried to open a real asynchronous connection to {host}.")
        return await real_create_connection(self, protocol_factory, host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", local_connect)
    monkeypatch.setattr(socket, "getaddrinfo", local_getaddrinfo)
    monkeypatch.setattr(asyncio.base_events.BaseEventLoop, "create_connection", local_create_connection)
