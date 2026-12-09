"""Connecting a user's Google account (OAuth 2.0 with PKCE) and handing out fresh access tokens.

The app keeps the tokens (encrypted). The MCP server never stores anything: for each call
it receives a short-lived access token and uses it to talk to Gmail, Docs, Drive and Sheets.
"""
import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.config import settings
from app.db import GoogleAccount, GoogleLoginState, LoginCode, OAuthState, User
from app.security import decrypt_text, encrypt_text, normalize_email

SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/gmail.readonly",        # search and read emails
    "https://www.googleapis.com/auth/gmail.compose",         # create drafts (never sends)
    "https://www.googleapis.com/auth/documents",             # read, create and edit Docs
    "https://www.googleapis.com/auth/spreadsheets.readonly", # read Sheets
    "https://www.googleapis.com/auth/drive.metadata.readonly",  # find Docs and Sheets by title
]
STATE_TTL = timedelta(minutes=10)
LOGIN_CODE_TTL = timedelta(minutes=2)
# Stored as the password hash of accounts made with "Continue with Google". It is not a valid
# Argon2 hash, so no password ever matches it: these accounts can only sign in with Google.
NO_PASSWORD = "!google-sign-in"


class GoogleNotConnected(RuntimeError):
    def __init__(self, message: str = "Your Google account is not connected. Use \"Connect Google Account\" first."):
        super().__init__(message)


class GoogleNotConfigured(RuntimeError):
    def __init__(self):
        super().__init__("Google isn't set up on this server (GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET are missing).")


def _client_config() -> dict:
    if not settings.google_configured:
        raise GoogleNotConfigured()
    return {"web": {
        "client_id": settings.GOOGLE_CLIENT_ID,
        "client_secret": settings.GOOGLE_CLIENT_SECRET,
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
        "redirect_uris": [settings.GOOGLE_REDIRECT_URI],
    }}


def _flow(state: Optional[str] = None):
    from google_auth_oauthlib.flow import Flow

    return Flow.from_client_config(_client_config(), scopes=SCOPES, state=state,
                                   redirect_uri=settings.GOOGLE_REDIRECT_URI)


def start_connect(db: Session, user_id: int) -> str:
    """The Google consent-screen URL for this user. The state ties the callback to the user."""
    db.query(OAuthState).filter(OAuthState.created_at < datetime.now(timezone.utc) - STATE_TTL).delete()
    state = secrets.token_urlsafe(32)
    flow = _flow(state)
    flow.code_verifier = secrets.token_urlsafe(64)            # PKCE
    url, _ = flow.authorization_url(access_type="offline", prompt="consent", include_granted_scopes="false")
    db.add(OAuthState(state=state, user_id=user_id, code_verifier=flow.code_verifier))
    db.commit()
    return url


def finish_connect(db: Session, state: str, code: str) -> int:
    """Exchanges the code from Google's redirect for tokens and stores them. Returns the user id."""
    pending = db.get(OAuthState, state)
    if pending is None:
        raise ValueError("This Google sign-in link has expired; start again")
    created = pending.created_at if pending.created_at.tzinfo else pending.created_at.replace(tzinfo=timezone.utc)
    db.delete(pending)
    db.commit()
    if created < datetime.now(timezone.utc) - STATE_TTL:
        raise ValueError("This Google sign-in link has expired; start again")

    flow = _flow(state)
    flow.code_verifier = pending.code_verifier
    flow.fetch_token(code=code)
    credentials = flow.credentials
    google_email = _email_of(credentials)
    save_credentials(db, pending.user_id, credentials, google_email)
    return pending.user_id


def _profile_of(credentials) -> dict:
    """The signed-in Google user's email and whether Google has verified it."""
    try:
        from googleapiclient.discovery import build

        return build("oauth2", "v2", credentials=credentials, cache_discovery=False).userinfo().get().execute()
    except Exception:
        return {}


def _email_of(credentials) -> str:
    return _profile_of(credentials).get("email", "")


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


# ------------------------------------------------------------------ "Continue with Google" sign-in

def start_login(db: Session) -> str:
    """The Google page for signing in. It asks for the same permissions as Connect Google Account,
    so one click both signs you in and connects Gmail and Docs."""
    db.query(GoogleLoginState).filter(GoogleLoginState.created_at < datetime.now(timezone.utc) - STATE_TTL).delete()
    state = secrets.token_urlsafe(32)
    flow = _flow(state)
    flow.code_verifier = secrets.token_urlsafe(64)            # PKCE
    url, _ = flow.authorization_url(access_type="offline", prompt="select_account consent",
                                    include_granted_scopes="false")
    db.add(GoogleLoginState(state=state, code_verifier=flow.code_verifier))
    db.commit()
    return url


def is_login_state(db: Session, state: str) -> bool:
    return db.get(GoogleLoginState, state) is not None


def finish_login(db: Session, state: str, code: str) -> str:
    """Signs in (or creates) the user with the Google account's verified email and stores the Google
    tokens. Returns a one-time code that the page swaps for a session token."""
    pending = db.get(GoogleLoginState, state)
    if pending is None:
        raise ValueError("This Google sign-in link has expired; start again")
    created, verifier = _aware(pending.created_at), pending.code_verifier
    db.delete(pending)
    db.commit()
    if created < datetime.now(timezone.utc) - STATE_TTL:
        raise ValueError("This Google sign-in link has expired; start again")

    flow = _flow(state)
    flow.code_verifier = verifier
    flow.fetch_token(code=code)
    credentials = flow.credentials
    profile = _profile_of(credentials)
    if not profile.get("email") or not profile.get("verified_email"):
        raise ValueError("Google did not give a verified email address")
    email = normalize_email(profile["email"])

    user = db.query(User).filter(User.email == email).first()
    if user is None:                       # first time: make the account
        user = User(email=email, password_hash=NO_PASSWORD)
        db.add(user)
        db.commit()
    save_credentials(db, user.id, credentials, email)

    db.query(LoginCode).filter(LoginCode.created_at < datetime.now(timezone.utc) - LOGIN_CODE_TTL).delete()
    login_code = secrets.token_urlsafe(32)
    db.add(LoginCode(code_hash=_hash_code(login_code), user_id=user.id))
    db.commit()
    return login_code


def redeem_login_code(db: Session, login_code: str) -> Optional[User]:
    """The user for a one-time code from finish_login. Each code works once, within 2 minutes."""
    row = db.get(LoginCode, _hash_code(login_code or ""))
    if row is None:
        return None
    user_id, created = row.user_id, _aware(row.created_at)
    db.delete(row)
    db.commit()
    if created < datetime.now(timezone.utc) - LOGIN_CODE_TTL:
        return None
    return db.get(User, user_id)


def save_credentials(db: Session, user_id: int, credentials, google_email: Optional[str] = None) -> None:
    data = json.dumps({
        "token": credentials.token,
        "refresh_token": credentials.refresh_token,
        "expiry": credentials.expiry.isoformat() if credentials.expiry else None,
        "scopes": list(credentials.scopes or SCOPES),
    })
    account = db.get(GoogleAccount, user_id)
    if account is None:
        account = GoogleAccount(user_id=user_id, encrypted_tokens=encrypt_text(data), google_email=google_email or "")
        db.add(account)
    else:
        account.encrypted_tokens = encrypt_text(data)
        if google_email is not None:
            account.google_email = google_email
    db.commit()


def _credentials(account: GoogleAccount):
    from google.oauth2.credentials import Credentials

    data = json.loads(decrypt_text(account.encrypted_tokens))
    expiry = datetime.fromisoformat(data["expiry"]).replace(tzinfo=None) if data.get("expiry") else None
    return Credentials(
        token=data.get("token"), refresh_token=data.get("refresh_token"),
        token_uri="https://oauth2.googleapis.com/token",
        client_id=settings.GOOGLE_CLIENT_ID, client_secret=settings.GOOGLE_CLIENT_SECRET,
        scopes=data.get("scopes"), expiry=expiry,
    )


def access_token(db: Session, user_id: int) -> str:
    """A valid access token for the user's Google account (refreshed when needed)."""
    if not settings.google_configured:
        raise GoogleNotConfigured()
    account = db.get(GoogleAccount, user_id)
    if account is None:
        raise GoogleNotConnected()
    credentials = _credentials(account)
    if not credentials.valid:
        from google.auth.transport.requests import Request

        try:
            credentials.refresh(Request())
        except Exception:
            raise GoogleNotConnected("Google access has expired or was revoked. Connect your Google account again.")
        save_credentials(db, user_id, credentials)
    return credentials.token


def disconnect(db: Session, user_id: int) -> None:
    account = db.get(GoogleAccount, user_id)
    if account is None:
        return
    try:
        import httpx

        token = json.loads(decrypt_text(account.encrypted_tokens)).get("refresh_token")
        if token:
            httpx.post("https://oauth2.googleapis.com/revoke", data={"token": token}, timeout=10)
    except Exception:
        pass   # removing our copy matters most; revocation is best effort
    db.delete(account)
    db.commit()
