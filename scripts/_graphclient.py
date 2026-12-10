"""Generic Meta Graph API client (used by fetch_instagram.py).

Mirrors the safety properties of ``fetch_threads.ThreadsClient``: timeouts,
retry with backoff on 429/5xx, ``Retry-After`` support, and errors whose text
never contains the access token (request URLs and paging ``next`` links embed
it, so only the URL *path* and the Graph error code/message are kept).

Additionally understands Graph error bodies: rate-limit codes 4 / 17 / 32 / 613
(and 80002 / 80006 style app/BUC limits) are retried with backoff even when the
HTTP status is 400. Stdlib + requests only.
"""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path
from typing import Callable, Iterable, Optional, Tuple
from urllib.parse import urlsplit

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fetch_threads import parse_retry_after  # noqa: E402  (shared Retry-After parser)

REQUEST_TIMEOUT = (10, 30)
MAX_ATTEMPTS = 5
BACKOFF_BASE_SECONDS = 2.0
BACKOFF_MAX_SECONDS = 60.0
RETRY_AFTER_MAX_SECONDS = 900.0
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
# Generic Graph throttling codes (research doc A6: conf L for the list).
RATE_LIMIT_CODES = frozenset({4, 17, 32, 613, 80002, 80006})

_SECRET_RE = re.compile(r"(access_token|client_secret|appsecret_proof)=[^&\s\"']+", re.I)


class GraphAPIError(requests.RequestException):
    """API failure whose message is safe to print (no token, no query string)."""

    def __init__(
        self,
        message: str,
        status_code: Optional[int] = None,
        code: Optional[int] = None,
        subcode: Optional[int] = None,
        rate_limited: bool = False,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.subcode = subcode
        self.rate_limited = rate_limited


def safe_target(url: str) -> str:
    """URL path only (drops the query string, which holds the token)."""
    return urlsplit(url).path or "/"


def scrub(text: str, secrets: Iterable[str] = ()) -> str:
    """Remove token-looking query fragments and any known secret from ``text``."""
    text = _SECRET_RE.sub(r"\1=<redacted>", str(text))
    for secret in secrets:
        if secret:
            text = text.replace(secret, "<redacted>")
    return text


def _error_fields(resp) -> Tuple[Optional[int], Optional[int], str]:
    try:
        body = resp.json()
    except Exception:  # noqa: BLE001 - any decode problem means "no Graph body"
        return None, None, ""
    err = body.get("error") if isinstance(body, dict) else None
    if not isinstance(err, dict):
        return None, None, ""
    code = err.get("code")
    sub = err.get("error_subcode")
    return (
        code if isinstance(code, int) else None,
        sub if isinstance(sub, int) else None,
        str(err.get("message") or "")[:300],
    )


class GraphClient:
    """Session wrapper: timeouts, retry/backoff, Graph error classification."""

    def __init__(
        self,
        session: Optional["requests.Session"] = None,
        timeout: Tuple[float, float] = REQUEST_TIMEOUT,
        max_attempts: int = MAX_ATTEMPTS,
        sleep: Callable[[float], None] = time.sleep,
        secrets: Iterable[str] = (),
    ):
        self.session = session if session is not None else requests.Session()
        self.timeout = timeout
        self.max_attempts = max(1, max_attempts)
        self._sleep = sleep
        self.secrets = [s for s in secrets if s]
        self.calls = 0

    def add_secret(self, secret: str) -> None:
        if secret and secret not in self.secrets:
            self.secrets.append(secret)

    def get(self, url: str, params: Optional[dict] = None) -> dict:
        """GET and return decoded JSON; raise GraphAPIError on failure."""
        target = safe_target(url)
        last_status: Optional[int] = None
        last_code: Optional[int] = None
        last_msg = ""
        throttled = False
        for attempt in range(1, self.max_attempts + 1):
            retry_after = None
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                # Drop the original exception: its message contains the URL.
                last_status = None
                reason = type(exc).__name__
            else:
                self.calls += 1
                last_status = resp.status_code
                if resp.status_code < 400:
                    try:
                        return resp.json()
                    except ValueError:
                        raise GraphAPIError(
                            f"Invalid JSON from {target}", resp.status_code
                        ) from None
                code, sub, msg = _error_fields(resp)
                last_code, last_msg = code, scrub(msg, self.secrets)
                is_limit = resp.status_code == 429 or code in RATE_LIMIT_CODES
                throttled = throttled or is_limit
                retryable = is_limit or resp.status_code in RETRY_STATUSES
                if not retryable:
                    detail = f" (code {code}{'/' + str(sub) if sub else ''}: {last_msg})" if code is not None else ""
                    raise GraphAPIError(
                        f"HTTP {resp.status_code} from {target}{detail}",
                        resp.status_code, code, sub,
                    )
                reason = f"HTTP {resp.status_code}" + (f" code {code}" if code is not None else "")
                retry_after = parse_retry_after(resp.headers.get("Retry-After"))

            if attempt == self.max_attempts:
                break
            if retry_after is not None:
                delay = min(retry_after, RETRY_AFTER_MAX_SECONDS)
            else:
                delay = min(BACKOFF_BASE_SECONDS ** attempt, BACKOFF_MAX_SECONDS)
            print(f"  {reason} from {target}; retry {attempt}/{self.max_attempts - 1} in {delay:.0f}s")
            self._sleep(delay)

        what = f"HTTP {last_status}" if last_status else "Network error"
        extra = f" (code {last_code})" if last_code is not None else ""
        raise GraphAPIError(
            f"{what} from {target}{extra} after {self.max_attempts} attempts",
            last_status, last_code, None, rate_limited=throttled,
        )
