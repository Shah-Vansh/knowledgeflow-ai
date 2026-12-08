"""Usage log: one row per request with its duration, outcome and every LLM and tool call."""
import contextvars
import logging
import time
from contextlib import contextmanager
from typing import List, Optional

from app.db import SessionLocal, UsageLog

logger = logging.getLogger(__name__)


class UsageRecorder:
    def __init__(self, endpoint: str, user_id: Optional[int]):
        self.endpoint = endpoint
        self.user_id = user_id
        self.llm_calls: List[dict] = []
        self.tool_calls: List[dict] = []

    def record_llm(self, purpose: str, model: str, ms: float, ok: bool,
                   prompt_tokens: int = 0, completion_tokens: int = 0) -> None:
        self.llm_calls.append({
            "purpose": purpose, "model": model, "ms": round(ms, 1), "ok": ok,
            "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
        })

    def record_tool(self, name: str, ms: float, ok: bool) -> None:
        self.tool_calls.append({"name": name, "ms": round(ms, 1), "ok": ok})


_current: contextvars.ContextVar[Optional[UsageRecorder]] = contextvars.ContextVar("usage", default=None)


def current_recorder() -> Optional[UsageRecorder]:
    return _current.get()


@contextmanager
def track(endpoint: str, user_id: Optional[int]):
    """Wrap a request: everything inside is timed and saved as one usage_logs row."""
    recorder = UsageRecorder(endpoint, user_id)
    token = _current.set(recorder)
    started = time.perf_counter()
    success, error = True, ""
    try:
        yield recorder
    except Exception as exc:
        success = False
        detail = getattr(exc, "detail", None)
        error = f"{type(exc).__name__}: {detail}" if isinstance(detail, str) else type(exc).__name__
        raise
    finally:
        _current.reset(token)
        _save(recorder, (time.perf_counter() - started) * 1000, success, error[:300])


def _save(recorder: UsageRecorder, ms: float, success: bool, error: str) -> None:
    db = SessionLocal()
    try:
        db.add(UsageLog(
            user_id=recorder.user_id, endpoint=recorder.endpoint, duration_ms=round(ms, 1),
            success=success, error=error, llm_calls=recorder.llm_calls, tool_calls=recorder.tool_calls,
        ))
        db.commit()
    except Exception:
        logger.exception("Could not save the usage log")
        db.rollback()
    finally:
        db.close()
