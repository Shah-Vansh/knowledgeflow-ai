"""Register, log in, who am I, log out everywhere and delete the account."""
import shutil

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import keyword_index, vectorstore
from app.config import settings
from app.db import iso, User, get_db
from app.google_oauth import NO_PASSWORD, GoogleNotConfigured, disconnect, redeem_login_code, start_login
from app.routes.documents import user_upload_dir
from app.security import (check_password_strength, client_ip, create_access_token, current_user,
                          hash_password, limiter, normalize_email, rate_limit, verify_dummy, verify_password)

router = APIRouter(prefix="/api/auth", tags=["auth"])

# Failed logins allowed per email per 15 minutes, before that email is locked for a while.
LOGIN_FAILURES_ALLOWED = 10
LOCKOUT_WINDOW = 900.0


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=256)


class DeleteConfirm(BaseModel):
    """Your password; accounts made with Google (no password) type their email instead."""
    password: str = Field("", max_length=256)
    confirm_email: str = Field("", max_length=254)


class LoginCodeIn(BaseModel):
    code: str = Field(max_length=100)


def _user_out(user: User) -> dict:
    return {"id": user.id, "email": user.email, "created_at": iso(user.created_at),
            "has_password": user.password_hash != NO_PASSWORD}


def _session(user: User) -> dict:
    token, expires_in = create_access_token(user)
    return {"access_token": token, "token_type": "bearer", "expires_in": expires_in, "user": _user_out(user)}


@router.post("/register", status_code=201)
def register(body: Credentials, request: Request, db: Session = Depends(get_db)):
    rate_limit(f"auth:{client_ip(request)}", settings.RATE_LIMIT_AUTH_PER_MINUTE)
    try:
        email = normalize_email(body.email)
        check_password_strength(body.password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if db.query(User.id).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    user = User(email=email, password_hash=hash_password(body.password))
    db.add(user)
    db.commit()
    return _user_out(user)


@router.post("/login")
def login(body: Credentials, request: Request, db: Session = Depends(get_db)):
    rate_limit(f"auth:{client_ip(request)}", settings.RATE_LIMIT_AUTH_PER_MINUTE)
    email = (body.email or "").strip().lower()
    failures_key = f"login-failures:{email}"
    allowed, retry_after = limiter.peek(failures_key, LOGIN_FAILURES_ALLOWED, window=LOCKOUT_WINDOW)
    if not allowed:
        raise HTTPException(status_code=429, detail="Too many failed logins for this email; try again later",
                            headers={"Retry-After": str(retry_after)})
    user = db.query(User).filter(User.email == email).first()
    if user is None:
        verify_dummy(body.password)              # same work, so timing doesn't reveal unknown emails
        ok = False
    else:
        ok = verify_password(user.password_hash, body.password)
    if not ok:
        limiter.hit(failures_key, LOGIN_FAILURES_ALLOWED, window=LOCKOUT_WINDOW)
        raise HTTPException(status_code=401, detail="Wrong email or password")
    limiter.clear(failures_key)
    return _session(user)


@router.post("/google/start")
def google_sign_in(request: Request, db: Session = Depends(get_db)):
    """"Continue with Google": returns Google's page; it comes back to /api/google/callback."""
    rate_limit(f"auth:{client_ip(request)}", settings.RATE_LIMIT_AUTH_PER_MINUTE)
    try:
        return {"url": start_login(db)}
    except GoogleNotConfigured as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/google/finish")
def google_sign_in_finish(body: LoginCodeIn, request: Request, db: Session = Depends(get_db)):
    """Swaps the one-time code from the Google sign-in for a session token."""
    rate_limit(f"auth:{client_ip(request)}", settings.RATE_LIMIT_AUTH_PER_MINUTE)
    user = redeem_login_code(db, body.code)
    if user is None:
        raise HTTPException(status_code=401, detail="This Google sign-in has expired; please try again")
    return _session(user)


@router.get("/me")
def me(user: User = Depends(current_user)):
    return _user_out(user)


@router.post("/logout-all", status_code=204)
def logout_everywhere(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Every token issued so far stops working."""
    user.token_version += 1
    db.commit()


@router.delete("/me", status_code=204)
def delete_account(body: DeleteConfirm, request: Request, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    """Deletes the account and everything in it: PDFs, their chunks, chats, the Google connection and usage log."""
    rate_limit(f"auth:{client_ip(request)}", settings.RATE_LIMIT_AUTH_PER_MINUTE)
    if user.password_hash == NO_PASSWORD:
        if body.confirm_email.strip().lower() != user.email:
            raise HTTPException(status_code=401, detail="Type your email address exactly to confirm")
    elif not verify_password(user.password_hash, body.password):
        raise HTTPException(status_code=401, detail="Wrong password")
    disconnect(db, user.id)                      # revoke Google access too (best effort)
    vectorstore.delete_user(user.id)
    keyword_index.delete_user(user.id)
    shutil.rmtree(user_upload_dir(user.id), ignore_errors=True)
    db.delete(user)                              # documents, chats, messages and usage rows cascade
    db.commit()
