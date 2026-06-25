"""FastAPI dependencies."""

from __future__ import annotations

from fastapi import Request

from ..db.repositories import Repository


def get_repository(request: Request) -> Repository:
    """The app's repository (set in lifespan). Tests override this dependency."""
    return request.app.state.repo
