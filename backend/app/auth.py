"""Demo authentication: signed bearer tokens and role checks.

Accounts are rows in the users table and share one password, taken from the
DEMO_PASSWORD environment variable. No password is stored in the code: if the
variable is unset, a random one is generated and logged at startup. The signing key is random per process, so a
restart signs everyone out. Replace with per-user passwords and JWT (architecture.md §10).
"""
import hashlib
import hmac
import logging
import os
import secrets
import time

from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_session
from .models import User

PASSWORD = os.environ.get("DEMO_PASSWORD") or secrets.token_urlsafe(9)
if not os.environ.get("DEMO_PASSWORD"):
    logging.getLogger("uvicorn.error").warning("DEMO_PASSWORD is not set. Password for this run: %s", PASSWORD)
SECRET = secrets.token_bytes(32)
TTL = 8 * 3600

def _sign(payload: str) -> str:
    return hmac.new(SECRET, payload.encode(), hashlib.sha256).hexdigest()


def public(user: User) -> dict:
    data = {"id": user.id, "name": user.name, "email": user.email, "role": user.role,
            "institution": user.institution, "joined": user.joined.isoformat()}
    if user.reviewer:
        data["reviewerId"] = user.reviewer.id
    return data


def login(session: Session, email: str, password: str) -> dict:
    wanted = email.strip().lower().replace("\x00", "")  # PostgreSQL rejects NUL
    user = session.scalar(select(User).where(User.email == wanted))
    if not hmac.compare_digest(password.encode(), PASSWORD.encode()) or not user:
        raise HTTPException(401, "Incorrect email or password.")
    payload = f"{user.id}.{int(time.time()) + TTL}"
    return {"token": f"{payload}.{_sign(payload)}", "user": public(user)}


def current_user(authorization: str = Header(""), session: Session = Depends(get_session)) -> dict:
    token = authorization.removeprefix("Bearer ")
    payload, _, signature = token.rpartition(".")
    if payload and hmac.compare_digest(signature.encode(), _sign(payload).encode()):
        uid, _, expires = payload.partition(".")
        if int(expires) > time.time() and (user := session.get(User, uid)):
            return public(user)
    raise HTTPException(401, "Sign in required")


def require(*roles: str):
    def check(user: dict = Depends(current_user)) -> dict:
        if user["role"] not in roles:
            raise HTTPException(403, "Not allowed for this role")
        return user
    return check
