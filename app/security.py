"""Passwords, login tokens (JWT), the current user, rate limits and encryption of Google tokens."""
import base64
import hashlib
import math
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Deque, Dict, Optional, Tuple

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.config import settings
from app.db import User, get_db

JWT_ALGORITHM = "HS256"
_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=1)   # Argon2id
_DUMMY_HASH = _hasher.hash("dummy-password-for-equal-timing")


# ------------------------------------------------------------------ passwords

def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(stored_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def verify_dummy(password: str) -> None:
    """Same hashing work for an unknown email, so login time doesn't reveal which emails exist."""
    verify_password(_DUMMY_HASH, password)


def normalize_email(email: str) -> str:
    email = (email or "").strip().lower()
    if len(email) > 254 or email.count("@") != 1 or "." not in email.split("@")[1] or " " in email:
        raise ValueError("Enter a valid email address")
    return email


def check_password_strength(password: str) -> None:
    if len(password) < settings.PASSWORD_MIN_LENGTH:
        raise ValueError(f"Password must be at least {settings.PASSWORD_MIN_LENGTH} characters")
    if len(password) > 256:
        raise ValueError("Password is too long")


# ------------------------------------------------------------------ JWT

def _secret() -> str:
    secret = settings.JWT_SECRET
    if len(secret) < 32:
        raise HTTPException(status_code=500, detail="Server misconfigured: JWT_SECRET must be at least 32 characters")
    return secret


def create_access_token(user: User) -> Tuple[str, int]:
    now = datetime.now(timezone.utc)
    expires = now + timedelta(minutes=settings.JWT_EXPIRE_MINUTES)
    claims = {"sub": str(user.id), "ver": user.token_version, "iat": now, "exp": expires}
    return jwt.encode(claims, _secret(), algorithm=JWT_ALGORITHM), settings.JWT_EXPIRE_MINUTES * 60


def _unauthorized(detail: str = "Not signed in") -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """The signed-in user from the Authorization: Bearer token, or 401."""
    header = request.headers.get("authorization") or ""
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise _unauthorized()
    try:
        claims = jwt.decode(token.strip(), _secret(), algorithms=[JWT_ALGORITHM],
                            options={"require": ["sub", "exp", "iat"]})
        user_id = int(claims["sub"])
        version = int(claims.get("ver", 0))
    except (jwt.PyJWTError, ValueError, TypeError):
        raise _unauthorized("Invalid or expired token")
    user = db.get(User, user_id)
    if user is None or user.token_version != version:
        raise _unauthorized("Invalid or expired token")
    request.state.user_id = user.id
    return user


# ------------------------------------------------------------------ rate limits

class RateLimiter:
    """In-memory sliding window per key (per process; fine for one server)."""

    def __init__(self, window: float = 60.0):
        self.window = window
        self._hits: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def _check(self, key: str, limit: int, window: float, record: bool) -> Tuple[bool, int]:
        now = time.monotonic()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= now - window:
                hits.popleft()
            if len(hits) >= limit:
                return False, max(1, math.ceil(hits[0] + window - now))
            if record:
                hits.append(now)
            if len(self._hits) > 50_000:
                self._hits = {k: v for k, v in self._hits.items() if v and v[-1] > now - 900}
            return True, 0

    def hit(self, key: str, limit: int, window: Optional[float] = None) -> Tuple[bool, int]:
        """Counts one request; (False, retry_after) when the limit is already reached."""
        return self._check(key, limit, window or self.window, record=True)

    def peek(self, key: str, limit: int, window: Optional[float] = None) -> Tuple[bool, int]:
        """Like hit, without counting (used to check a lockout before trying a password)."""
        return self._check(key, limit, window or self.window, record=False)

    def clear(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()


def rate_limit(key: str, limit: int) -> None:
    allowed, retry_after = limiter.hit(key, limit)
    if not allowed:
        raise HTTPException(status_code=429, detail="Too many requests; try again shortly",
                            headers={"Retry-After": str(retry_after)})


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


# ------------------------------------------------------------------ Google token encryption

def _fernet() -> Fernet:
    # A key derived from JWT_SECRET: Google tokens at rest are unreadable without the server's secret.
    key = hashlib.sha256(("google-tokens:" + _secret()).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_text(plain: str) -> str:
    return _fernet().encrypt(plain.encode()).decode()


def decrypt_text(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        raise ValueError("Stored Google tokens can't be decrypted (was JWT_SECRET changed?)")


def security_problems() -> list:
    """Configuration problems that make the server unsafe to run."""
    problems = []
    if len(settings.JWT_SECRET) < 32:
        problems.append("JWT_SECRET must be at least 32 random characters")
    if settings.google_configured and len(settings.MCP_SHARED_SECRET) < 16:
        problems.append("MCP_SHARED_SECRET must be at least 16 random characters when Google is configured")
    return problems
