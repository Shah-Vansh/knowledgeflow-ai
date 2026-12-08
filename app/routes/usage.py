"""The signed-in user's own usage log."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import iso, UsageLog, User, get_db
from app.security import current_user

router = APIRouter(prefix="/api/usage", tags=["usage"])


@router.get("")
def my_usage(limit: int = Query(20, ge=1, le=200), user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = (db.query(UsageLog).filter(UsageLog.user_id == user.id)
            .order_by(UsageLog.id.desc()).limit(limit).all())
    return [{"id": r.id, "endpoint": r.endpoint, "started_at": iso(r.started_at),
             "duration_ms": r.duration_ms, "success": r.success, "error": r.error,
             "llm_calls": r.llm_calls, "tool_calls": r.tool_calls} for r in rows]
