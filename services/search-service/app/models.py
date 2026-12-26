from typing import Any

from pydantic import BaseModel, Field


class ProductHit(BaseModel):
    product_id: str
    title: str
    category: str
    price: float
    mrp: float | None = None
    currency: str = "USD"
    qty: int = 0
    rating: float = 0
    reviews: int = 0
    image: str = ""
    description: str = ""
    specifications: dict[str, Any] = Field(default_factory=dict)


class SearchResult(BaseModel):
    items: list[ProductHit]
    total: int
    skip: int
    limit: int
