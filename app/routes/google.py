"""Connect Google Account, its status, disconnect, and the @ reference search."""
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.db import GoogleAccount, User, get_db
from app.google_oauth import GoogleNotConfigured, GoogleNotConnected, access_token, disconnect, finish_connect, start_connect
from app.mcp_client import MCPToolError, MCPUnavailable, get_gateway
from app.references import ReferenceError, parse_search_results, search_uri
from app.security import current_user, rate_limit

router = APIRouter(prefix="/api", tags=["google"])
logger = logging.getLogger(__name__)


@router.get("/google/status")
def google_status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = db.get(GoogleAccount, user.id)
    return {"configured": settings.google_configured, "connected": account is not None,
            "google_email": account.google_email if account else ""}


@router.post("/google/connect")
def google_connect(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Returns Google's consent-page URL; the browser goes there and comes back to /api/google/callback."""
    try:
        return {"url": start_connect(db, user.id)}
    except GoogleNotConfigured as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/google/callback", include_in_schema=False)
def google_callback(state: str = Query("", max_length=100), code: str = Query("", max_length=2000),
                    error: str = Query("", max_length=200), db: Session = Depends(get_db)):
    """Google redirects the browser here. The one-time state says which user started the connection."""
    if error or not state or not code:
        return RedirectResponse("/?google=cancelled", status_code=303)
    try:
        finish_connect(db, state, code)
    except Exception:
        logger.exception("Finishing the Google connection failed")
        return RedirectResponse("/?google=error", status_code=303)
    return RedirectResponse("/?google=connected", status_code=303)


@router.delete("/google/connect", status_code=204)
def google_disconnect(user: User = Depends(current_user), db: Session = Depends(get_db)):
    disconnect(db, user.id)


@router.get("/references/search")
def search_references(kind: str = Query(..., pattern="^(doc|sheet|email)$"), q: str = Query("", max_length=100),
                      user: User = Depends(current_user), db: Session = Depends(get_db)):
    """For the @ picker: reads the MCP resource gdocs://search/{q}, gsheets://search/{q} or gmail://search/{q}."""
    rate_limit(f"refsearch:{user.id}", 60)
    try:
        token = access_token(db, user.id)
        text = get_gateway().read_resource(search_uri(kind, q), token)
    except (GoogleNotConnected, GoogleNotConfigured) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except MCPUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except (MCPToolError, ReferenceError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)[:300])
    return parse_search_results(text)
