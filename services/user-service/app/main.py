from contextlib import asynccontextmanager

import jwt
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .db import Base, engine, get_db
from .models import User
from .schemas import LoginIn, RegisterIn, TokenOut, UserOut
from .security import DUMMY_HASH, TOKEN_TTL_SECONDS, create_token, decode_token, hash_password, verify_password


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    yield
    engine.dispose()


app = FastAPI(title="user-service", lifespan=lifespan)
bearer = HTTPBearer(auto_error=False)


def normalize_email(email: str) -> str:
    return email.strip().lower()


def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)
) -> User:
    unauthorized = HTTPException(status_code=401, detail="Not authenticated", headers={"WWW-Authenticate": "Bearer"})
    if credentials is None:
        raise unauthorized
    try:
        claims = decode_token(credentials.credentials)
    except jwt.PyJWTError:
        raise unauthorized
    user = db.get(User, claims["sub"])
    if user is None:
        raise unauthorized
    return user


@app.get("/health")
def health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.post("/v1/user/register", response_model=UserOut, status_code=201)
def register(body: RegisterIn, db: Session = Depends(get_db)):
    email = normalize_email(body.email)
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=409, detail="Email already registered")
    user = User(name=body.name.strip(), email=email, password_hash=hash_password(body.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:  # two registrations for the same email raced past the check above
        db.rollback()
        raise HTTPException(status_code=409, detail="Email already registered")
    return user


@app.post("/v1/user/login", response_model=TokenOut)
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == normalize_email(body.email)))
    valid = verify_password(body.password, user.password_hash if user else DUMMY_HASH)
    if user is None or not valid:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    return {"access_token": create_token(user.user_id, user.email), "expires_in": TOKEN_TTL_SECONDS, "user": user}


@app.get("/v1/user/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user
