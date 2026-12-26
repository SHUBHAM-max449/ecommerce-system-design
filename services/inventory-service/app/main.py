import asyncio
import hmac
import logging
import os
import re
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from . import stock
from .db import Base, SessionLocal, engine, get_db
from .schemas import ID_PATTERN, OrderRef, ReservationOut, ReserveIn, RestockIn, StockList, StockOut

log = logging.getLogger("inventory-service")

PRODUCT_SERVICE_URL = os.getenv("PRODUCT_SERVICE_URL", "http://127.0.0.1:8001")
HOLD_SECONDS = int(os.getenv("HOLD_SECONDS", "900"))  # a stock hold lasts 15 minutes
SWEEP_INTERVAL_SECONDS = int(os.getenv("SWEEP_INTERVAL_SECONDS", "30"))

# reserve, commit, release and restock are for other services only. They must send this key.
INTERNAL_API_KEY = os.getenv("INTERNAL_API_KEY")
if not INTERNAL_API_KEY:
    raise RuntimeError("INTERNAL_API_KEY must be set")

ID_RE = re.compile(ID_PATTERN)


def seed() -> int:
    with SessionLocal() as db:
        return stock.seed_from_products(db, PRODUCT_SERVICE_URL)


def sweep() -> int:
    with SessionLocal() as db:
        return stock.release_expired(db)


async def sweeper():
    while True:
        await asyncio.sleep(SWEEP_INTERVAL_SECONDS)
        try:
            released = await asyncio.to_thread(sweep)
            if released:
                log.info("released %d expired stock holds", released)
        except Exception:
            log.exception("sweeping expired holds failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    try:
        added = await asyncio.to_thread(seed)
        log.info("inventory seeded for %d new products", added)
    except Exception as error:  # product-service may be down; POST /v1/inventory/sync can be called later
        log.warning("could not seed inventory from product-service: %s", error)
    task = asyncio.create_task(sweeper())
    yield
    task.cancel()
    engine.dispose()


app = FastAPI(title="inventory-service", lifespan=lifespan)


def require_internal(x_internal_key: str | None = Header(default=None)) -> None:
    if not x_internal_key or not hmac.compare_digest(x_internal_key.encode(), INTERNAL_API_KEY.encode()):
        raise HTTPException(status_code=403, detail="Forbidden")


def reservation_view(reservation) -> dict:
    return {
        "order_id": reservation.order_id,
        "status": reservation.status,
        "expires_at": reservation.expires_at,
        "items": [{"product_id": i.product_id, "qty": i.qty} for i in reservation.items],
    }


def translate(error: Exception) -> HTTPException:
    if isinstance(error, stock.NotFound):
        return HTTPException(status_code=404, detail=error.detail)
    return HTTPException(status_code=409, detail=error.detail)


@app.get("/health")
def health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/v1/inventory", response_model=StockList)
def read_stock(ids: str = Query(max_length=2000), db: Session = Depends(get_db)):
    wanted = sorted({i for i in ids.split(",") if i})
    if not wanted or len(wanted) > 100 or not all(ID_RE.match(i) for i in wanted):
        raise HTTPException(status_code=422, detail="ids must be 1 to 100 comma-separated product ids")
    return {"items": stock.get_stock(db, wanted)}


@app.put("/v1/inventory/{product_id}", response_model=StockOut, dependencies=[Depends(require_internal)])
def restock(body: RestockIn, product_id: str = Path(pattern=ID_PATTERN), db: Session = Depends(get_db)):
    try:
        return stock.set_stock(db, product_id, body.qty)
    except stock.Conflict as error:
        raise translate(error)


@app.post("/v1/inventory/sync", dependencies=[Depends(require_internal)])
def sync(db: Session = Depends(get_db)):
    return {"added": stock.seed_from_products(db, PRODUCT_SERVICE_URL)}


@app.post("/v1/inventory/reserve", response_model=ReservationOut, dependencies=[Depends(require_internal)])
def reserve(body: ReserveIn, db: Session = Depends(get_db)):
    wanted = {i.product_id: i.qty for i in body.items}
    try:
        return reservation_view(stock.reserve(db, body.order_id, wanted, HOLD_SECONDS))
    except (stock.NotFound, stock.Conflict) as error:
        raise translate(error)


@app.post("/v1/inventory/commit", response_model=ReservationOut, dependencies=[Depends(require_internal)])
def commit(body: OrderRef, db: Session = Depends(get_db)):
    try:
        return reservation_view(stock.commit_reservation(db, body.order_id))
    except (stock.NotFound, stock.Conflict) as error:
        raise translate(error)


@app.post("/v1/inventory/release", response_model=ReservationOut, dependencies=[Depends(require_internal)])
def release(body: OrderRef, db: Session = Depends(get_db)):
    try:
        return reservation_view(stock.release_reservation(db, body.order_id))
    except (stock.NotFound, stock.Conflict) as error:
        raise translate(error)
