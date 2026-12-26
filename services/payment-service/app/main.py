import os
import re
from contextlib import asynccontextmanager

import jwt
from fastapi import Depends, FastAPI, HTTPException, Path, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import gateway
from .db import Base, engine, get_db
from .models import Payment
from .schemas import PaymentIn, PaymentOut

# Tokens are issued by user-service; this service only verifies them, so the secret must be the same.
JWT_SECRET = os.getenv("JWT_SECRET")
if not JWT_SECRET:
    raise RuntimeError("JWT_SECRET must be set and match user-service")

bearer = HTTPBearer(auto_error=False)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    yield
    engine.dispose()


app = FastAPI(title="payment-service", lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # FastAPI's default 422 body echoes the submitted values, which here would include the card number.
    detail = [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": detail})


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


@app.get("/health")
def health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.post("/v1/payment", response_model=PaymentOut, status_code=201)
def create_payment(
    body: PaymentIn,
    response: Response,
    user_id: str = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    """Charges an order once. Sending the same order_id again returns the first result (HTTP 200)."""
    digits = body.card_number.replace(" ", "")

    # Step 1: claim the order_id. The UNIQUE constraint lets only one request get past this point.
    payment = Payment(
        order_id=body.order_id,
        user_id=user_id,
        amount=body.amount,
        currency=body.currency,
        status="PENDING",
        card_last4=digits[-4:],
    )
    db.add(payment)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(Payment).where(Payment.order_id == body.order_id))
        if existing is None or existing.user_id != user_id:
            raise HTTPException(status_code=409, detail="order_id is already in use")
        if existing.amount != body.amount or existing.currency != body.currency:
            raise HTTPException(status_code=409, detail="order_id was already used with different details")
        response.status_code = 200
        return existing

    # Step 2: only the request that claimed the order_id reaches the gateway.
    result = gateway.charge(digits, idempotency_key=body.order_id)
    payment.status = result.status
    payment.gateway_ref = result.reference
    payment.failure_reason = result.failure_reason
    db.commit()
    return payment


@app.get("/v1/payment/{order_id}", response_model=PaymentOut)
def get_payment(
    order_id: str = Path(pattern=r"^[A-Za-z0-9_-]{1,64}$"),
    user_id: str = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    payment = db.scalar(select(Payment).where(Payment.order_id == order_id, Payment.user_id == user_id))
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    return payment
