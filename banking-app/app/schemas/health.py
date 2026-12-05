"""Health and error response schemas."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class LivenessResponse(BaseModel):
    status: Literal["alive"]
    service: str
    environment: str
    timestamp: datetime


class ReadinessResponse(BaseModel):
    status: Literal["ready", "not_ready"]
    database: Literal["up", "down"]
    service: str
    timestamp: datetime


class ErrorResponse(BaseModel):
    error_code: str
    message: str
    correlation_id: str | None = None
