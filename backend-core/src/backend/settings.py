"""Runtime configuration via environment / .env (pydantic-settings).

The confirmation thresholds are NOT here — those come from
``policy/confirmation-policy.yaml`` (loaded by ``intelligence.config.load_policy``).
This is service/infra config only.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    # Database (async driver)
    database_url: str = "postgresql+asyncpg://market:market@postgres:5432/market"

    # Interpreter backend: "api" calls the paid Anthropic API; "claude_code" shells
    # out to the Claude Code CLI (`claude -p`), so interpretation is covered by the
    # Claude Code subscription instead of per-API-call billing. Aliased to the same
    # env var the intelligence library reads.
    interpreter: str = Field(default="api", validation_alias="MARKET_AI_INTERPRETER")
    claude_bin: str = Field(default="claude", validation_alias="MARKET_AI_CLAUDE_BIN")

    # Anthropic interpreter (used only when interpreter == "api")
    anthropic_api_key: str | None = None
    live_model: str = "claude-haiku-4-5-20251001"
    backtest_model: str = "claude-sonnet-4-6"

    # Embeddings (analog enrichment)
    embedding_backend: str = "stub"  # stub | bge | voyage
    embedding_dim: int = 1024
    voyage_api_key: str | None = None

    # News ingestion (Tree of Alpha)
    # "poll" (verified: REST /api/history) is the reliable default; the public ws
    # did not stream in testing. Set "ws" to use the websocket adapter.
    news_source_mode: str = "poll"  # poll | ws
    news_poll_interval_s: float = 5.0
    tree_news_base_url: str = "https://news.treeofalpha.com"
    tree_news_ws_url: str = "wss://news.treeofalpha.com/ws"
    tree_news_api_key: str | None = None

    # Price feed (Binance)
    binance_base_url: str = "https://api.binance.com"
    instruments: list[str] = ["BTCUSDT", "ETHUSDT"]

    # Confirmation policy file (None -> intelligence auto-locates policy/)
    policy_path: str | None = None

    # API
    cors_origins: list[str] = ["*"]

    # Log level for the app loggers (backend.*, intelligence.*). INFO surfaces the
    # live loop: "ingestion started", prefilter summaries, interpretations,
    # TRADE_SIGNALs. Set DEBUG to see every individual prefilter drop.
    log_level: str = "INFO"

    # Run the live ingestion->FSM pipeline on startup. Off in tests/CI or when no
    # ANTHROPIC_API_KEY is present.
    enable_ingestion: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
