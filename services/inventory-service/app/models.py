from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Inventory(Base):
    """Stock per product. available = qty - reserved_qty."""

    __tablename__ = "inventory"
    # The database refuses any write that would break these, even if the application code has a bug.
    __table_args__ = (
        CheckConstraint("qty >= 0", name="inventory_qty_non_negative"),
        CheckConstraint("reserved_qty >= 0", name="inventory_reserved_non_negative"),
        CheckConstraint("reserved_qty <= qty", name="inventory_reserved_within_qty"),
    )

    product_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    qty: Mapped[int] = mapped_column(Integer)
    reserved_qty: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class Reservation(Base):
    """One stock hold per order. The primary key makes reserving idempotent."""

    __tablename__ = "reservations"
    __table_args__ = (Index("ix_reservations_status_expires", "status", "expires_at"),)

    order_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(16))  # HELD, COMMITTED or RELEASED
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    items: Mapped[list["ReservationItem"]] = relationship(lazy="selectin", cascade="all, delete-orphan")


class ReservationItem(Base):
    __tablename__ = "reservation_items"
    __table_args__ = (CheckConstraint("qty > 0", name="reservation_items_qty_positive"),)

    order_id: Mapped[str] = mapped_column(ForeignKey("reservations.order_id", ondelete="CASCADE"), primary_key=True)
    product_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    qty: Mapped[int] = mapped_column(Integer)
