from datetime import datetime

from pydantic import BaseModel, Field, field_validator

ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"


class ReserveItem(BaseModel):
    product_id: str = Field(pattern=ID_PATTERN)
    qty: int = Field(ge=1, le=100)


class ReserveIn(BaseModel):
    order_id: str = Field(pattern=ID_PATTERN)
    items: list[ReserveItem] = Field(min_length=1, max_length=50)

    @field_validator("items")
    @classmethod
    def products_are_unique(cls, items: list[ReserveItem]) -> list[ReserveItem]:
        ids = [i.product_id for i in items]
        if len(ids) != len(set(ids)):
            raise ValueError("each product may appear only once")
        return items


class OrderRef(BaseModel):
    order_id: str = Field(pattern=ID_PATTERN)


class RestockIn(BaseModel):
    qty: int = Field(ge=0, le=1_000_000)


class StockOut(BaseModel):
    product_id: str
    qty: int
    reserved_qty: int
    available: int


class StockList(BaseModel):
    items: list[StockOut]


class ReservedItemOut(BaseModel):
    product_id: str
    qty: int


class ReservationOut(BaseModel):
    order_id: str
    status: str
    expires_at: datetime
    items: list[ReservedItemOut]
