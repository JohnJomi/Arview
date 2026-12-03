"""Demo authentication: signed bearer tokens and role checks.

Accounts mirror the frontend demo users and share one password, taken from the
DEMO_PASSWORD environment variable. No password is stored in the code: if the
variable is unset, a random one is generated and logged at startup. The signing key is random per process, so a
restart signs everyone out. Replace with the users table and JWT (architecture.md §10).
"""
import hashlib
import hmac
import logging
import os
import secrets
import time

from fastapi import Depends, Header, HTTPException

PASSWORD = os.environ.get("DEMO_PASSWORD") or secrets.token_urlsafe(9)
if not os.environ.get("DEMO_PASSWORD"):
    logging.getLogger("uvicorn.error").warning("DEMO_PASSWORD is not set. Password for this run: %s", PASSWORD)
SECRET = secrets.token_bytes(32)
TTL = 8 * 3600

USERS = {u["id"]: u for u in [
    {"id": "u1", "name": "Priya Raman", "email": "author@demo.org", "role": "author", "institution": "IIM Bangalore", "joined": "2026-08-12"},
    {"id": "u2", "name": "Daniel Okafor", "email": "daniel.okafor@lse.ac.uk", "role": "author", "institution": "London School of Economics", "joined": "2026-09-02"},
    {"id": "u3", "name": "Mei Lin", "email": "mei.lin@nus.edu.sg", "role": "author", "institution": "National University of Singapore", "joined": "2026-09-18"},
    {"id": "u4", "name": "Lucas Becker", "email": "l.becker@wu.ac.at", "role": "author", "institution": "WU Vienna", "joined": "2026-10-05"},
    {"id": "u5", "name": "Sarah Whitfield", "email": "reviewer@demo.org", "role": "reviewer", "institution": "Wharton School", "joined": "2026-07-21", "reviewerId": "r1"},
    {"id": "u7", "name": "Amara Nwosu", "email": "reviewer2@demo.org", "role": "reviewer", "institution": "INSEAD", "joined": "2026-07-25", "reviewerId": "r3"},
    {"id": "u6", "name": "Admin", "email": "admin@demo.org", "role": "admin", "institution": "Editorial Office", "joined": "2026-07-01"},
]}


def _sign(payload: str) -> str:
    return hmac.new(SECRET, payload.encode(), hashlib.sha256).hexdigest()


def login(email: str, password: str) -> dict:
    user = next((u for u in USERS.values() if u["email"].lower() == email.strip().lower()), None)
    if not hmac.compare_digest(password.encode(), PASSWORD.encode()) or not user:
        raise HTTPException(401, "Incorrect email or password.")
    payload = f"{user['id']}.{int(time.time()) + TTL}"
    return {"token": f"{payload}.{_sign(payload)}", "user": user}


def current_user(authorization: str = Header("")) -> dict:
    token = authorization.removeprefix("Bearer ")
    payload, _, signature = token.rpartition(".")
    if payload and hmac.compare_digest(signature.encode(), _sign(payload).encode()):
        uid, _, expires = payload.partition(".")
        if int(expires) > time.time() and uid in USERS:
            return USERS[uid]
    raise HTTPException(401, "Sign in required")


def require(*roles: str):
    def check(user: dict = Depends(current_user)) -> dict:
        if user["role"] not in roles:
            raise HTTPException(403, "Not allowed for this role")
        return user
    return check
