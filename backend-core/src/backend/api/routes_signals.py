"""Signals REST (CONTRACT §7)."""

from __future__ import annotations

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from ..db.repositories import Repository
from ..schemas import Signal
from .deps import get_repository

router = APIRouter(tags=["signals"])


@router.get("/signals", response_model=list[Signal])
async def list_signals(
    state: Optional[str] = None,
    event_type: Optional[str] = None,
    instrument: Optional[str] = None,
    limit: int = Query(100, ge=1, le=1000),
    repo: Repository = Depends(get_repository),
) -> list[Signal]:
    return await repo.list_signals(
        state=state, event_type=event_type, instrument=instrument, limit=limit
    )


@router.get("/signals/{signal_id}", response_model=Signal)
async def get_signal(
    signal_id: UUID, repo: Repository = Depends(get_repository)
) -> Signal:
    signal = await repo.get_signal(signal_id)
    if signal is None:
        raise HTTPException(status_code=404, detail="signal not found")
    return signal
