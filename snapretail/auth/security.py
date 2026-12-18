"""
auth/security.py
Password hashing and JWT session helpers.

- Admin passwords are hashed with bcrypt (via passlib) — never stored
  or logged in plaintext.
- Admin sessions are short-lived JWTs stored in an HttpOnly cookie.
- Customer "sessions" are NOT accounts (no password): the brief asks
  for a lightweight profile (name/age/gender) that survives the
  customer's visit. We still sign it as a JWT so the frontend can't
  tamper with the stored customer_id / age / gender between requests.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

import bcrypt
import jwt

from config import settings
from utils.logger import get_logger

logger = get_logger("auth")

# bcrypt has a hard 72-byte input limit; longer passwords are truncated
# at the byte level before hashing (documented bcrypt behaviour, not a
# bug we're working around — just being explicit about it).
_BCRYPT_MAX_BYTES = 72


# ----------------------------------------------------------------------
# Password hashing (bcrypt, via the `bcrypt` package directly)
# ----------------------------------------------------------------------
def hash_password(plain_password: str) -> str:
    raw = plain_password.encode("utf-8")[:_BCRYPT_MAX_BYTES]
    hashed = bcrypt.hashpw(raw, bcrypt.gensalt(rounds=12))
    return hashed.decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        raw = plain_password.encode("utf-8")[:_BCRYPT_MAX_BYTES]
        return bcrypt.checkpw(raw, password_hash.encode("utf-8"))
    except Exception:
        # Malformed hash, encoding issue, etc. Never raise from a login check.
        logger.warning("Password verification raised unexpectedly")
        return False


# ----------------------------------------------------------------------
# Admin JWT session
# ----------------------------------------------------------------------
@dataclass
class AdminPrincipal:
    admin_id: int
    username: str


def create_admin_token(admin_id: int, username: str) -> str:
    now = int(time.time())
    payload = {
        "sub": str(admin_id),
        "username": username,
        "role": "admin",
        "iat": now,
        "exp": now + settings.admin_auth.token_expiry_minutes * 60,
    }
    return jwt.encode(payload, settings.admin_auth.jwt_secret, algorithm=settings.admin_auth.jwt_algorithm)


def decode_admin_token(token: str) -> Optional[AdminPrincipal]:
    try:
        payload = jwt.decode(
            token,
            settings.admin_auth.jwt_secret,
            algorithms=[settings.admin_auth.jwt_algorithm],
        )
    except jwt.PyJWTError:
        return None

    if payload.get("role") != "admin":
        return None

    try:
        return AdminPrincipal(admin_id=int(payload["sub"]), username=payload["username"])
    except (KeyError, ValueError, TypeError):
        return None


# ----------------------------------------------------------------------
# Fashion designer JWT session
# ----------------------------------------------------------------------
@dataclass
class DesignerPrincipal:
    designer_id: int
    username: str


def create_designer_token(designer_id: int, username: str) -> str:
    now = int(time.time())
    payload = {
        "sub": str(designer_id),
        "username": username,
        "role": "designer",
        "iat": now,
        "exp": now + settings.admin_auth.token_expiry_minutes * 60,
    }
    return jwt.encode(payload, settings.admin_auth.jwt_secret, algorithm=settings.admin_auth.jwt_algorithm)


def decode_designer_token(token: str) -> Optional[DesignerPrincipal]:
    try:
        payload = jwt.decode(
            token,
            settings.admin_auth.jwt_secret,
            algorithms=[settings.admin_auth.jwt_algorithm],
        )
    except jwt.PyJWTError:
        return None
    if payload.get("role") != "designer":
        return None
    try:
        return DesignerPrincipal(designer_id=int(payload["sub"]), username=payload["username"])
    except (KeyError, ValueError, TypeError):
        return None


# ----------------------------------------------------------------------
# Customer session JWT (no password — just a signed profile)
# ----------------------------------------------------------------------
@dataclass
class CustomerPrincipal:
    customer_id: int
    name: str
    age: int
    gender: str


def create_customer_token(customer_id: int, name: str, age: int, gender: str) -> str:
    now = int(time.time())
    payload = {
        "sub": str(customer_id),
        "name": name,
        "age": age,
        "gender": gender,
        "role": "customer",
        "iat": now,
        "exp": now + settings.customer_session.token_expiry_minutes * 60,
    }
    return jwt.encode(payload, settings.customer_session.jwt_secret, algorithm=settings.customer_session.jwt_algorithm)


def decode_customer_token(token: str) -> Optional[CustomerPrincipal]:
    try:
        payload = jwt.decode(
            token,
            settings.customer_session.jwt_secret,
            algorithms=[settings.customer_session.jwt_algorithm],
        )
    except jwt.PyJWTError:
        return None

    if payload.get("role") != "customer":
        return None

    try:
        return CustomerPrincipal(
            customer_id=int(payload["sub"]),
            name=payload["name"],
            age=int(payload["age"]),
            gender=payload["gender"],
        )
    except (KeyError, ValueError, TypeError):
        return None
