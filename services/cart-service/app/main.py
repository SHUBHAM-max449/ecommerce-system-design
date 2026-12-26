import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import quote

import httpx
import jwt
from fastapi import Depends, FastAPI, HTTPException, Path
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .db import Base, engine, get_db
from .models import Cart, CartItem
from .schemas import MAX_QTY_PER_ITEM, PRODUCT_ID, AddItemIn, CartOut, UpdateItemIn

PRODUCT_SERVICE_URL = os.getenv("PRODUCT_SERVICE_URL", "http://127.0.0.1:8001")
INVENTORY_SERVICE_URL = os.getenv("INVENTORY_SERVICE_URL", "http://127.0.0.1:8008")

# Tokens are issued by user-service; this service only verifies them, so the secret must be the same.
JWT_SECRET = os.getenv("JWT_SECRET")
if not JWT_SECRET:
    raise RuntimeError("JWT_SECRET must be set and match user-service")

http = httpx.Client(timeout=3)
bearer = HTTPBearer(auto_error=False)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    yield
    http.close()
    engine.dispose()


app = FastAPI(title="cart-service", lifespan=lifespan)


def current_user_id(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> str:
    unauthorized = HTTPException(status_code=401, detail="Not authenticated", headers={"WWW-Authenticate": "Bearer"})
    if credentials is None:
        raise unauthorized
    try:
        claims = jwt.decode(credentials.credentials, JWT_SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise unauthorized
    if not claims.get("sub"):
        raise unauthorized
    return claims["sub"]


def fetch_product(product_id: str) -> dict:
    try:
        res = http.get(f"{PRODUCT_SERVICE_URL}/v1/product/{quote(product_id, safe='')}")
    except httpx.HTTPError:
        raise HTTPException(status_code=503, detail="Product service is unavailable")
    if res.status_code == 404:
        raise HTTPException(status_code=404, detail="Product not found")
    if res.status_code != 200:
        raise HTTPException(status_code=502, detail="Product service returned an error")
    return res.json()


def fetch_available(product_id: str) -> int:
    try:
        res = http.get(f"{INVENTORY_SERVICE_URL}/v1/inventory", params={"ids": product_id})
    except httpx.HTTPError:
        raise HTTPException(status_code=503, detail="Inventory service is unavailable")
    if res.status_code != 200:
        raise HTTPException(status_code=502, detail="Inventory service returned an error")
    items = res.json()["items"]
    return items[0]["available"] if items else 0


def ensure_qty_available(qty: int, available: int) -> None:
    if qty > MAX_QTY_PER_ITEM:
        raise HTTPException(status_code=400, detail=f"You can buy at most {MAX_QTY_PER_ITEM} of one item")
    if qty > available:
        raise HTTPException(status_code=409, detail=f"Only {available} left in stock")


def find_cart(db: Session, user_id: str) -> Cart | None:
    return db.scalar(select(Cart).where(Cart.user_id == user_id))


def get_or_create_cart(db: Session, user_id: str) -> Cart:
    cart = find_cart(db, user_id)
    if cart is None:
        cart = Cart(user_id=user_id)
        db.add(cart)
        try:
            db.flush()
        except IntegrityError:  # another request created this user's cart first
            db.rollback()
            cart = find_cart(db, user_id)
    return cart


def refresh_prices(db: Session, items: list[CartItem]) -> None:
    changed = False
    for item in items:
        try:
            res = http.get(f"{PRODUCT_SERVICE_URL}/v1/product/{quote(item.product_id, safe='')}")
        except httpx.HTTPError:
            continue  # product-service is down: keep the last known price
        if res.status_code != 200:
            continue
        product = res.json()
        price = Decimal(str(product["price"]))
        mrp = Decimal(str(product["mrp"])) if product.get("mrp") else item.mrp
        if item.price != price or item.mrp != mrp:
            item.price, item.mrp = price, mrp
            changed = True
    if changed:
        db.commit()


def cart_view(db: Session, cart: Cart | None) -> dict:
    if cart is None:
        return {"cart_id": None, "items": [], "count": 0, "total": 0.0}
    items = db.scalars(select(CartItem).where(CartItem.cart_id == cart.cart_id).order_by(CartItem.added_at)).all()
    refresh_prices(db, items)
    total = sum((i.price * i.qty for i in items), Decimal(0))
    return {"cart_id": cart.cart_id, "items": items, "count": sum(i.qty for i in items), "total": float(total)}


@app.get("/health")
def health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/v1/cart", response_model=CartOut)
def get_cart(user_id: str = Depends(current_user_id), db: Session = Depends(get_db)):
    return cart_view(db, find_cart(db, user_id))


@app.post("/v1/cart/add", response_model=CartOut)
def add_item(body: AddItemIn, user_id: str = Depends(current_user_id), db: Session = Depends(get_db)):
    product = fetch_product(body.product_id)
    cart = get_or_create_cart(db, user_id)
    item = db.get(CartItem, (cart.cart_id, body.product_id))
    ensure_qty_available((item.qty if item else 0) + body.qty, fetch_available(body.product_id))
    if item:
        item.qty += body.qty
    else:
        db.add(
            CartItem(
                cart_id=cart.cart_id,
                product_id=product["product_id"],
                qty=body.qty,
                price=Decimal(str(product["price"])),
                mrp=Decimal(str(product["mrp"])) if product.get("mrp") else None,
                currency=product.get("currency", "USD"),
                title=product["title"],
                image=product.get("image", ""),
            )
        )
    cart.updated_at = datetime.now(timezone.utc)
    db.commit()
    return cart_view(db, cart)


@app.patch("/v1/cart/items/{product_id}", response_model=CartOut)
def update_item(
    body: UpdateItemIn,
    product_id: str = Path(pattern=PRODUCT_ID),
    user_id: str = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    cart = find_cart(db, user_id)
    item = db.get(CartItem, (cart.cart_id, product_id)) if cart else None
    if item is None:
        raise HTTPException(status_code=404, detail="Item is not in the cart")
    ensure_qty_available(body.qty, fetch_available(product_id))
    item.qty = body.qty
    cart.updated_at = datetime.now(timezone.utc)
    db.commit()
    return cart_view(db, cart)


@app.delete("/v1/cart/items/{product_id}", response_model=CartOut)
def remove_item(
    product_id: str = Path(pattern=PRODUCT_ID),
    user_id: str = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    cart = find_cart(db, user_id)
    if cart:
        db.execute(delete(CartItem).where(CartItem.cart_id == cart.cart_id, CartItem.product_id == product_id))
        db.commit()
    return cart_view(db, cart)


@app.delete("/v1/cart", response_model=CartOut)
def clear_cart(user_id: str = Depends(current_user_id), db: Session = Depends(get_db)):
    cart = find_cart(db, user_id)
    if cart:
        db.execute(delete(CartItem).where(CartItem.cart_id == cart.cart_id))
        db.commit()
    return cart_view(db, cart)
