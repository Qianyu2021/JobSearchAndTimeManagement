import base64
import binascii
import hashlib
import hmac
import json
import re
import secrets
import time
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_session
from app.models import User

SESSION_COOKIE = "jobpilot_session"
CSRF_HEADER = "X-CSRF-Token"
CSRF_FIELD = "csrf_token"
SESSION_MAX_AGE = 7 * 24 * 60 * 60
FORM_SESSION_MAX_AGE = 15 * 60
_PASSWORD_ITERATIONS = 600_000
_MAX_PASSWORD_BYTES = 1024
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_URLSAFE = re.compile(r"[A-Za-z0-9_-]+")
_DUMMY_HASH = f"pbkdf2_sha256${_PASSWORD_ITERATIONS}${'00' * 16}${'00' * 32}"


def _password_bytes(password: str) -> bytes:
    if not password or len(password) > _MAX_PASSWORD_BYTES:
        raise ValueError("Invalid password length")
    value = password.encode("utf-8")
    if len(value) > _MAX_PASSWORD_BYTES:
        raise ValueError("Invalid password length")
    return value


def hash_password(password: str) -> str:
    value = _password_bytes(password)
    salt = secrets.token_bytes(16)
    derived = hashlib.pbkdf2_hmac("sha256", value, salt, _PASSWORD_ITERATIONS)
    return f"pbkdf2_sha256${_PASSWORD_ITERATIONS}${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        name, rounds, salt_hex, hash_hex = stored.split("$")
        if name != "pbkdf2_sha256":
            return False
        iterations = int(rounds)
        if not 100_000 <= iterations <= 2_000_000:
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
        if len(salt) != 16 or len(expected) != 32:
            return False
        value = _password_bytes(password)
    except (ValueError, TypeError):
        return False
    derived = hashlib.pbkdf2_hmac("sha256", value, salt, iterations)
    return hmac.compare_digest(derived, expected)


def sign_up(session: Session, email: str, password: str) -> User:
    email = email.strip().casefold()
    if len(email) > 254 or not _EMAIL.fullmatch(email):
        raise HTTPException(status_code=422, detail="Enter a valid email address")
    try:
        if len(password) < 12:
            raise ValueError("Password is too short")
        encoded = hash_password(password)
    except ValueError:
        raise HTTPException(
            status_code=422, detail="Use at least 12 characters and at most 1024 bytes"
        ) from None
    try:
        with session.begin():
            row = User(email=email, password_hash=encoded)
            session.add(row)
            session.flush()
    except IntegrityError:
        if session.scalar(select(User.id).where(User.email == email)) is not None:
            raise HTTPException(
                status_code=409, detail="Email is already registered"
            ) from None
        raise
    return row


def log_in(session: Session, email: str, password: str) -> User:
    email = email.strip().casefold()
    row = (
        session.scalar(select(User).where(User.email == email))
        if len(email) <= 254
        else None
    )
    valid = verify_password(password, row.password_hash if row else _DUMMY_HASH)
    if row is None or not valid:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    return row


@dataclass(frozen=True)
class _Session:
    user_id: int | None
    expires_at: int
    nonce: str


def _secret() -> bytes:
    configured = get_settings().session_secret
    if configured is None:
        raise HTTPException(status_code=503, detail="Session secret is not configured")
    secret = configured.get_secret_value().encode("utf-8")
    if len(secret) < 32:
        raise HTTPException(status_code=503, detail="Session secret is not configured")
    return secret


def _now() -> int:
    return int(time.time())


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _decode(value: str) -> bytes:
    if not _URLSAFE.fullmatch(value):
        raise ValueError("Invalid base64url")
    decoded = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    if _encode(decoded) != value:
        raise ValueError("Invalid base64url")
    return decoded


def _mac(domain: bytes, content: bytes) -> bytes:
    return hmac.digest(_secret(), domain + b"\x00" + content, "sha256")


def _set_session(response: Response, user_id: int | None, max_age: int) -> _Session:
    session = _Session(user_id, _now() + max_age, secrets.token_urlsafe(24))
    payload = _encode(
        json.dumps(
            [session.user_id, session.expires_at, session.nonce], separators=(",", ":")
        ).encode("utf-8")
    )
    body = f"v1.{payload}"
    signature = _encode(_mac(b"session", body.encode("ascii")))
    response.set_cookie(
        SESSION_COOKIE,
        f"{body}.{signature}",
        max_age=max_age,
        path="/",
        secure=get_settings().session_cookie_secure,
        httponly=True,
        samesite="lax",
    )
    return session


def _read_session(request: Request) -> _Session | None:
    cookie = request.cookies.get(SESSION_COOKIE)
    if not cookie or len(cookie) > 2048:
        return None
    try:
        version, payload, signature = cookie.split(".")
        if version != "v1":
            return None
        expected = _mac(b"session", f"{version}.{payload}".encode("ascii"))
        if not hmac.compare_digest(_decode(signature), expected):
            return None
        user_id, expiry, nonce = json.loads(_decode(payload))
        if user_id is not None and (type(user_id) is not int or user_id <= 0):
            return None
        if type(expiry) is not int or expiry <= _now():
            return None
        if not isinstance(nonce, str) or len(_decode(nonce)) != 24:
            return None
        return _Session(user_id, expiry, nonce)
    except (ValueError, TypeError, binascii.Error):
        return None


def set_session_cookie(response: Response, user_id: int) -> None:
    if type(user_id) is not int or user_id <= 0:
        raise ValueError("Session must reference a persisted user")
    _set_session(response, user_id, SESSION_MAX_AGE)


def log_out(response: Response) -> None:
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        secure=get_settings().session_cookie_secure,
        httponly=True,
        samesite="lax",
    )


def get_current_user(
    request: Request, session: Annotated[Session, Depends(get_session)]
) -> User:
    signed = _read_session(request)
    if signed is not None and signed.user_id is not None:
        user = session.get(User, signed.user_id)
        if user is not None:
            return user
    raise HTTPException(status_code=401, detail="Sign in required")


def _csrf(session: _Session) -> str:
    return _encode(_mac(b"csrf", session.nonce.encode("ascii")))


def get_csrf_token(request: Request) -> str:
    signed = _read_session(request)
    if signed is None:
        raise HTTPException(status_code=401, detail="A valid session is required")
    return _csrf(signed)


def auth_form_csrf(request: Request, response: Response) -> str:
    signed = _read_session(request)
    if signed is None:
        signed = _set_session(response, None, FORM_SESSION_MAX_AGE)
    return _csrf(signed)


def check_csrf(request: Request, token: str | None = None) -> None:
    signed = _read_session(request)
    supplied = token if token is not None else request.headers.get(CSRF_HEADER)
    if (
        signed is None
        or not supplied
        or len(supplied) != 43
        or not supplied.isascii()
        or not hmac.compare_digest(supplied, _csrf(signed))
    ):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")
