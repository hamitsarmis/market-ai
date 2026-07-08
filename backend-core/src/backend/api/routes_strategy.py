"""GET /strategy — the active exploit strategy definition (CONTRACT §7 addition).

Serves the validated exploit-strategy parameters from the single-source YAML so the
dashboard shows exactly the numbers the backtest measured (no hand-copied values).
"""

from fastapi import APIRouter

from intelligence.config import StrategyConfig, load_strategy

router = APIRouter(tags=["strategy"])


@router.get("/strategy", response_model=StrategyConfig)
async def get_strategy() -> StrategyConfig:
    return load_strategy()
