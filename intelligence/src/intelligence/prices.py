"""Price layer: kline-backed series with the queries the backtest needs.

A :class:`PriceSeries` is one instrument's klines (open_time, OHLC, volume). It
answers: price at a timestamp, the high/low/volume of a window, short-term
momentum, and an iterator over klines in a window — exactly what forward-return
computation and the confirmation simulation consume. A :class:`PriceStore` holds
many instruments.

All timestamps are normalized to naive-UTC ``datetime64[ns]`` internally. The
confirmation simulation's realism depends on the kline granularity: 1-minute bars
give a coarse view of a 180s window; finer bars (used in the synthetic smoke test)
exercise it precisely.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Iterator, Optional

import numpy as np
import pandas as pd

# Canonical kline columns expected from CSV/frames.
KLINE_COLUMNS = ("open_time", "open", "high", "low", "close", "volume")


def _as_dt64(ts: datetime | np.datetime64 | pd.Timestamp | str) -> np.datetime64:
    """Normalize any timestamp to naive-UTC datetime64[ns] (naive == UTC here)."""
    t = pd.Timestamp(ts)
    if t.tz is not None:
        t = t.tz_convert("UTC").tz_localize(None)
    return t.to_datetime64()


def _coerce_times(values) -> np.ndarray:
    s = pd.Series(values)
    if pd.api.types.is_numeric_dtype(s):
        # Binance kline open_time is epoch milliseconds.
        idx = pd.to_datetime(s, unit="ms", utc=True)
    else:
        idx = pd.to_datetime(s, utc=True)
    return idx.dt.tz_convert("UTC").dt.tz_localize(None).to_numpy(dtype="datetime64[ns]")


@dataclass
class PriceSeries:
    instrument: str
    times: np.ndarray  # datetime64[ns], ascending
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray
    interval_s: int

    @classmethod
    def from_frame(
        cls, df: pd.DataFrame, instrument: str, *, interval_s: Optional[int] = None
    ) -> "PriceSeries":
        missing = [c for c in KLINE_COLUMNS if c not in df.columns]
        if missing:
            raise ValueError(f"price frame for {instrument} missing columns: {missing}")
        df = df.sort_values("open_time")
        times = _coerce_times(df["open_time"])
        if interval_s is None:
            interval_s = _infer_interval_s(times)
        return cls(
            instrument=instrument,
            times=times,
            open=df["open"].to_numpy(dtype=float),
            high=df["high"].to_numpy(dtype=float),
            low=df["low"].to_numpy(dtype=float),
            close=df["close"].to_numpy(dtype=float),
            volume=df["volume"].to_numpy(dtype=float),
            interval_s=int(interval_s),
        )

    def __len__(self) -> int:
        return int(self.times.shape[0])

    # --- point query -------------------------------------------------------
    def price_at(self, ts) -> Optional[float]:
        """Close of the kline covering ``ts`` (last open_time ≤ ts). None if out of
        range (before the first kline, or past the last kline's span)."""
        if len(self) == 0:
            return None
        t = _as_dt64(ts)
        if t < self.times[0]:
            return None
        if t > self.times[-1] + np.timedelta64(self.interval_s, "s"):
            return None
        idx = int(np.searchsorted(self.times, t, side="right")) - 1
        if idx < 0:
            return None
        return float(self.close[idx])

    def momentum(self, ts, lookback_s: int) -> Optional[float]:
        """price_at(ts) - price_at(ts - lookback). None if either side is missing."""
        now = self.price_at(ts)
        prev = self.price_at(_as_dt64(ts) - np.timedelta64(int(lookback_s), "s"))
        if now is None or prev is None:
            return None
        return now - prev

    # --- window queries ----------------------------------------------------
    def _index_range(
        self, start, end, *, left_closed: bool = True, right_closed: bool = True
    ) -> tuple[int, int]:
        s = _as_dt64(start)
        e = _as_dt64(end)
        lo = int(np.searchsorted(self.times, s, side="left" if left_closed else "right"))
        hi = int(np.searchsorted(self.times, e, side="right" if right_closed else "left"))
        return lo, hi

    def high_low_between(self, start, end) -> tuple[Optional[float], Optional[float]]:
        lo, hi = self._index_range(start, end)
        if hi <= lo:
            return None, None
        return float(self.high[lo:hi].max()), float(self.low[lo:hi].min())

    def mean_volume_between(self, start, end) -> Optional[float]:
        lo, hi = self._index_range(start, end)
        if hi <= lo:
            return None
        return float(self.volume[lo:hi].mean())

    def iter_between(
        self, start, end
    ) -> Iterator[tuple[datetime, float, float, float, float, float]]:
        """Yield klines with open_time in (start, end]: (time, o, h, l, c, v)."""
        lo, hi = self._index_range(start, end, left_closed=False, right_closed=True)
        for i in range(lo, hi):
            yield (
                pd.Timestamp(self.times[i]).to_pydatetime(),
                float(self.open[i]),
                float(self.high[i]),
                float(self.low[i]),
                float(self.close[i]),
                float(self.volume[i]),
            )


def _infer_interval_s(times: np.ndarray) -> int:
    if times.shape[0] < 2:
        return 60
    diffs = np.diff(times).astype("timedelta64[s]").astype(int)
    diffs = diffs[diffs > 0]
    if diffs.size == 0:
        return 60
    return int(np.median(diffs))


@dataclass
class PriceStore:
    series: dict[str, PriceSeries]

    def get(self, instrument: str) -> Optional[PriceSeries]:
        return self.series.get(instrument)

    @classmethod
    def from_frame(
        cls, df: pd.DataFrame, *, instrument_col: str = "instrument"
    ) -> "PriceStore":
        if instrument_col not in df.columns:
            raise ValueError(
                f"price frame needs an '{instrument_col}' column to split instruments"
            )
        series = {
            str(inst): PriceSeries.from_frame(g, str(inst))
            for inst, g in df.groupby(instrument_col)
        }
        return cls(series=series)

    @classmethod
    def from_csv(cls, path: str, *, instrument_col: str = "instrument") -> "PriceStore":
        return cls.from_frame(pd.read_csv(path), instrument_col=instrument_col)
