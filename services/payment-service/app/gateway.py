"""Stand-in for a real payment gateway such as Stripe. Swap this module out to go live."""

import hashlib
from dataclasses import dataclass


@dataclass
class ChargeResult:
    status: str  # SUCCESS or FAILED
    reference: str
    failure_reason: str | None = None


def charge(card_digits: str, idempotency_key: str) -> ChargeResult:
    # A real gateway also returns the same charge for the same idempotency key.
    reference = "mock_" + hashlib.sha256(idempotency_key.encode()).hexdigest()[:16]
    # Test rule: a card number ending in 0000 is declined.
    if card_digits.endswith("0000"):
        return ChargeResult("FAILED", reference, "card_declined")
    return ChargeResult("SUCCESS", reference)
