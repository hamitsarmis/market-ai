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


def compute_metrics(
    records: Sequence[ReturnRecord],
    *,
    horizons: tuple[str, ...] = RETURN_HORIZONS,
    primary_horizon: str = DEFAULT_PRIMARY_HORIZON,
) -> Metrics:
    mean_return: dict[str, float] = {}
    hit_rate: dict[str, float] = {}
    for h in horizons:
        vals = [r.returns.get(h) for r in records]
        vals = [v for v in vals if v is not None]
        if vals:
            mean_return[h] = float(np.mean(vals))
            hit_rate[h] = float(np.mean([1.0 if v > 0 else 0.0 for v in vals]))
        else:
            mean_return[h] = 0.0
            hit_rate[h] = 0.0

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
