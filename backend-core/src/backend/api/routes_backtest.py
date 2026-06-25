"""Backtest REST (CONTRACT §7, §9)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from ..db.repositories import Repository
from ..schemas import BacktestReport, BacktestRun
from .deps import get_repository

router = APIRouter(tags=["backtest"])


@router.get("/backtest/runs", response_model=list[BacktestRun])
async def list_backtest_runs(
    repo: Repository = Depends(get_repository),
) -> list[BacktestRun]:
    return await repo.list_backtest_runs()


@router.get("/backtest/runs/{run_id}", response_model=BacktestReport)
async def get_backtest_report(
    run_id: UUID, repo: Repository = Depends(get_repository)
) -> BacktestReport:
    report = await repo.get_backtest_report(run_id)
    if report is None:
        raise HTTPException(status_code=404, detail="backtest report not found")
    return report
