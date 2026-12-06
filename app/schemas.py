from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator

EntryType = Literal["deposit", "withdrawal", "fee", "transfer"]

class EntryCreate(BaseModel):
    client_ref: str = Field(min_length=1, max_length=150)
    external_id: str = Field(min_length=1, max_length=150)
    entry_type: EntryType
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    currency: str = Field(min_length=3, max_length=3)
    effective_at: datetime
    description: str | None = Field(default=None, max_length=500)

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        value = value.upper()
        if value not in {"USD", "EUR", "GBP", "INR", "CAD", "AUD", "CHF", "JPY"}:
            raise ValueError("unsupported currency")
        return value

    @field_validator("effective_at")
    @classmethod
    def validate_date(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        if value > datetime.now(timezone.utc):
            raise ValueError("effective_at cannot be in the future")
        return value

class EntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    client_ref: str
    external_id: str
    entry_type: str
    amount: Decimal
    currency: str
    effective_at: datetime
    description: str | None
    reverses_id: int | None
    created_by: str
    created_at: datetime

class ImportResult(BaseModel):
    accepted: list[EntryOut]
    rejected: list[dict]

class CorrectionRequest(BaseModel):
    replacement: EntryCreate
    reason: str = Field(min_length=3, max_length=500)
