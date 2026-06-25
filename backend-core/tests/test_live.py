"""Guards for the single-shot ingest CLI (no real API key needed)."""

from backend.ingest_once import main as ingest_main
from backend.settings import get_settings


def test_ingest_once_requires_key(capsys, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    get_settings.cache_clear()
    try:
        rc = ingest_main(["--headline", "Fed cuts rates"])
    finally:
        get_settings.cache_clear()
    assert rc == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_ingest_once_needs_input(capsys, monkeypatch):
    # With a (fake) key present, missing --headline/--latest is a usage error.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    get_settings.cache_clear()
    try:
        rc = ingest_main([])
    finally:
        get_settings.cache_clear()
    assert rc == 2
    assert "--headline" in capsys.readouterr().err
