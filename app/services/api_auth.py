import hashlib
import hmac
import logging

from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from ..core.errors import build_error_body
from ..core.observability import log_event
from ..core.routes import PUBLIC_GATEWAY_POST_PATHS

logger = logging.getLogger(__name__)

# Non-secret identifier derived from the digest; used for per-key rate limits.
API_KEY_ID_LENGTH = 12


def hash_api_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _bearer_token(request: Request) -> str | None:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        return None
    return token


class ApiKeyAuthMiddleware(BaseHTTPMiddleware):
    """Require a configured Bearer API key on public gateway endpoints."""

    def __init__(
        self,
        app,
        *,
        key_hashes: frozenset[str],
        exempt_paths: frozenset[str] = frozenset(),
        failure_limiter=None,
    ):
        super().__init__(app)
        if not key_hashes:
            raise ValueError("key_hashes cannot be empty")
        self.key_hashes = tuple(sorted(key_hashes))
        self.protected_paths = PUBLIC_GATEWAY_POST_PATHS - exempt_paths
        self.failure_limiter = failure_limiter

    async def _failure_limit_exceeded(self, request: Request) -> int | None:
        """Count one rejection; return Retry-After seconds once over the limit."""
        if self.failure_limiter is None:
            return None
        client_host = (
            request.client.host if request.client is not None else "unknown"
        )
        try:
            decision = await run_in_threadpool(
                self.failure_limiter.check,
                f"auth_failure:{client_host}",
            )
        except Exception as exc:
            # The request is rejected either way; a broken backend only loses
            # the 429 upgrade, so log it and keep answering 401.
            log_event(
                logger,
                logging.ERROR,
                "auth.failure_limiter_unavailable",
                exc_info=(type(exc), exc, exc.__traceback__),
            )
            return None
        return None if decision.allowed else decision.reset_after_seconds

    def _match(self, token: str) -> str | None:
        digest = hash_api_key(token)
        matched = None
        # Compare against every key so timing does not reveal list position.
        for key_hash in self.key_hashes:
            if hmac.compare_digest(digest, key_hash):
                matched = key_hash
        return matched

    async def dispatch(self, request: Request, call_next) -> Response:
        if not (
            request.method == "POST"
            and request.url.path in self.protected_paths
        ):
            return await call_next(request)

        token = _bearer_token(request)
        matched = self._match(token) if token else None

        if matched is None:
            log_event(
                logger,
                logging.INFO,
                "auth.rejected",
                auth_reason="missing" if token is None else "invalid",
                path=request.url.path,
            )
            retry_after = await self._failure_limit_exceeded(request)
            if retry_after is not None:
                return JSONResponse(
                    status_code=429,
                    content=build_error_body(
                        "rate_limit_exceeded",
                        "Too many failed authentication attempts",
                    ),
                    headers={"Retry-After": str(retry_after)},
                )
            return JSONResponse(
                status_code=401,
                content=build_error_body(
                    "unauthorized",
                    "Missing or invalid API key",
                ),
                headers={"WWW-Authenticate": "Bearer"},
            )

        request.state.api_key_id = matched[:API_KEY_ID_LENGTH]
        return await call_next(request)
