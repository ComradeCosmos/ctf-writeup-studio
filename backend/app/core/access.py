"""Controls who may talk to the API and who may run commands through it.

Every request must name an allowed host and, if a browser sent it, come from the
app's own page. Endpoints that run commands or read shell history also need the
access token, which is printed in the server window at startup.
"""
import hmac
import logging
import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Header, HTTPException
from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from app.core.config import DATA_DIR, settings

logger = logging.getLogger("ctf_studio.access")

TOKEN_FILE = DATA_DIR / "access_token"
MIN_TOKEN_LENGTH = 24
# Shipped as the default in earlier versions, so it is public.
KNOWN_TOKENS = {"ctf-local-agent-token-9842"}


def load_token(path: Path = TOKEN_FILE) -> str:
    """Returns the configured token, or creates a random one on first run."""
    configured = settings.LOCAL_AGENT_TOKEN.strip()
    if configured:
        if configured not in KNOWN_TOKENS and len(configured) >= MIN_TOKEN_LENGTH:
            return configured
        logger.warning("Ignoring LOCAL_AGENT_TOKEN: it is the old public default or under %d characters.",
                       MIN_TOKEN_LENGTH)
    if path.exists():
        saved = path.read_text(encoding="utf-8").strip()
        if len(saved) >= MIN_TOKEN_LENGTH:
            return saved
    token = secrets.token_urlsafe(32)
    path.unlink(missing_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        f.write(token)
    return token


def require_token(authorization: str = Header(default="")) -> None:
    scheme, _, given = authorization.partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(given.strip().encode(), load_token().encode()):
        raise HTTPException(
            status_code=401,
            detail="Access token missing or wrong. Open the link printed in the server window.",
        )


def _host_name(value: str) -> str:
    try:
        return (urlsplit(f"//{value}").hostname or "").lower()
    except ValueError:
        return ""


def request_problem(headers: Headers) -> str | None:
    """Explains why a request is refused, or returns None if it is allowed."""
    host = headers.get("host", "")
    allowed_hosts = {h.strip().lower() for h in settings.ALLOWED_HOSTS.split(",") if h.strip()}
    if _host_name(host) not in allowed_hosts:
        return "Host not allowed. Use http://localhost:8000, or add the host to ALLOWED_HOSTS."
    origin = headers.get("origin")
    if origin is None or origin in settings.CORS_ORIGINS:
        return None
    parts = urlsplit(origin)
    if parts.scheme in ("http", "https") and parts.netloc.lower() == host.lower():
        return None
    return "Requests from other websites are not allowed."


class LocalOnlyMiddleware:
    """Refuses unknown hosts (DNS rebinding) and requests made by other websites."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            problem = request_problem(Headers(scope=scope))
            if problem and scope["type"] == "websocket":
                await receive()
                await send({"type": "websocket.close", "code": 1008})
                return
            if problem:
                await JSONResponse({"detail": problem}, status_code=403)(scope, receive, send)
                return
        await self.app(scope, receive, send)
