from typing import Any

from pydantic import BaseModel, Field


class ProductIn(BaseModel):
    product_id: str
    title: str
    category: str
    price: float = Field(gt=0)
    mrp: float | None = Field(default=None, gt=0)
    currency: str = "USD"
    qty: int = Field(default=0, ge=0)
    rating: float = Field(default=0, ge=0, le=5)
    reviews: int = Field(default=0, ge=0)
    image: str = ""
    description: str = ""
    specifications: dict[str, Any] = Field(default_factory=dict)


class ProductUpdate(BaseModel):
    title: str | None = None
    category: str | None = None
    price: float | None = Field(default=None, gt=0)
    mrp: float | None = Field(default=None, gt=0)
    currency: str | None = None
    qty: int | None = Field(default=None, ge=0)
    rating: float | None = Field(default=None, ge=0, le=5)
    reviews: int | None = Field(default=None, ge=0)
    image: str | None = None
    description: str | None = None
    specifications: dict[str, Any] | None = None


class ProductPage(BaseModel):
    items: list[ProductIn]
    total: int
