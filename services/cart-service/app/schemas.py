from pydantic import BaseModel, ConfigDict, Field

PRODUCT_ID = r"^[A-Za-z0-9_-]{1,64}$"
MAX_QTY_PER_ITEM = 10


class AddItemIn(BaseModel):
    product_id: str = Field(pattern=PRODUCT_ID)
    qty: int = Field(ge=1, le=MAX_QTY_PER_ITEM)


class UpdateItemIn(BaseModel):
    qty: int = Field(ge=1, le=MAX_QTY_PER_ITEM)


class ItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    product_id: str
    title: str
    image: str
    qty: int
    price: float
    mrp: float | None = None
    currency: str


class CartOut(BaseModel):
    cart_id: str | None
    items: list[ItemOut]
    count: int
    total: float
