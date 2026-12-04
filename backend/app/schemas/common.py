from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class HealthResponse(BaseModel):
    status: str = Field(..., examples=["ok"])
    app: str
    environment: str


# Video consultations are not offered. Existing stored values stay readable;
# only new input is rejected.
REMOVED_CONSULTATION_MODES = frozenset({"video", "video call", "video-call"})


def reject_removed_consultation_mode(value: str | None) -> str | None:
    if value is not None and value.strip().lower() in REMOVED_CONSULTATION_MODES:
        raise ValueError("Video consultations are not available.")
    return value


class StatusResponse(BaseModel):
    status: str
    app: str
    environment: str
    database: str
    database_details: dict[str, Any] | None = None


class ErrorResponse(BaseModel):
    code: str
    message: str
    details: Any | None = None


class Timestamped(BaseModel):
    created_at: datetime
    updated_at: datetime