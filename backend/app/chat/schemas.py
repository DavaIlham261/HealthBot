import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, StringConstraints

MAX_MESSAGE_CHARS = 1000

Message = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_MESSAGE_CHARS)
]


class ChatRequest(BaseModel):
    # None = mulai percakapan baru.
    session_id: uuid.UUID | None = None
    message: Message


class SessionOut(BaseModel):
    id: uuid.UUID
    title: str | None
    created_at: datetime
    updated_at: datetime


class MessageOut(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    sources: list[Any]
    model_id: str | None
    created_at: datetime


class AnswerOut(BaseModel):
    id: uuid.UUID
    content: str
    sources: list[str]
    model_id: str | None
    grounded: bool


class ChatResponse(BaseModel):
    session_id: uuid.UUID
    answer: AnswerOut
    remaining: int | None  # None = pemilik (tanpa kuota)


class LimitsOut(BaseModel):
    daily_limit: int
    used: int
    remaining: int
    resets_at: datetime
