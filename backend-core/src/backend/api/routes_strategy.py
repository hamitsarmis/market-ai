"""GET /strategy — the validated exploit strategy definition (CONTRACT §7 addition).

Serves the exploit-strategy parameters from the single-source YAML so the dashboard
shows exactly the numbers the backtest measured (no hand-copied values).

NOT THE LIVE EXECUTION PATH. This strategy is analysis + display only. The live FSM
reads confirmation-policy.yaml: it trades macro_regime/exploit/depeg/regulation, WAITS
for price confirmation, and applies no TP/SL. See policy/exploit-strategy.yaml.
"""

from fastapi import APIRouter

from intelligence.config import StrategyConfig, load_strategy

router = APIRouter(tags=["strategy"])


@router.get("/strategy", response_model=StrategyConfig)
async def get_strategy() -> StrategyConfig:
    return load_strategy()
