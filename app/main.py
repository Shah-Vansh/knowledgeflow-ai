"""The FastAPI app: API routes, security headers, a request-size limit and the web page.

Run it with:  uvicorn app.main:app --port 8000
"""
import logging
import threading
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app import retrieval
from app.db import init_db
from app.routes import auth, chats, documents, google, prompts, usage
from app.security import security_problems

logger = logging.getLogger("app")
FRONTEND_DIR = Path(__file__).parent / "frontend"

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
        "connect-src 'self'; frame-src 'self' blob:; object-src 'none'; base-uri 'none'; "
        "form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}


class BodySizeLimit:
    """Refuses request bodies over the limit (413), counting the bytes as they arrive."""

    def __init__(self, app, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        declared = dict(scope.get("headers") or []).get(b"content-length")
        if declared and declared.isdigit() and int(declared) > self.max_bytes:
            return await _too_large(send)
        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise _BodyTooLarge()
            return message

        try:
            await self.app(scope, limited_receive, send)
        except _BodyTooLarge:
            await _too_large(send)


class _BodyTooLarge(Exception):
    pass


async def _too_large(send):
    body = b'{"detail":"The request is too large"}'
    await send({"type": "http.response.start", "status": 413,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


def create_app() -> FastAPI:
    problems = security_problems()
    if problems:
        raise RuntimeError("Refusing to start: " + "; ".join(problems))
    init_db()
    if settings.RETRIEVAL_WARM_UP:
        # Loads the reranker model and fills the keyword index for older PDFs, without delaying start-up.
        threading.Thread(target=retrieval.warm_up, name="retrieval-warm-up", daemon=True).start()

    app = FastAPI(title="KnowledgeFlow", version="2.0",
                  docs_url=None if settings.is_production else "/docs", redoc_url=None,
                  openapi_url=None if settings.is_production else "/openapi.json")

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse({"detail": "Something went wrong. Details are in the server log."}, status_code=500)

    # A PDF upload plus multipart overhead; everything else is far smaller.
    app.add_middleware(BodySizeLimit, max_bytes=(settings.MAX_UPLOAD_MB + 1) * 1024 * 1024)

    for module in (auth, documents, chats, google, prompts, usage):
        app.include_router(module.router)

    @app.get("/api/health")
    def health():
        return {"status": "ok", "google_configured": settings.google_configured}

    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
    return app


app = create_app()
