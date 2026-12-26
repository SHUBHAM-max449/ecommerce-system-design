import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (CheckConstraint("amount > 0", name="payments_amount_positive"),)

    payment_id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: "pay_" + uuid.uuid4().hex[:24])
    # UNIQUE: this constraint is what makes charging idempotent, even when two requests arrive together.
    order_id: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    status: Mapped[str] = mapped_column(String(16))  # PENDING, SUCCESS or FAILED
    failure_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    gateway_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Only the last 4 digits are kept. The full card number is never stored or logged.
    card_last4: Mapped[str] = mapped_column(String(4))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)
