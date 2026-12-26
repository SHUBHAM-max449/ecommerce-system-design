import logging
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from .models import Inventory, Reservation, ReservationItem

log = logging.getLogger("inventory-service")


class NotFound(Exception):
    def __init__(self, detail):
        super().__init__(str(detail))
        self.detail = detail


class Conflict(Exception):
    def __init__(self, detail):
        super().__init__(str(detail))
        self.detail = detail


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def stock_view(row: Inventory) -> dict:
    return {"product_id": row.product_id, "qty": row.qty, "reserved_qty": row.reserved_qty, "available": row.qty - row.reserved_qty}


def get_stock(db: Session, ids: list[str]) -> list[dict]:
    rows = db.scalars(select(Inventory).where(Inventory.product_id.in_(ids)).order_by(Inventory.product_id)).all()
    return [stock_view(r) for r in rows]


def _shortages(db: Session, wanted: dict[str, int]) -> list[dict]:
    rows = db.scalars(select(Inventory).where(Inventory.product_id.in_(list(wanted)))).all()
    return [
        {"product_id": r.product_id, "requested": wanted[r.product_id], "available": r.qty - r.reserved_qty}
        for r in rows
        if r.qty - r.reserved_qty < wanted[r.product_id]
    ]


def _replay(db: Session, order_id: str, wanted: dict[str, int]) -> Reservation:
    """The order already has a reservation, so a repeated request gets the same answer instead of a second hold."""
    reservation = db.scalar(select(Reservation).where(Reservation.order_id == order_id))
    if {i.product_id: i.qty for i in reservation.items} != wanted:
        raise Conflict("order_id was already used with different items")
    if reservation.status == "RELEASED":
        raise Conflict("The reservation for this order was released or has expired")
    return reservation


def reserve(db: Session, order_id: str, wanted: dict[str, int], hold_seconds: int) -> Reservation:
    """Holds stock for all items or for none of them."""
    product_ids = sorted(wanted)  # a fixed order means two orders can never wait on each other's rows
    known = set(db.scalars(select(Inventory.product_id).where(Inventory.product_id.in_(product_ids))))
    unknown = [p for p in product_ids if p not in known]
    if unknown:
        raise NotFound({"message": "Unknown product", "product_ids": unknown})

    # Claim the order_id first. A concurrent request for the same order waits here, then takes the replay path.
    claimed = db.execute(
        pg_insert(Reservation)
        .values(order_id=order_id, status="HELD", expires_at=utcnow() + timedelta(seconds=hold_seconds))
        .on_conflict_do_nothing(index_elements=["order_id"])
        .returning(Reservation.order_id)
    ).first()
    if claimed is None:
        db.rollback()
        return _replay(db, order_id, wanted)

    for product_id in product_ids:
        # Check and hold in a single statement, so two buyers can never both take the last unit.
        result = db.execute(
            update(Inventory)
            .where(Inventory.product_id == product_id, Inventory.qty - Inventory.reserved_qty >= wanted[product_id])
            .values(reserved_qty=Inventory.reserved_qty + wanted[product_id], updated_at=utcnow())
            .execution_options(synchronize_session=False)
        )
        if result.rowcount == 0:
            db.rollback()  # undoes the claim and every hold made so far
            raise Conflict({"message": "Not enough stock", "short": _shortages(db, wanted)})

    db.add_all(ReservationItem(order_id=order_id, product_id=p, qty=wanted[p]) for p in product_ids)
    db.commit()
    return db.scalar(select(Reservation).where(Reservation.order_id == order_id))


def _locked_reservation(db: Session, order_id: str) -> Reservation:
    reservation = db.scalar(select(Reservation).where(Reservation.order_id == order_id).with_for_update())
    if reservation is None:
        raise NotFound("No reservation for this order")
    return reservation


def _give_back(db: Session, reservation: Reservation, *, sold: bool) -> None:
    for item in sorted(reservation.items, key=lambda i: i.product_id):
        values = {"reserved_qty": Inventory.reserved_qty - item.qty, "updated_at": utcnow()}
        if sold:
            values["qty"] = Inventory.qty - item.qty
        db.execute(
            update(Inventory).where(Inventory.product_id == item.product_id).values(**values).execution_options(synchronize_session=False)
        )


def commit_reservation(db: Session, order_id: str) -> Reservation:
    """Payment succeeded: the held units are now really sold."""
    reservation = _locked_reservation(db, order_id)
    if reservation.status == "COMMITTED":
        return reservation
    if reservation.status == "RELEASED":
        raise Conflict("The reservation was released or has expired")
    _give_back(db, reservation, sold=True)
    reservation.status = "COMMITTED"
    db.commit()
    return reservation


def release_reservation(db: Session, order_id: str) -> Reservation:
    """Payment failed or was abandoned: the held units go back on the shelf."""
    reservation = _locked_reservation(db, order_id)
    if reservation.status == "RELEASED":
        return reservation
    if reservation.status == "COMMITTED":
        raise Conflict("These items were already sold and cannot be released")
    _give_back(db, reservation, sold=False)
    reservation.status = "RELEASED"
    db.commit()
    return reservation


def release_expired(db: Session, batch: int = 100) -> int:
    expired = db.scalars(
        select(Reservation)
        .where(Reservation.status == "HELD", Reservation.expires_at < utcnow())
        .with_for_update(skip_locked=True)  # another sweeper may be working on the same rows
        .limit(batch)
    ).all()
    for reservation in expired:
        _give_back(db, reservation, sold=False)
        reservation.status = "RELEASED"
    db.commit()
    return len(expired)


def set_stock(db: Session, product_id: str, qty: int) -> dict:
    """Sets the total quantity (restock or correction). It cannot go below what is currently held."""
    # RETURNING yields a row only if the insert or update really happened. rowcount is not reliable for upserts.
    changed = db.execute(
        pg_insert(Inventory)
        .values(product_id=product_id, qty=qty, reserved_qty=0)
        .on_conflict_do_update(
            index_elements=["product_id"], set_={"qty": qty, "updated_at": utcnow()}, where=Inventory.reserved_qty <= qty
        )
        .returning(Inventory.product_id)
    ).first()
    if changed is None:
        db.rollback()
        raise Conflict("Quantity is lower than the stock currently reserved")
    db.commit()
    return get_stock(db, [product_id])[0]


def seed_from_products(db: Session, product_service_url: str) -> int:
    """Adds an inventory row, from the product's starting qty, for every product that has none yet."""
    added = 0
    with httpx.Client(timeout=5) as http:
        skip = 0
        while True:
            page = http.get(f"{product_service_url}/v1/product", params={"skip": skip, "limit": 100})
            page.raise_for_status()
            body = page.json()
            for product in body["items"]:
                result = db.execute(
                    pg_insert(Inventory)
                    .values(product_id=product["product_id"], qty=product["qty"], reserved_qty=0)
                    .on_conflict_do_nothing(index_elements=["product_id"])
                    .returning(Inventory.product_id)
                )
                added += 1 if result.first() else 0
            skip += 100
            if skip >= body["total"]:
                break
    db.commit()
    return added
