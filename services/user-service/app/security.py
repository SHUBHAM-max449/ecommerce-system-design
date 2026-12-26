import hashlib
import hmac
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone

import jwt

log = logging.getLogger("user-service")

TOKEN_TTL_SECONDS = int(os.getenv("TOKEN_TTL_SECONDS", "3600"))

# Without a configured secret every restart invalidates all tokens. Set JWT_SECRET (shared by all instances) in AWS.
JWT_SECRET = os.getenv("JWT_SECRET")
if not JWT_SECRET:
    JWT_SECRET = secrets.token_urlsafe(32)
    log.warning("JWT_SECRET is not set; using a random secret for this process only")

_N, _R, _P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, digest = stored.split("$")
        candidate = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=len(digest) // 2
        )
    except ValueError:
        return False
    return hmac.compare_digest(candidate.hex(), digest)


# Verified against when the email is unknown, so "no such user" takes as long as "wrong password".
DUMMY_HASH = hash_password(secrets.token_urlsafe(8))


def create_token(user_id: str, email: str) -> str:
    now = datetime.now(timezone.utc)
    claims = {"sub": user_id, "email": email, "iat": now, "exp": now + timedelta(seconds=TOKEN_TTL_SECONDS)}
    return jwt.encode(claims, JWT_SECRET, algorithm="HS256")


def decode_token(token: str) -> dict:
    return jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
