from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, field_serializer

ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"
KEY_PATTERN = r"^[A-Za-z0-9_-]{8,64}$"

Status = Literal[
    "PENDING_PAYMENT", "PAYMENT_CONFIRMED", "PAYMENT_FAILED", "CANCELLED",
    "PROCESSING", "SHIPPED", "OUT_FOR_DELIVERY", "DELIVERED",
]


class ItemIn(BaseModel):
    product_id: str = Field(pattern=ID_PATTERN)
    title: str = Field(min_length=1, max_length=200)
    image: str | None = Field(default=None, max_length=500)
    price: float = Field(gt=0, le=1_000_000)
    qty: int = Field(ge=1, le=100)


class AddressIn(BaseModel):
    street: str = Field(min_length=1, max_length=200)
    city: str = Field(min_length=1, max_length=100)
    zip: str = Field(min_length=1, max_length=20)


class CreateOrderIn(BaseModel):
    user_id: str = Field(pattern=ID_PATTERN)
    idempotency_key: str = Field(pattern=KEY_PATTERN)
    items: list[ItemIn] = Field(min_length=1, max_length=50)
    shipping_address: AddressIn


class StatusIn(BaseModel):
    status: Status
    payment_id: str | None = Field(default=None, pattern=ID_PATTERN)


class _Timed(BaseModel):
    @field_serializer("at", "created_at", "updated_at", check_fields=False)
    def _utc(self, value: datetime) -> datetime:
        return value.replace(tzinfo=timezone.utc)


class ItemOut(BaseModel):
    product_id: str
    title: str
    image: str | None
    price: float
    qty: int


class HistoryOut(_Timed):
    status: str
    at: datetime


class OrderOut(_Timed):
    order_id: str
    user_id: str
    status: str
    total: float
    shipping_address: dict
    payment_id: str | None
    created_at: datetime
    updated_at: datetime
    items: list[ItemOut]
    history: list[HistoryOut]
