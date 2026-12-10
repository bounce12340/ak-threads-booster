#!/usr/bin/env python3
"""
AK-Threads-Booster: Fetch historical posts via Meta Threads API.

Usage:
    set THREADS_ACCESS_TOKEN=YOUR_ACCESS_TOKEN
    python fetch_threads.py [--output threads_daily_tracker.json] [--timezone Asia/Taipei]

Prerequisites:
    1. Create a Meta Developer App at https://developers.facebook.com/
    2. Add "Threads API" product to your app
    3. Generate a User Access Token with threads_basic, threads_content_publish,
       threads_read_replies, threads_manage_insights permissions
    4. Exchange for a long-lived token (valid 60 days)

The script will:
    - Fetch all your historical Threads posts
    - Fetch metrics (views, likes, replies, reposts, quotes) for each post
    - Fetch reply threads (comments) for each post
    - Output a tracker JSON file in AK-Threads-Booster standard format
"""

import argparse
import json
import os
import sys
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Callable, Deque, List, Optional, Tuple
from urllib.parse import urlsplit

# Make sibling scripts importable regardless of cwd.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _atomic import (  # noqa: E402  (post-sys.path)
    atomic_write_json,
    configure_utf8_stdout,
    post_sort_key,
)
from _textutil import count_words  # noqa: E402,F401  (re-exported for update_snapshots)
from _timeutil import (  # noqa: E402
    describe_timezone,
    parse_timestamp,
    posting_time_slot,
    resolve_timezone,
)

try:
    import requests
except ImportError:
    print("Error: 'requests' package is required.")
    print("Install it with: pip install requests")
    sys.exit(1)

API_BASE = "https://graph.threads.net/v1.0"

# Threads API rate limit: 250 calls per user per hour (rolling window).
HOURLY_CALL_BUDGET = 250
BUDGET_WINDOW_SECONDS = 3600
# Kept for backward compatibility with callers that import it; pacing is now
# driven by the call budget instead of a fixed sleep between calls.
RATE_LIMIT_DELAY = 0.0

# (connect, read) seconds. Without a timeout a stalled socket hangs forever.
REQUEST_TIMEOUT = (10, 30)
MAX_ATTEMPTS = 5
BACKOFF_BASE_SECONDS = 2.0
BACKOFF_MAX_SECONDS = 60.0
RETRY_AFTER_MAX_SECONDS = 900.0
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})


class ThreadsAPIError(requests.RequestException):
    """API failure whose message is safe to print.

    ``requests`` exceptions embed the full URL (including ``access_token``,
    also inside paging ``next`` URLs), so we never propagate them: this error
    carries only the HTTP status and the URL path.
    """

    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


def _safe_target(url: str) -> str:
    """URL path only: drops the query string, which holds the access token."""
    return urlsplit(url).path or "/"


def parse_retry_after(value: Optional[str]) -> Optional[float]:
    """Seconds from a Retry-After header (delta-seconds or HTTP date)."""
    if not value:
        return None
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


class ThreadsClient:
    """Session wrapper: timeouts, retry/backoff and the hourly call budget."""

    def __init__(
        self,
        session: Optional["requests.Session"] = None,
        timeout: Tuple[float, float] = REQUEST_TIMEOUT,
        max_attempts: int = MAX_ATTEMPTS,
        budget: int = HOURLY_CALL_BUDGET,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.session = session if session is not None else requests.Session()
        self.timeout = timeout
        self.max_attempts = max(1, max_attempts)
        self.budget = budget
        self._sleep = sleep
        self._clock = clock
        self._calls: Deque[float] = deque()

    def _wait_for_budget(self) -> None:
        now = self._clock()
        while self._calls and now - self._calls[0] >= BUDGET_WINDOW_SECONDS:
            self._calls.popleft()
        if len(self._calls) >= self.budget:
            wait = BUDGET_WINDOW_SECONDS - (now - self._calls[0]) + 1
            print(
                f"  Rate-limit budget reached ({self.budget} calls/hour). "
                f"Pausing {int(wait)}s so the Threads API does not throttle the token..."
            )
            self._sleep(wait)
            self._wait_for_budget()

    def get(self, url: str, params: Optional[dict] = None) -> dict:
        """GET and return decoded JSON; raise ThreadsAPIError on failure."""
        target = _safe_target(url)
        last_status: Optional[int] = None
        for attempt in range(1, self.max_attempts + 1):
            self._wait_for_budget()
            retry_after = None
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                # Drop the original exception: its message contains the URL.
                last_status = None
                reason = type(exc).__name__
            else:
                self._calls.append(self._clock())
                last_status = resp.status_code
                if resp.status_code < 400:
                    try:
                        return resp.json()
                    except ValueError:
                        raise ThreadsAPIError(
                            f"Invalid JSON from {target}", resp.status_code
                        ) from None
                if resp.status_code not in RETRY_STATUSES:
                    raise ThreadsAPIError(
                        f"HTTP {resp.status_code} from {target}", resp.status_code
                    )
                reason = f"HTTP {resp.status_code}"
                retry_after = parse_retry_after(resp.headers.get("Retry-After"))

            if attempt == self.max_attempts:
                break
            if retry_after is not None:
                delay = min(retry_after, RETRY_AFTER_MAX_SECONDS)
            else:
                delay = min(BACKOFF_BASE_SECONDS ** attempt, BACKOFF_MAX_SECONDS)
            print(
                f"  {reason} from {target}; retry {attempt}/{self.max_attempts - 1} in {delay:.0f}s"
            )
            self._sleep(delay)

        raise ThreadsAPIError(
            f"{'HTTP ' + str(last_status) if last_status else 'Network error'} from {target} "
            f"after {self.max_attempts} attempts",
            last_status,
        )


_default_client: Optional[ThreadsClient] = None


def get_client() -> ThreadsClient:
    """Process-wide client so the call budget is shared across functions."""
    global _default_client
    if _default_client is None:
        _default_client = ThreadsClient()
    return _default_client


def get_user_profile(token: str, client: Optional[ThreadsClient] = None) -> dict:
    """Get the authenticated user's Threads profile."""
    client = client or get_client()
    data = client.get(
        f"{API_BASE}/me",
        params={"fields": "id,username", "access_token": token},
    )
    return {
        "id": data["id"],
        "username": data.get("username", ""),
    }


def fetch_all_threads(user_id: str, token: str, client: Optional[ThreadsClient] = None) -> list:
    """Fetch all threads (posts) for the user, handling pagination."""
    client = client or get_client()
    all_threads = []
    url = f"{API_BASE}/{user_id}/threads"
    params = {
        "fields": "id,text,timestamp,media_type,shortcode,permalink,is_reply",
        "limit": 50,
        "access_token": token,
    }

    page = 1
    while url:
        print(f"  Fetching posts page {page}...")
        data = client.get(url, params=params)

        posts = data.get("data", [])
        # Filter out replies — only keep original posts
        original_posts = [p for p in posts if not p.get("is_reply", False)]
        all_threads.extend(original_posts)

        # Handle pagination
        paging = data.get("paging", {})
        url = paging.get("next")
        params = None  # next URL already contains params
        page += 1

    return all_threads


def fetch_thread_insights(
    thread_id: str,
    token: str,
    client: Optional[ThreadsClient] = None,
    issues: Optional[List[dict]] = None,
) -> dict:
    """Fetch metrics for a single thread.

    On failure the zeroed metrics are returned (as before) and, when ``issues``
    is given, ``{"post_id", "kind": "insights", "reason"}`` is appended so the
    caller can report incomplete posts.
    """
    client = client or get_client()
    metrics = {
        "views": 0,
        "likes": 0,
        "replies": 0,
        "reposts": 0,
        "quotes": 0,
    }

    try:
        payload = client.get(
            f"{API_BASE}/{thread_id}/insights",
            params={
                "metric": "views,likes,replies,reposts,quotes",
                "access_token": token,
            },
        )
        for item in payload.get("data", []):
            name = item.get("name", "")
            if name in metrics:
                # Insights API returns values in different formats
                values = item.get("values", [{}])
                if values:
                    metrics[name] = values[0].get("value", 0)

    except ThreadsAPIError as e:
        # Some posts may not have insights available (too old, etc.)
        print(f"    Warning: Could not fetch insights for {thread_id} ({e})")
        if issues is not None:
            issues.append({"post_id": thread_id, "kind": "insights", "reason": str(e)})

    return metrics


def fetch_thread_replies(
    thread_id: str,
    token: str,
    client: Optional[ThreadsClient] = None,
    issues: Optional[List[dict]] = None,
) -> list:
    """Fetch replies (comments) for a single thread.

    A failure mid-way keeps the replies gathered so far, logs a warning, and
    (when ``issues`` is given) records the post as incomplete.
    """
    client = client or get_client()
    replies = []
    url = f"{API_BASE}/{thread_id}/replies"
    params = {
        "fields": "id,text,timestamp,username",
        "limit": 50,
        "access_token": token,
    }

    while url:
        try:
            data = client.get(url, params=params)
        except ThreadsAPIError as e:
            print(f"    Warning: Replies for {thread_id} may be incomplete ({e})")
            if issues is not None:
                issues.append({"post_id": thread_id, "kind": "replies", "reason": str(e)})
            break

        for reply in data.get("data", []):
            replies.append({
                "user": reply.get("username", ""),
                "text": reply.get("text", ""),
                "created_at": reply.get("timestamp", ""),
                "likes": 0,  # Reply likes not available via basic API
            })

        paging = data.get("paging", {})
        url = paging.get("next")
        params = None

    return replies


def classify_content_type(text: str) -> str:
    """Basic content type classification based on text patterns."""
    if not text:
        return "other"

    # Simple heuristic classification
    if "?" in text or "？" in text:
        if text.strip().endswith("?") or text.strip().endswith("？"):
            return "question"
    if any(marker in text for marker in ["1.", "2.", "3.", "一、", "二、", "第一", "步驟"]):
        return "tutorial"
    if any(marker in text for marker in ["數據", "data", "%", "成長", "增長"]):
        return "data-insight"
    if any(marker in text for marker in ["我的經驗", "我之前", "那時候", "故事"]):
        return "story"

    return "opinion"


def count_paragraphs(text: str) -> int:
    """Count non-empty paragraphs."""
    if not text:
        return 0
    return len([chunk for chunk in text.splitlines() if chunk.strip()])


def build_posting_time_slot(timestamp: str, tz=None) -> Optional[str]:
    """Convert an ISO timestamp into a coarse posting-time bucket in ``tz``.

    ``tz`` is a tzinfo (see ``_timeutil.resolve_timezone``); UTC when omitted.
    """
    return posting_time_slot(timestamp, tz)


def parse_iso_datetime(timestamp: str) -> Optional[datetime]:
    """Parse an ISO timestamp (including the API's ``+0000`` form)."""
    return parse_timestamp(timestamp, assume_utc=True)


def build_metric_snapshot(metrics: dict, created_at: str, captured_at: Optional[str] = None) -> dict:
    """Create a metrics snapshot entry for the tracker."""
    captured = captured_at or datetime.now(timezone.utc).isoformat()
    created_dt = parse_iso_datetime(created_at)
    captured_dt = parse_iso_datetime(captured)
    hours_since_publish = None

    if created_dt and captured_dt:
        delta = captured_dt - created_dt
        hours_since_publish = round(delta.total_seconds() / 3600, 2)

    return {
        "captured_at": captured,
        "hours_since_publish": hours_since_publish,
        "views": metrics.get("views", 0),
        "likes": metrics.get("likes", 0),
        "replies": metrics.get("replies", 0),
        "reposts": metrics.get("reposts", 0),
        "quotes": metrics.get("quotes", 0),
        "shares": metrics.get("shares", 0),
    }


def build_algorithm_signals() -> dict:
    """Create an empty algorithm-signals scaffold for a post."""
    return {
        "discovery_surface": {
            "threads": None,
            "instagram": None,
            "facebook": None,
            "profile": None,
            "topic_feed": None,
            "other": None,
        },
        "topic_graph": {
            "topic_tag_used": None,
            "topic_tag_count": None,
            "topic_match_clarity": None,
            "single_topic_clarity": None,
            "bio_topic_match": None,
        },
        "topic_freshness": {
            "semantic_cluster": None,
            "similar_recent_posts": None,
            "recent_cluster_frequency": None,
            "days_since_last_similar_post": None,
            "freshness_score": None,
            "fatigue_risk": None,
        },
        "originality_risk": {
            "caption_content_mismatch": None,
            "hashtag_stuffing_risk": None,
            "duplicate_cluster_risk": None,
            "minor_edit_repost_risk": None,
            "low_value_reaction_risk": None,
            "fake_engagement_pattern_risk": None,
        },
    }


def build_psychology_signals() -> dict:
    """Create an empty psychology-signals scaffold for a post."""
    return {
        "hook_payoff": {
            "hook_strength": None,
            "payoff_strength": None,
            "hook_payoff_gap": None,
        },
        "share_motive_split": {
            "dm_forwardability": None,
            "public_repostability": None,
            "identity_signal_strength": None,
            "utility_share_strength": None,
        },
        "retellability": None,
    }


def build_review_state() -> dict:
    """Create an empty review-state scaffold for a post."""
    return {
        "last_reviewed_at": None,
        "actual_checkpoint_hours": None,
        "deviation_summary": None,
        "calibration_notes": [],
        "validated_signals": {
            "discovery_surface_notes": None,
            "topic_graph_notes": None,
            "topic_freshness_notes": None,
            "originality_risk_notes": None,
            "hook_payoff_gap_notes": None,
            "share_motive_split_notes": None,
            "retellability_notes": None,
        },
    }


def build_tracker(
    threads: list,
    token: str,
    account_handle: str = "",
    tz_name: Optional[str] = None,
    client: Optional[ThreadsClient] = None,
    issues: Optional[List[dict]] = None,
) -> dict:
    """Build the tracker JSON from fetched threads.

    ``tz_name`` is the IANA zone used to bucket posting times and is stored in
    ``account.timezone``. ``issues`` collects posts whose insights/replies
    could not be fully fetched.
    """
    tz_name, tz, _ = resolve_timezone(tz_name)
    if issues is None:
        issues = []
    posts = []
    total = len(threads)

    for i, thread in enumerate(threads, 1):
        thread_id = thread["id"]
        text = thread.get("text", "")

        print(f"  Processing post {i}/{total}: {text[:40]}...")

        # Pacing is handled by the client's hourly call budget.
        before = len(issues)
        metrics = fetch_thread_insights(thread_id, token, client=client, issues=issues)
        replies = fetch_thread_replies(thread_id, token, client=client, issues=issues)
        post_issues = sorted({i["kind"] for i in issues[before:]})

        post = {
            "id": thread_id,
            "text": text,
            "created_at": thread.get("timestamp", ""),
            "permalink": thread.get("permalink", ""),
            "media_type": thread.get("media_type", "TEXT"),
            "is_reply_post": False,
            "content_type": classify_content_type(text),
            "topics": [],  # Will be populated during style guide generation
            "hook_type": None,
            "ending_type": None,
            "emotional_arc": None,
            "word_count": count_words(text),
            "paragraph_count": count_paragraphs(text),
            "posting_time_slot": build_posting_time_slot(thread.get("timestamp", ""), tz),
            "algorithm_signals": build_algorithm_signals(),
            "psychology_signals": build_psychology_signals(),
            "metrics": {
                "views": metrics.get("views", 0),
                "likes": metrics.get("likes", 0),
                "replies": metrics.get("replies", 0),
                "reposts": metrics.get("reposts", 0),
                "quotes": metrics.get("quotes", 0),
                "shares": 0,  # Not available via API
            },
            "performance_windows": {
                "24h": None,
                "72h": None,
                "7d": None,
            },
            "snapshots": [
                build_metric_snapshot(
                    {
                        "views": metrics.get("views", 0),
                        "likes": metrics.get("likes", 0),
                        "replies": metrics.get("replies", 0),
                        "reposts": metrics.get("reposts", 0),
                        "quotes": metrics.get("quotes", 0),
                        "shares": 0,
                    },
                    thread.get("timestamp", ""),
                )
            ],
            "prediction_snapshot": None,
            "review_state": build_review_state(),
            "comments": replies,
            "source": {
                "import_path": "api",
                "data_completeness": "partial" if post_issues else "full",
            },
        }
        if post_issues:
            # Additive, optional: which parts of this post failed to fetch.
            post["source"]["incomplete_fields"] = post_issues
        posts.append(post)

    # Sort by date, newest first.
    # ISO strings with mixed offsets (`+07:00` / `Z` / `+00:00`) compare
    # wrong lexicographically — use the timezone-aware key from _atomic.
    posts.sort(key=post_sort_key, reverse=True)

    return {
        "account": {
            "handle": account_handle,
            "source": "api",
            "timezone": tz_name,
        },
        "posts": posts,
        "last_updated": datetime.now(timezone.utc).isoformat(),
    }


def exchange_long_lived_token(
    short_token: str, app_secret: str, client: Optional[ThreadsClient] = None
) -> str:
    """Exchange a short-lived token for a long-lived token (60 days)."""
    token, _ = exchange_long_lived_token_info(short_token, app_secret, client=client)
    return token


def exchange_long_lived_token_info(
    short_token: str, app_secret: str, client: Optional[ThreadsClient] = None
) -> Tuple[str, Optional[datetime]]:
    """Like ``exchange_long_lived_token`` but also returns the expiry (UTC)."""
    client = client or get_client()
    data = client.get(
        f"{API_BASE}/access_token",
        params={
            "grant_type": "th_exchange_token",
            "client_secret": app_secret,
            "access_token": short_token,
        },
    )
    expires_at = None
    expires_in = data.get("expires_in")
    if isinstance(expires_in, (int, float)):
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
        print(f"  Long-lived token obtained. Expires {expires_at.date().isoformat()} (UTC).")
    else:
        print("  Long-lived token obtained. Expiry unknown.")
    return data["access_token"], expires_at


def save_token(path: str, token: str, expires_at: Optional[datetime] = None) -> None:
    """Write the token to ``path`` readable only by the owner (0600).

    Best effort on Windows, where POSIX modes are mostly ignored. The file is
    created with the restrictive mode up front so the token is never briefly
    world-readable.
    """
    target = Path(path)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(str(target), flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(token + "\n")
    try:
        os.chmod(str(target), 0o600)  # tighten a pre-existing file's mode
    except OSError:
        pass
    when = f" (expires {expires_at.date().isoformat()} UTC)" if expires_at else ""
    print(f"  Token saved to {target}{when}. Keep this file private; do not commit it.")


def print_incomplete_summary(issues: List[dict]) -> None:
    """List posts whose insights/replies could not be fully fetched."""
    if not issues:
        return
    by_post = {}
    for issue in issues:
        by_post.setdefault(issue["post_id"], set()).add(issue["kind"])
    print(f"\nWarning: {len(by_post)} post(s) have incomplete data:")
    for post_id, kinds in by_post.items():
        print(f"  - {post_id}: {', '.join(sorted(kinds))}")
    print("  Re-run later (or use update_snapshots.py) to fill the gaps.")


def main():
    configure_utf8_stdout()
    parser = argparse.ArgumentParser(
        description="Fetch Threads historical posts via Meta Threads API"
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("THREADS_ACCESS_TOKEN", ""),
        help="Threads API access token (prefer THREADS_ACCESS_TOKEN env var)",
    )
    parser.add_argument(
        "--app-secret",
        default=os.environ.get("THREADS_APP_SECRET", ""),
        help="App secret for long-lived token exchange (prefer THREADS_APP_SECRET env var)",
    )
    parser.add_argument(
        "--output",
        default="threads_daily_tracker.json",
        help="Output file path (default: threads_daily_tracker.json)",
    )
    parser.add_argument(
        "--timezone",
        default="",
        help=(
            "IANA timezone for posting-time buckets, e.g. Asia/Taipei "
            "(default: $THREADS_TIMEZONE, else the system timezone, else UTC)"
        ),
    )
    parser.add_argument(
        "--save-token",
        metavar="PATH",
        default="",
        help=(
            "After a long-lived token exchange, write the new token to PATH "
            "(mode 0600). Opt-in; the token is never printed."
        ),
    )
    args = parser.parse_args()

    try:
        tz_name, _tz, tz_source = resolve_timezone(args.timezone)
    except ValueError as exc:
        parser.error(str(exc))
    if args.save_token and not args.app_secret:
        parser.error("--save-token needs --app-secret (a token exchange) to have anything to save")

    token = args.token.strip()
    if not token:
        parser.error("missing token: set THREADS_ACCESS_TOKEN or pass --token")

    # Exchange for long-lived token if app secret provided
    if args.app_secret:
        print("[1/4] Exchanging for long-lived token...")
        token, expires_at = exchange_long_lived_token_info(token, args.app_secret)
        if args.save_token:
            save_token(args.save_token, token, expires_at)
    else:
        print("[1/4] Using provided token (skip long-lived exchange)")

    # Get user profile
    print("[2/4] Fetching user profile...")
    profile = get_user_profile(token)
    user_id = profile["id"]
    print(f"  User ID: {user_id}")
    if profile["username"]:
        print(f"  Username: @{profile['username']}")

    # Fetch all threads
    print("[3/4] Fetching all historical posts...")
    threads = fetch_all_threads(user_id, token)
    print(f"  Found {len(threads)} original posts")

    if not threads:
        print("No posts found. Check your token permissions.")
        sys.exit(1)

    # Build tracker with metrics and replies
    print("[4/4] Fetching metrics and replies for each post...")
    handle = f"@{profile['username']}" if profile["username"] else ""
    print(describe_timezone(tz_name, tz_source))
    issues: List[dict] = []
    tracker = build_tracker(threads, token, account_handle=handle, tz_name=tz_name, issues=issues)

    # Write output (backup + atomic rename per templates/FAILSAFE.md).
    atomic_write_json(args.output, tracker, backup=True, keep=5)

    print(f"\nDone! Saved {len(tracker['posts'])} posts to {args.output}")
    print_incomplete_summary(issues)
    print("Next step: Run /setup with your agent to generate your style guide and concept library.")


if __name__ == "__main__":
    try:
        main()
    except requests.RequestException as exc:
        status = getattr(exc, "status_code", None)
        if status is None and getattr(exc, "response", None) is not None:
            status = exc.response.status_code
        print(f"Error: Threads API request failed ({status or 'network'}). Token and request URL were not logged.")
        sys.exit(1)
