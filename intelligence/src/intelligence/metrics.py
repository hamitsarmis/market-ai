"""Aggregate per-signal returns into CONTRACT §9 Metrics.

mean_return / hit_rate are computed per horizon over the direction-adjusted
(strategy) returns; ``confidence_return_corr`` is the Pearson correlation between
model confidence and the return at a chosen primary horizon — the headline "does
higher confidence mean better returns?" number.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Sequence

import numpy as np

from .contracts import RETURN_HORIZONS, Metrics

DEFAULT_PRIMARY_HORIZON = "1h"


@dataclass
class ReturnRecord:
    """One signal's contribution to the metrics: its confidence and its
    direction-adjusted returns per horizon (None where price was unavailable)."""

    confidence: float
    returns: dict[str, Optional[float]]
    event_type: str = "other"


def pearson_corr(x: Sequence[float], y: Sequence[float]) -> float:
    xa = np.asarray(x, dtype=float)
    ya = np.asarray(y, dtype=float)
    if xa.size < 2 or ya.size < 2:
        return 0.0
    if xa.std() == 0.0 or ya.std() == 0.0:
        return 0.0
    return float(np.corrcoef(xa, ya)[0, 1])


def _max_drawdown(returns: Sequence[float]) -> float:
    """Largest peak-to-trough decline of the compounding equity curve (0..1)."""
    equity = peak = 1.0
    max_dd = 0.0
    for r in returns:
        equity *= 1.0 + r
        peak = max(peak, equity)
        if peak > 0:
            max_dd = max(max_dd, (peak - equity) / peak)
    return max_dd


def _sharpe_ratio(returns: Sequence[float]) -> float:
    """Mean return per unit of dispersion (risk-free rate 0, sample std).

    A per-signal Sharpe — the events are discrete and irregular, so it is
    deliberately NOT annualized (that would need a trade-frequency assumption we
    don't have). 0.0 when dispersion is undefined (<2 points or zero variance).
    """
    arr = np.asarray(returns, dtype=float)
    if arr.size < 2:
        return 0.0
    sd = float(arr.std(ddof=1))
    if sd == 0.0:
        return 0.0
    return float(arr.mean() / sd)


def compute_metrics(
    records: Sequence[ReturnRecord],
    *,
    horizons: tuple[str, ...] = RETURN_HORIZONS,
    primary_horizon: str = DEFAULT_PRIMARY_HORIZON,
) -> Metrics:
    mean_return: dict[str, float] = {}
    hit_rate: dict[str, float] = {}
    profit_factor: dict[str, float] = {}
    max_drawdown: dict[str, float] = {}
    sharpe_ratio: dict[str, float] = {}
    for h in horizons:
        vals = [v for v in (r.returns.get(h) for r in records) if v is not None]
        if vals:
            arr = np.asarray(vals, dtype=float)
            mean_return[h] = float(arr.mean())
            hit_rate[h] = float((arr > 0).mean())
            gross_profit = float(arr[arr > 0].sum())
            gross_loss = float(-arr[arr < 0].sum())
            # >1 profitable; 999.0 sentinel when there are gains but no losses
            # (avoids a JSON-invalid inf); 0.0 when no data.
            profit_factor[h] = (
                gross_profit / gross_loss
                if gross_loss > 0
                else (999.0 if gross_profit > 0 else 0.0)
            )
            max_drawdown[h] = _max_drawdown(vals)
            sharpe_ratio[h] = _sharpe_ratio(vals)
        else:
            mean_return[h] = 0.0
            hit_rate[h] = 0.0
            profit_factor[h] = 0.0
            max_drawdown[h] = 0.0
            sharpe_ratio[h] = 0.0

    pairs = [
        (r.confidence, r.returns.get(primary_horizon))
        for r in records
        if r.returns.get(primary_horizon) is not None
    ]
    corr = (
        pearson_corr([c for c, _ in pairs], [v for _, v in pairs]) if pairs else 0.0
    )
    return Metrics(
        sample_size=len(records),
        mean_return=mean_return,
        hit_rate=hit_rate,
        profit_factor=profit_factor,
        max_drawdown=max_drawdown,
        sharpe_ratio=sharpe_ratio,
        confidence_return_corr=corr,
    )


def group_metrics(
    records: Sequence[ReturnRecord], **kwargs
) -> dict[str, Metrics]:
    """Metrics split by ``event_type``."""
    buckets: dict[str, list[ReturnRecord]] = {}
    for r in records:
        buckets.setdefault(r.event_type, []).append(r)
    return {et: compute_metrics(rs, **kwargs) for et, rs in buckets.items()}
