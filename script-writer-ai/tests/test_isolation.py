import os
from pathlib import Path
from unittest.mock import patch

import pytest

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parent.parent / "app.py")
DOTENV = Path(APP).with_name(".env")


@pytest.fixture
def real_looking_dotenv():
    """Temporarily create a .env like a developer's, then put things back."""
    before = DOTENV.read_text() if DOTENV.exists() else None
    DOTENV.write_text("GEMINI_API_KEY=real-key\nDISCORD_WEBHOOK_URL=https://discord.invalid/api/webhooks/1/abc\n")
    yield
    if before is None:
        DOTENV.unlink()
    else:
        DOTENV.write_text(before)


def test_a_developers_dotenv_is_ignored_by_the_tests(real_looking_dotenv):
    assert os.environ["DISCORD_WEBHOOK_URL"] == "" and os.environ["GEMINI_API_KEY"] == ""
    with patch("llm.generate", return_value="Why wait? Cold all day. Tap the link."):
        at = AppTest.from_file(APP).run(timeout=30)
        at.text_input(key="product").set_value("Steel bottle")
        at.text_input(key="audience").set_value("Students")
        at.text_area(key="qualities").set_value("Keeps cold")
        at.button(key="submit").click().run(timeout=30)
    assert not at.exception                                   # no Discord post was attempted
    assert not any("sent to the developer" in i.value for i in at.sidebar.info)


def test_real_network_requests_are_blocked_in_tests():
    import requests
    with pytest.raises(AssertionError, match="real network request"):
        requests.post("https://example.com", json={})


def test_the_real_reviews_file_is_never_used_by_the_tests():
    app_folder = Path(APP).parent
    configured = Path(os.environ["FEEDBACK_FILE"])
    assert configured.name == "feedback.csv" and app_folder not in configured.parents


def test_every_kind_of_real_connection_is_blocked_in_tests():
    import asyncio
    import socket
    with pytest.raises(AssertionError, match="real server name"):
        socket.getaddrinfo("example.com", 80)
    with pytest.raises(AssertionError, match="real network connection"):
        socket.socket().connect(("93.184.216.34", 80))
    with pytest.raises(AssertionError, match="real asynchronous connection"):
        asyncio.run(asyncio.open_connection("example.com", 80))
    assert socket.getaddrinfo("localhost", 80)                  # this computer is still reachable


def test_a_saved_reviews_file_changes_the_page_only_when_it_is_the_configured_one(monkeypatch, tmp_path):
    reviews = tmp_path / "mine.csv"
    reviews.write_text("time,product\n2026-12-05,Bottle\n", encoding="utf-8")
    monkeypatch.setenv("FEEDBACK_FILE", str(reviews))
    assert len(AppTest.from_file(APP).run(timeout=30).get("download_button")) == 1
    monkeypatch.setenv("FEEDBACK_FILE", str(tmp_path / "does-not-exist.csv"))
    assert len(AppTest.from_file(APP).run(timeout=30).get("download_button")) == 0
