import asyncio
import hmac
import logging
import os
import secrets
from contextlib import asynccontextmanager
from datetime import timedelta
from decimal import Decimal

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from .db import Base, SessionLocal, engine, get_db
from .models import Order, OrderItem, StatusHistory, utcnow
from .schemas import ID_PATTERN, KEY_PATTERN, CreateOrderIn, OrderOut, StatusIn

log = logging.getLogger("order-status-service")

# Tokens are issued by user-service; this service only verifies them.
JWT_SECRET = os.getenv("JWT_SECRET")
if not JWT_SECRET:
    raise RuntimeError("JWT_SECRET must be set and match user-service")

# Creating orders and changing their status is for other services only.
INTERNAL_API_KEY = os.getenv("INTERNAL_API_KEY")
if not INTERNAL_API_KEY:
    raise RuntimeError("INTERNAL_API_KEY must be set")

# Stands in for warehouse and delivery updates: a paid order moves one step every STEP_SECONDS.
STEP_SECONDS = int(os.getenv("STEP_SECONDS", "10"))
SWEEP_INTERVAL_SECONDS = int(os.getenv("SWEEP_INTERVAL_SECONDS", "2"))

NEXT_STEP = {
    "PAYMENT_CONFIRMED": "PROCESSING",
    "PROCESSING": "SHIPPED",
    "SHIPPED": "OUT_FOR_DELIVERY",
    "OUT_FOR_DELIVERY": "DELIVERED",
}
ALLOWED = {"PENDING_PAYMENT": {"PAYMENT_CONFIRMED", "PAYMENT_FAILED", "CANCELLED"}} | {k: {v} for k, v in NEXT_STEP.items()}

bearer = HTTPBearer(auto_error=False)


def advance_due() -> int:
    cutoff = utcnow() - timedelta(seconds=STEP_SECONDS)
    moved = 0
    with SessionLocal() as db, db.begin():
        due = db.scalars(
            select(Order)
            .where(Order.status.in_(NEXT_STEP), Order.updated_at <= cutoff)
            .limit(100)
            .with_for_update(skip_locked=True)
        ).all()
        for order in due:
            now = utcnow()
            order.status = NEXT_STEP[order.status]
            order.updated_at = now
            db.add(StatusHistory(order_id=order.order_id, status=order.status, at=now))
            moved += 1
    return moved


async def sweeper():
    while True:
        await asyncio.sleep(SWEEP_INTERVAL_SECONDS)
        try:
            await asyncio.to_thread(advance_due)
        except Exception:
            log.exception("advancing orders failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    task = asyncio.create_task(sweeper())
    yield
    task.cancel()
    engine.dispose()


app = FastAPI(title="order-status-service", lifespan=lifespan)


def require_internal(x_internal_key: str | None = Header(default=None)) -> None:
    if not x_internal_key or not hmac.compare_digest(x_internal_key.encode(), INTERNAL_API_KEY.encode()):
        raise HTTPException(status_code=403, detail="Forbidden")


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


def load_order(db: Session, order_id: str) -> Order | None:
    return db.scalar(
        select(Order)
        .where(Order.order_id == order_id)
        .options(selectinload(Order.items), selectinload(Order.history))
    )


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/v1/orders", response_model=OrderOut, status_code=201, dependencies=[Depends(require_internal)])
def create_order(body: CreateOrderIn, response: Response, db: Session = Depends(get_db)):
    def existing() -> Order | None:
        return db.scalar(
            select(Order)
            .where(Order.user_id == body.user_id, Order.idempotency_key == body.idempotency_key)
            .options(selectinload(Order.items), selectinload(Order.history))
        )

    found = existing()
    if found:
        response.status_code = 200
        return found

    now = utcnow()
    total = sum((Decimal(str(i.price)) * i.qty for i in body.items), Decimal("0")).quantize(Decimal("0.01"))
    order = Order(
        order_id="ORD-" + secrets.token_hex(6).upper(),
        user_id=body.user_id,
        idempotency_key=body.idempotency_key,
        status="PENDING_PAYMENT",
        total=total,
        shipping_address=body.shipping_address.model_dump(),
        created_at=now,
        updated_at=now,
        items=[
            OrderItem(product_id=i.product_id, title=i.title, image=i.image, price=Decimal(str(i.price)), qty=i.qty)
            for i in body.items
        ],
        history=[StatusHistory(status="PENDING_PAYMENT", at=now)],
    )
    db.add(order)
    try:
        db.commit()
    except IntegrityError:  # a retry with the same key arrived at the same moment
        db.rollback()
        found = existing()
        if not found:
            raise
        response.status_code = 200
        return found
    return load_order(db, order.order_id)


@app.patch("/v1/orders/{order_id}/status", response_model=OrderOut, dependencies=[Depends(require_internal)])
def set_status(body: StatusIn, order_id: str = Path(pattern=ID_PATTERN), db: Session = Depends(get_db)):
    order = load_order(db, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    if order.status == body.status:
        return order  # repeating the same update is safe
    if body.status not in ALLOWED.get(order.status, set()):
        raise HTTPException(status_code=409, detail=f"Cannot go from {order.status} to {body.status}")

    now = utcnow()
    values = {"status": body.status, "updated_at": now}
    if body.payment_id:
        values["payment_id"] = body.payment_id
    # The WHERE on the old status makes two simultaneous updates safe: only one can win.
    result = db.execute(update(Order).where(Order.order_id == order_id, Order.status == order.status).values(**values))
    if result.rowcount != 1:
        db.rollback()
        db.expire_all()
        latest = load_order(db, order_id)
        if latest and latest.status == body.status:  # a simultaneous identical update won
            return latest
        raise HTTPException(status_code=409, detail="Order status changed, try again")
    db.add(StatusHistory(order_id=order_id, status=body.status, at=now))
    db.commit()
    db.expire_all()
    return load_order(db, order_id)


@app.get("/v1/orders", response_model=list[OrderOut])
def list_orders(user_id: str = Depends(current_user_id), db: Session = Depends(get_db)):
    return db.scalars(
        select(Order)
        .where(Order.user_id == user_id)
        .order_by(Order.created_at.desc())
        .limit(100)
        .options(selectinload(Order.items), selectinload(Order.history))
    ).all()


@app.get("/v1/orders/by-key", response_model=OrderOut, dependencies=[Depends(require_internal)])
def get_by_key(user_id: str = Query(pattern=ID_PATTERN), key: str = Query(pattern=KEY_PATTERN), db: Session = Depends(get_db)):
    order = db.scalar(
        select(Order)
        .where(Order.user_id == user_id, Order.idempotency_key == key)
        .options(selectinload(Order.items), selectinload(Order.history))
    )
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return order


@app.get("/v1/orders/{order_id}", response_model=OrderOut)
def get_order(order_id: str = Path(pattern=ID_PATTERN), user_id: str = Depends(current_user_id), db: Session = Depends(get_db)):
    order = load_order(db, order_id)
    if not order or order.user_id != user_id:  # same answer for "not yours" so ids can't be probed
        raise HTTPException(status_code=404, detail="Order not found")
    return order
