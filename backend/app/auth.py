"""Accounts: per-user password hashes, signed session tokens, lockout, and one-time set-password links.

Passwords are hashed with scrypt (standard library, so no new dependency) and never stored or logged in clear.
A session token is a signed `user.expiry.passwordstamp`: changing a password, or deactivating the account,
ends every session that was open. The signing key is AUTH_SECRET (required in production); without it a
random key is used, so a restart signs everyone out, which is only acceptable for development.

Demo accounts: outside production, seed.py gives every demo user DEMO_PASSWORD (or a random one logged at
startup). Production refuses demo data.

Throttling: five wrong passwords lock that account for 15 minutes, and an address that fails ten times in
five minutes is refused for the rest of the window. The address limiter lives in this process's memory, so
behind several workers or a proxy it must be repeated at the proxy (see STATUS.md, deployment).
"""
import base64
import hashlib
import hmac
import logging
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

from fastapi import Depends, Header, HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import config
from .db import get_session
from .models import AuthToken, User

PASSWORD = os.environ.get("DEMO_PASSWORD") or secrets.token_urlsafe(9)
if not os.environ.get("DEMO_PASSWORD") and config.APP_ENV != "production":
    logging.getLogger("uvicorn.error").warning("DEMO_PASSWORD is not set. Password for this run: %s", PASSWORD)
SECRET = config.AUTH_SECRET.encode() if config.AUTH_SECRET else secrets.token_bytes(32)
TTL = 8 * 3600
LINK_TTL = timedelta(hours=72)

MIN_PASSWORD, MAX_PASSWORD = 10, 128
MAX_FAILURES, LOCK_FOR = 5, timedelta(minutes=15)
IP_FAILURES, IP_WINDOW = 10, 300.0
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")

# -- passwords --------------------------------------------------------------------------------------------
_N, _R, _P = 2 ** 14, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32, maxmem=64 * 1024 * 1024)
    return "$".join(["scrypt", str(_N), str(_R), str(_P), base64.b64encode(salt).decode(), base64.b64encode(digest).decode()])


def verify_password(password: str, stored: str | None) -> bool:
    """Constant work whether or not the account or hash exists, so timing does not reveal which emails are registered."""
    try:
        scheme, n, r, p, salt, digest = (stored or DUMMY_HASH).split("$")
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                                dklen=len(expected), maxmem=64 * 1024 * 1024)
        return scheme == "scrypt" and stored is not None and hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


DUMMY_HASH = hash_password(secrets.token_urlsafe(12))


def check_new_password(password: str, email: str = "") -> None:
    if len(password) < MIN_PASSWORD:
        raise HTTPException(422, f"Use at least {MIN_PASSWORD} characters for the password")
    if len(password) > MAX_PASSWORD:
        raise HTTPException(422, f"Use at most {MAX_PASSWORD} characters for the password")
    if "\x00" in password:
        raise HTTPException(422, "The password contains a character that is not allowed")
    if email and password.strip().lower() == email.strip().lower():
        raise HTTPException(422, "The password must not be your email address")


# -- throttling by address ---------------------------------------------------------------------------------
class Throttle:
    def __init__(self, limit: int, window: float):
        self.limit, self.window, self._hits, self._lock = limit, window, defaultdict(deque), threading.Lock()

    def _trim(self, key: str, now: float) -> deque:
        hits = self._hits[key]
        while hits and now - hits[0] > self.window:
            hits.popleft()
        if not hits:
            self._hits.pop(key, None)
        return hits

    def blocked(self, key: str) -> bool:
        with self._lock:
            return len(self._trim(key, time.monotonic())) >= self.limit

    def hit(self, key: str) -> None:
        with self._lock:
            now = time.monotonic()
            self._trim(key, now)
            self._hits[key].append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


login_failures = Throttle(IP_FAILURES, IP_WINDOW)
registrations = Throttle(10, 3600.0)


def too_many() -> HTTPException:
    return HTTPException(429, "Too many attempts. Wait a few minutes and try again.")


# -- sessions ----------------------------------------------------------------------------------------------
def _sign(payload: str) -> str:
    return hmac.new(SECRET, payload.encode(), hashlib.sha256).hexdigest()


def _stamp(user: User) -> str:
    """Changes whenever the password does, which ends the sessions that were open."""
    return hashlib.sha256((user.password_hash or "").encode()).hexdigest()[:12]


def public(user: User) -> dict:
    data = {"id": user.id, "name": user.name, "email": user.email, "role": user.role,
            "institution": user.institution, "joined": user.joined.isoformat()}
    if user.reviewer:
        data["reviewerId"] = user.reviewer.id
    return data


def session_for(user: User) -> dict:
    payload = f"{user.id}.{int(time.time()) + TTL}.{_stamp(user)}"
    return {"token": f"{payload}.{_sign(payload)}", "user": public(user)}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def normalise_email(email: str) -> str:
    return email.strip().lower().replace("\x00", "")  # PostgreSQL rejects NUL


def login(session: Session, email: str, password: str, ip: str = "") -> dict:
    if ip and login_failures.blocked(ip):
        raise too_many()
    user = session.scalar(select(User).where(User.email == normalise_email(email)).with_for_update())
    if user and user.locked_until and user.locked_until > _now():
        raise too_many()
    # Always do the hashing work, so an unknown email takes as long as a wrong password.
    ok = verify_password(password, user.password_hash if user else None)
    if not user or not ok:
        if ip:
            login_failures.hit(ip)
        if user:
            user.failed_logins += 1
            if user.failed_logins >= MAX_FAILURES:
                user.locked_until, user.failed_logins = _now() + LOCK_FOR, 0
            session.commit()
        raise HTTPException(401, "Incorrect email or password.")
    if not user.active:
        raise HTTPException(403, "This account has been deactivated. Contact the editorial office.")
    if user.failed_logins or user.locked_until:  # nothing to write on an ordinary sign-in
        user.failed_logins, user.locked_until = 0, None
        session.commit()
    return session_for(user)


def current_user(authorization: str = Header(""), session: Session = Depends(get_session)) -> dict:
    token = authorization.removeprefix("Bearer ")
    payload, _, signature = token.rpartition(".")
    if payload and hmac.compare_digest(signature.encode(), _sign(payload).encode()):
        uid, _, rest = payload.partition(".")
        expires, _, stamp = rest.partition(".")
        user = session.get(User, uid) if expires.isdigit() and int(expires) > time.time() else None
        if user and user.active and hmac.compare_digest(stamp.encode(), _stamp(user).encode()):
            return public(user)
    raise HTTPException(401, "Sign in required")


def require(*roles: str):
    def check(user: dict = Depends(current_user)) -> dict:
        if user["role"] not in roles:
            raise HTTPException(403, "Not allowed for this role")
        return user
    return check


# -- creating accounts and links ----------------------------------------------------------------------------
def new_user_id() -> str:
    return "u" + secrets.token_hex(6)


def register_author(session: Session, *, name: str, email: str, institution: str, password: str, ip: str = "") -> dict:
    """Self-service sign-up. Authors only: reviewers and admins are invited by an admin."""
    if ip and registrations.blocked(ip):
        raise too_many()
    email, name, institution = normalise_email(email), name.strip(), institution.strip()
    if not name or not institution:
        raise HTTPException(422, "Name and institution are required")
    if not EMAIL.match(email):
        raise HTTPException(422, "Enter a valid email address")
    check_new_password(password, email)
    if ip:
        registrations.hit(ip)
    if session.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "An account with this email already exists. Sign in instead.")
    user = User(id=new_user_id(), email=email, name=name, role="author", institution=institution,
                joined=_now().date(), password_hash=hash_password(password))
    session.add(user)
    session.commit()
    return session_for(user)


def issue_link(session: Session, user: User, purpose: str) -> str:
    """A fresh one-time token for `user`. Earlier unused links stop working. Returned once; only its hash is kept."""
    now = _now()
    session.execute(update(AuthToken).where(AuthToken.user_id == user.id, AuthToken.used_at.is_(None))
                    .values(used_at=now))
    token = secrets.token_urlsafe(32)
    session.add(AuthToken(user_id=user.id, token_hash=hashlib.sha256(token.encode()).hexdigest(), purpose=purpose,
                          created_at=now, expires_at=now + LINK_TTL))
    return token


def set_password_with_link(session: Session, token: str, password: str) -> dict:
    row = session.scalar(select(AuthToken).where(
        AuthToken.token_hash == hashlib.sha256(token.encode()).hexdigest()).with_for_update())
    if not row or row.used_at or row.expires_at <= _now():
        raise HTTPException(400, "This link has expired or was already used. Ask the editorial office for a new one.")
    user = session.get(User, row.user_id)
    if not user.active:
        raise HTTPException(403, "This account has been deactivated. Contact the editorial office.")
    check_new_password(password, user.email)
    user.password_hash, user.failed_logins, user.locked_until = hash_password(password), 0, None
    row.used_at = _now()
    session.commit()
    return session_for(user)


def change_password(session: Session, user_id: str, current: str, new: str) -> dict:
    user = session.get(User, user_id, with_for_update=True)
    if not verify_password(current, user.password_hash):
        raise HTTPException(403, "The current password is not correct")
    check_new_password(new, user.email)
    user.password_hash = hash_password(new)
    session.commit()
    return session_for(user)  # a new token: this session stays signed in, the others end
