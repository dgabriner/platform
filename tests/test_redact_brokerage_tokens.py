"""Brokerage join and PIN-reset links carry a secret token in the path: logs and alerts hide it."""
import logging

from platform_app.core.observability import redact_text, redacted_path


def test_token_paths_are_hidden():
    for raw, want in (("/brokerage/join/AbC_123-xyz", "/brokerage/join/<redacted>"),
                      ("/brokerage/pin/AbC_123-xyz", "/brokerage/pin/<redacted>"),
                      ("/invite/tok", "/invite/<redacted>"), ("/reset/tok", "/reset/<redacted>"),
                      ("/brokerage/join/tok/extra", "/brokerage/join/<redacted>/extra")):
        assert redacted_path(raw) == want
    assert redacted_path("/brokerage/deals") == "/brokerage/deals"
    assert redact_text("GET https://x.test/brokerage/pin/SECRET123?a=1 done") == \
        "GET https://x.test/brokerage/pin/<redacted>?a=1 done"


def test_access_log_never_holds_the_token(client, caplog):
    caplog.set_level(logging.INFO)
    client.get("/brokerage/join/SECRETJOINTOKEN123")
    client.get("/brokerage/pin/SECRETPINTOKEN456")
    text = " ".join(str(r.__dict__) for r in caplog.records)
    assert "SECRETJOINTOKEN123" not in text and "SECRETPINTOKEN456" not in text
    assert "/brokerage/join/<redacted>" in text and "/brokerage/pin/<redacted>" in text
