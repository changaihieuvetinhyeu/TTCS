from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.config import settings

AUTH_HEADER = "x-clinic-proxy-token"
EXEMPT_PATHS = {
    "/health/components",
    "/docs",
    "/redoc",
    "/openapi.json",
}
EXEMPT_PREFIXES = (
    "/docs/",
    "/redoc/",
    "/openapi",
)


def _is_exempt_path(path: str) -> bool:
    normalized = (path or "").strip() or "/"
    return normalized in EXEMPT_PATHS or any(
        normalized.startswith(prefix) for prefix in EXEMPT_PREFIXES
    )


def _extract_auth_token(request: Request) -> str:
    header_token = (request.headers.get(AUTH_HEADER) or "").strip()
    if header_token:
        return header_token
    auth_header = (request.headers.get("authorization") or "").strip()
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return ""


class _InMemoryRateLimiter:
    def __init__(self, *, limit: int, window_sec: int) -> None:
        self.limit = max(int(limit), 1)
        self.window_sec = max(int(window_sec), 1)
        self._requests: dict[str, deque[float]] = defaultdict(deque)

    async def hit(self, key: str) -> tuple[bool, int, int]:
        now = time.time()
        bucket = self._requests[key]
        cutoff = now - self.window_sec
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= self.limit:
            reset_after = max(int(bucket[0] + self.window_sec - now), 1)
            return False, 0, reset_after
        bucket.append(now)
        remaining = max(self.limit - len(bucket), 0)
        return True, remaining, self.window_sec


class ApiSecurityMiddleware(BaseHTTPMiddleware):
    def __init__(self, app) -> None:
        super().__init__(app)
        self.auth_enabled = settings.API_AUTH_ENABLED and bool(settings.API_PROXY_TOKEN)
        self.rate_limit_enabled = settings.API_RATE_LIMIT_ENABLED
        self.rate_limit_limit = settings.API_RATE_LIMIT_REQUESTS
        self.rate_limit_window = settings.API_RATE_LIMIT_WINDOW_SEC
        self.rate_limiter = (
            _InMemoryRateLimiter(
                limit=self.rate_limit_limit,
                window_sec=self.rate_limit_window,
            )
            if self.rate_limit_enabled
            else None
        )

    async def dispatch(self, request: Request, call_next):
        if request.method.upper() == "OPTIONS" or _is_exempt_path(request.url.path):
            return await call_next(request)

        if self.auth_enabled:
            token = _extract_auth_token(request)
            if token != (settings.API_PROXY_TOKEN or ""):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Unauthorized"},
                )

        if self.rate_limiter is not None:
            client_host = (
                request.headers.get("x-forwarded-for", "").split(",")[0].strip()
                or (request.client.host if request.client else "unknown")
            )
            bucket_key = f"{request.method}:{request.url.path}:{client_host}"
            allowed, remaining, reset_after = await self.rate_limiter.hit(bucket_key)
            if not allowed:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Rate limit exceeded"},
                    headers={
                        "Retry-After": str(reset_after),
                        "X-RateLimit-Limit": str(self.rate_limit_limit),
                        "X-RateLimit-Remaining": "0",
                        "X-RateLimit-Reset": str(reset_after),
                    },
                )

            response = await call_next(request)
            response.headers["X-RateLimit-Limit"] = str(self.rate_limit_limit)
            response.headers["X-RateLimit-Remaining"] = str(remaining)
            response.headers["X-RateLimit-Reset"] = str(reset_after)
            return response

        return await call_next(request)
