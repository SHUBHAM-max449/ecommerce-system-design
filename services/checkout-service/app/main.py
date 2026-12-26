import logging
import os
from contextlib import asynccontextmanager
from urllib.parse import quote

import httpx
import jwt
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

log = logging.getLogger("checkout-service")

CART_URL = os.getenv("CART_SERVICE_URL", "http://127.0.0.1:8004")
PRODUCT_URL = os.getenv("PRODUCT_SERVICE_URL", "http://127.0.0.1:8001")
INVENTORY_URL = os.getenv("INVENTORY_SERVICE_URL", "http://127.0.0.1:8008")
ORDERS_URL = os.getenv("ORDER_STATUS_SERVICE_URL", "http://127.0.0.1:8007")
PAYMENT_URL = os.getenv("PAYMENT_SERVICE_URL", "http://127.0.0.1:8006")

JWT_SECRET = os.getenv("JWT_SECRET")
if not JWT_SECRET:
    raise RuntimeError("JWT_SECRET must be set and match user-service")

INTERNAL_API_KEY = os.getenv("INTERNAL_API_KEY")
if not INTERNAL_API_KEY:
    raise RuntimeError("INTERNAL_API_KEY must be set")

INTERNAL = {"X-Internal-Key": INTERNAL_API_KEY}
KEY_PATTERN = r"^[A-Za-z0-9_-]{8,64}$"

http = httpx.Client(timeout=5)
bearer = HTTPBearer(auto_error=False)


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    http.close()


app = FastAPI(title="checkout-service", lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # The default 422 body echoes the input, which would send the card number back.
    return JSONResponse(status_code=422, content={"detail": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]})


class AddressIn(BaseModel):
    street: str = Field(min_length=1, max_length=200)
    city: str = Field(min_length=1, max_length=100)
    zip: str = Field(min_length=1, max_length=20)


class CheckoutIn(BaseModel):
    address: AddressIn
    card_number: str = Field(pattern=r"^[0-9 ]{12,23}$")


def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> tuple[str, str]:
    unauthorized = HTTPException(status_code=401, detail="Not authenticated", headers={"WWW-Authenticate": "Bearer"})
    if credentials is None:
        raise unauthorized
    try:
        claims = jwt.decode(credentials.credentials, JWT_SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise unauthorized
    if not claims.get("sub"):
        raise unauthorized
    return claims["sub"], credentials.credentials


def call(service: str, method: str, url: str, **kwargs) -> httpx.Response:
    try:
        return http.request(method, url, **kwargs)
    except httpx.HTTPError:
        raise HTTPException(status_code=503, detail=f"{service} is unavailable. Please try again.")


def ok(service: str, res: httpx.Response) -> dict:
    if res.status_code >= 400:
        log.error("%s returned %s: %s", service, res.status_code, res.text[:200])
        raise HTTPException(status_code=502, detail=f"{service} returned an unexpected error")
    return res.json()


def set_status(order_id: str, status: str, payment_id: str | None = None) -> dict:
    body = {"status": status} | ({"payment_id": payment_id} if payment_id else {})
    res = call("Order service", "PATCH", f"{ORDERS_URL}/v1/orders/{order_id}/status", headers=INTERNAL, json=body)
    return ok("Order service", res)


def find_order(user_id: str, key: str) -> dict | None:
    res = call("Order service", "GET", f"{ORDERS_URL}/v1/orders/by-key", headers=INTERNAL, params={"user_id": user_id, "key": key})
    if res.status_code == 404:
        return None
    return ok("Order service", res)


def create_order(user_id: str, token: str, key: str, address: AddressIn) -> dict:
    res = call("Cart service", "GET", f"{CART_URL}/v1/cart", headers={"Authorization": f"Bearer {token}"})
    if res.status_code == 401:
        raise HTTPException(status_code=401, detail="Not authenticated")
    cart_items = ok("Cart service", res)["items"]
    if not cart_items:
        raise HTTPException(status_code=409, detail="Your cart is empty")

    items = []
    for item in cart_items:
        res = call("Product service", "GET", f"{PRODUCT_URL}/v1/product/{quote(item['product_id'], safe='')}")
        if res.status_code == 404:
            raise HTTPException(status_code=409, detail=f"\"{item['title']}\" is no longer available")
        price = ok("Product service", res)["price"]  # the current price wins over what the cart showed
        items.append({"product_id": item["product_id"], "title": item["title"], "image": item["image"], "price": price, "qty": item["qty"]})

    ids = ",".join(i["product_id"] for i in items)
    available = {s["product_id"]: s["available"] for s in ok("Inventory service", call("Inventory service", "GET", f"{INVENTORY_URL}/v1/inventory", params={"ids": ids}))["items"]}
    for item in items:
        left = available.get(item["product_id"], 0)
        if left < item["qty"]:
            raise HTTPException(status_code=409, detail=f"Only {left} left of \"{item['title']}\"")

    body = {"user_id": user_id, "idempotency_key": key, "items": items, "shipping_address": address.model_dump()}
    return ok("Order service", call("Order service", "POST", f"{ORDERS_URL}/v1/orders", headers=INTERNAL, json=body))


def cancel(order: dict, reason: str) -> None:
    set_status(order["order_id"], "CANCELLED")
    raise HTTPException(status_code=409, detail=reason)


def commit_stock(order_id: str) -> None:
    try:
        res = http.post(f"{INVENTORY_URL}/v1/inventory/commit", headers=INTERNAL, json={"order_id": order_id})
        if res.status_code >= 400:
            log.error("commit failed for paid order %s: %s %s", order_id, res.status_code, res.text[:200])
    except httpx.HTTPError:
        log.exception("commit failed for paid order %s", order_id)


def release_stock(order_id: str) -> None:
    try:
        res = http.post(f"{INVENTORY_URL}/v1/inventory/release", headers=INTERNAL, json={"order_id": order_id})
        if res.status_code >= 400:
            log.error("release failed for order %s: %s %s", order_id, res.status_code, res.text[:200])
    except httpx.HTTPError:
        log.exception("release failed for order %s", order_id)  # the hold expires on its own


def pay_and_finish(order: dict, token: str, card_number: str, response: Response) -> dict:
    order_id = order["order_id"]

    res = call("Inventory service", "POST", f"{INVENTORY_URL}/v1/inventory/reserve", headers=INTERNAL,
               json={"order_id": order_id, "items": [{"product_id": i["product_id"], "qty": i["qty"]} for i in order["items"]]})
    if res.status_code in (404, 409):
        cancel(order, res.json().get("detail", "Some items are out of stock"))
    ok("Inventory service", res)

    # Only the server-side total is charged, never an amount sent by the browser.
    res = call("Payment service", "POST", f"{PAYMENT_URL}/v1/payment", headers={"Authorization": f"Bearer {token}"},
               json={"order_id": order_id, "amount": f"{order['total']:.2f}", "currency": "USD", "card_number": card_number})
    if res.status_code == 401:
        raise HTTPException(status_code=401, detail="Not authenticated")
    payment = ok("Payment service", res)

    if payment["status"] == "SUCCESS":
        order = set_status(order_id, "PAYMENT_CONFIRMED", payment["payment_id"])
        commit_stock(order_id)
        call_clear_cart(token)
        return order
    if payment["status"] == "FAILED":
        release_stock(order_id)
        return set_status(order_id, "PAYMENT_FAILED")

    response.status_code = 202  # another request for this order is still charging
    return order


def call_clear_cart(token: str) -> None:
    try:
        http.delete(f"{CART_URL}/v1/cart", headers={"Authorization": f"Bearer {token}"})
    except httpx.HTTPError:
        log.exception("could not clear the cart after a paid order")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/v1/checkout")
def checkout(
    body: CheckoutIn,
    response: Response,
    idempotency_key: str = Header(pattern=KEY_PATTERN),
    user: tuple[str, str] = Depends(current_user),
):
    """Buys the cart. The same Idempotency-Key always leads to the same single order."""
    user_id, token = user
    order = find_order(user_id, idempotency_key)
    response.status_code = 200
    if order is None:
        order = create_order(user_id, token, idempotency_key, body.address)
        response.status_code = 201

    if order["status"] == "PENDING_PAYMENT":
        return pay_and_finish(order, token, body.card_number, response)
    if order["status"] == "PAYMENT_CONFIRMED":
        commit_stock(order["order_id"])  # a retry finishes work an earlier request may have missed
    return order
