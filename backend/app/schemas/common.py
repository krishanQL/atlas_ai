"""
ATLAS Enterprise AI — Common Pydantic schemas
Standardised error and health response contracts.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class ErrorResponse(BaseModel):
    error: str
    code: str
    detail: Any | None = None
    trace_id: str | None = None


class HealthResponse(BaseModel):
    status: str
    app: str
    version: str


class ReadyResponse(BaseModel):
    status: str
    database: str = "connected"
