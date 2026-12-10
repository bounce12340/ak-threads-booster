#!/usr/bin/env python3
"""
AK-Threads-Booster: fetch your own Instagram media + insights via the
Instagram API with Instagram Login (host graph.instagram.com).

Usage:
    set IG_ACCESS_TOKEN=YOUR_TOKEN          (or pass --token)
    python fetch_instagram.py [--output ig_daily_tracker.json] [--timezone Asia/Taipei]
                              [--since 2026-01-01] [--limit 100] [--no-comments]
                              [--app-secret S]  exchange a short-lived token for a 60-day one
                              [--refresh-token] refresh a long-lived token (>=24h old)
                              [--save-token PATH]  write the new token to PATH (mode 0600)

Requirements: a Professional (Business/Creator) account, an app in Standard
Access with your account added, scopes instagram_business_basic (+
instagram_business_manage_comments for comments). No App Review is needed for
your own account. See docs/research/instagram-api-and-rules-2026-12.md.

Behaviour:
    * Stories are skipped. Every metric is optional: empty/failed insights are
      stored as null (never 0) and listed in source.incomplete_fields.
    * If the output exists it is MERGED: metrics updated, a snapshot appended,
      old comments kept when the new comment fetch fails.
    * Tokens never appear in logs or exceptions.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _atomic import atomic_write_json, configure_utf8_stdout, post_sort_key  # noqa: E402
from _graphclient import GraphAPIError, GraphClient  # noqa: E402
from _igtracker import (  # noqa: E402
    METRIC_KEYS,
    TRACKER_NAME,
    build_post,
    derive_format,
    has_any_metric,
    load_tracker,
    make_snapshot,
    merge_post,
    same_post,
    now_iso,
    posts_of,
)
from _timeutil import describe_timezone, parse_timestamp, resolve_timezone  # noqa: E402
from fetch_threads import save_token  # noqa: E402

try:
    import requests  # noqa: F401
except ImportError:
    print("Error: 'requests' package is required.\nInstall it with: pip install requests")
    sys.exit(1)

HOST = "https://graph.instagram.com"
DEFAULT_API_VERSION = "v25.0"
PAGE_SIZE = 50
MAX_COMMENT_PAGES = 10

MEDIA_FIELDS_FULL = (
    "id,caption,media_type,media_product_type,timestamp,permalink,shortcode,"
    "like_count,comments_count,children{id,media_type}"
)
MEDIA_FIELDS_MID = "id,caption,media_type,media_product_type,timestamp,permalink,shortcode"
MEDIA_FIELDS_MIN = "id,caption,media_type,timestamp,permalink"

# Per-format insight metrics (research doc A4). Reels have no follows /
# profile_visits; feed media have no watch-time metrics.
FEED_METRICS = [
    "views", "reach", "saved", "shares", "total_interactions", "likes",
    "comments", "reposts", "follows", "profile_visits",
]
REEL_METRICS = [
    "views", "reach", "saved", "shares", "total_interactions", "likes",
    "comments", "reposts", "ig_reels_avg_watch_time",
    "ig_reels_video_view_total_time", "reels_skip_rate",
]
API_TO_TRACKER = {
    "ig_reels_avg_watch_time": "avg_watch_time_ms",
    "ig_reels_video_view_total_time": "total_view_time_ms",
    "reels_skip_rate": "skip_rate",
}


def metrics_for_format(fmt: str) -> List[str]:
    return list(REEL_METRICS if fmt == "reel" else FEED_METRICS)


def tracker_name(api_name: str) -> str:
    return API_TO_TRACKER.get(api_name, api_name)


# ---------------------------------------------------------------- tokens

def exchange_long_lived_token_info(
    short_token: str, app_secret: str, client: GraphClient
) -> Tuple[str, Optional[datetime]]:
    client.add_secret(app_secret)
    client.add_secret(short_token)
    data = client.get(
        f"{HOST}/access_token",
        params={
            "grant_type": "ig_exchange_token",
            "client_secret": app_secret,
            "access_token": short_token,
        },
    )
    return _token_from(data, client, "Long-lived token obtained.")


def refresh_long_lived_token(token: str, client: GraphClient) -> Tuple[str, Optional[datetime]]:
    client.add_secret(token)
    data = client.get(
        f"{HOST}/refresh_access_token",
        params={"grant_type": "ig_refresh_token", "access_token": token},
    )
    return _token_from(data, client, "Token refreshed.")


def _token_from(data: dict, client: GraphClient, label: str) -> Tuple[str, Optional[datetime]]:
    new = data.get("access_token")
    if not new:
        raise GraphAPIError("Token endpoint returned no access_token")
    client.add_secret(new)
    expires_at = None
    expires_in = data.get("expires_in")
    if isinstance(expires_in, (int, float)):
        from datetime import timedelta

        expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
        print(f"  {label} Expires {expires_at.date().isoformat()} (UTC).")
    else:
        print(f"  {label} Expiry unknown.")
    return new, expires_at


# ---------------------------------------------------------------- media

def get_profile(token: str, version: str, client: GraphClient) -> dict:
    try:
        data = client.get(f"{HOST}/{version}/me", params={"fields": "user_id,username", "access_token": token})
    except GraphAPIError as exc:
        if exc.rate_limited or exc.status_code in (401, 403):
            raise
        data = client.get(f"{HOST}/{version}/me", params={"fields": "id,username", "access_token": token})
    return {"id": str(data.get("user_id") or data.get("id") or "me"), "username": data.get("username", "")}


def list_media(
    token: str,
    version: str,
    client: GraphClient,
    since: Optional[datetime] = None,
    limit: Optional[int] = None,
) -> List[dict]:
    """Own media, newest first, stories skipped; stops at ``since`` / ``limit``."""
    out: List[dict] = []
    fields_ladder = [MEDIA_FIELDS_FULL, MEDIA_FIELDS_MID, MEDIA_FIELDS_MIN]
    level = 0
    url: Optional[str] = f"{HOST}/{version}/me/media"
    params: Optional[dict] = {"fields": fields_ladder[0], "limit": PAGE_SIZE, "access_token": token}
    page = 1
    while url:
        print(f"  Fetching media page {page}...")
        try:
            data = client.get(url, params=params)
        except GraphAPIError as exc:
            # Field-level error (e.g. #100 on an IG-Login-only field): retry with fewer fields.
            if params is not None and not exc.rate_limited and exc.status_code == 400 and level < len(fields_ladder) - 1:
                level += 1
                print(f"  Media field list rejected ({exc.code}); retrying with a reduced field list.")
                params = dict(params, fields=fields_ladder[level])
                continue
            raise
        stop = False
        for item in data.get("data", []):
            if (item.get("media_product_type") or "").upper() == "STORY":
                continue
            if since is not None:
                ts = parse_timestamp(item.get("timestamp"), assume_utc=True)
                if ts is not None and ts < since:
                    stop = True
                    break
            out.append(item)
            if limit and len(out) >= limit:
                stop = True
                break
        if stop:
            break
        url = (data.get("paging") or {}).get("next")
        params = None  # next URL already carries its parameters
        page += 1
    return out


# -------------------------------------------------------------- insights

def _value_of(item: dict) -> Optional[float]:
    values = item.get("values")
    if isinstance(values, list) and values:
        v = values[0].get("value") if isinstance(values[0], dict) else None
    else:
        tv = item.get("total_value")
        v = tv.get("value") if isinstance(tv, dict) else None
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None  # dict (breakdown) or missing
    return v


def parse_insights(payload: dict) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for item in payload.get("data", []) or []:
        name = item.get("name")
        val = _value_of(item) if isinstance(item, dict) else None
        if name and val is not None:
            out[name] = val
    return out


def fetch_media_insights(
    media_id: str, api_metrics: List[str], token: str, version: str, client: GraphClient
) -> Tuple[Dict[str, float], Dict[str, str]]:
    """Return (values by API metric name, {metric: reason} for those not obtained).

    One request for the whole list; on an error, retry metric-by-metric so one
    unsupported metric does not hide the rest. Empty ``data`` is "missing".
    """
    url = f"{HOST}/{version}/{media_id}/insights"
    got: Dict[str, float] = {}
    failed: Dict[str, str] = {}
    try:
        got = parse_insights(client.get(url, params={"metric": ",".join(api_metrics), "access_token": token}))
    except GraphAPIError as exc:
        if exc.rate_limited:
            return {}, {m: "rate_limited" for m in api_metrics}
        for i, metric in enumerate(api_metrics):
            try:
                one = parse_insights(client.get(url, params={"metric": metric, "access_token": token}))
            except GraphAPIError as inner:
                if inner.rate_limited:
                    for rest in api_metrics[i:]:
                        failed[rest] = "rate_limited"
                    break
                failed[metric] = f"error_{inner.code}" if inner.code is not None else "error"
                continue
            got.update(one)
    for metric in api_metrics:
        if metric not in got and metric not in failed:
            failed[metric] = "empty"
    return got, failed


def fetch_media_comments(
    media_id: str, token: str, version: str, client: GraphClient
) -> Tuple[List[dict], bool]:
    """Top-level comments, newest first. Returns (comments, complete)."""
    comments: List[dict] = []
    url: Optional[str] = f"{HOST}/{version}/{media_id}/comments"
    params: Optional[dict] = {"fields": "id,text,timestamp,username", "limit": PAGE_SIZE, "access_token": token}
    pages = 0
    while url and pages < MAX_COMMENT_PAGES:
        try:
            data = client.get(url, params=params)
        except GraphAPIError as exc:
            print(f"    Warning: comments for {media_id} may be incomplete (HTTP {exc.status_code}, code {exc.code})")
            return comments, False
        for c in data.get("data", []) or []:
            comments.append({
                "user": c.get("username", ""),
                "text": c.get("text", ""),
                "created_at": c.get("timestamp", ""),
            })
        url = (data.get("paging") or {}).get("next")
        params = None
        pages += 1
    return comments, True


# ------------------------------------------------------------ tracker

def build_ig_post(
    item: dict,
    token: str,
    version: str,
    client: GraphClient,
    tz,
    with_comments: bool,
    captured_at: str,
    state: Dict[str, Any],
) -> Tuple[dict, bool]:
    """Fetch insights/comments for one media item. Returns (post, comments_fresh)."""
    media_type = item.get("media_type") or ""
    mpt = item.get("media_product_type")
    fmt = derive_format(media_type, mpt)
    children = (item.get("children") or {}).get("data") if isinstance(item.get("children"), dict) else None
    carousel_count = len(children) if children else None
    post = build_post(
        post_id=item["id"], caption=item.get("caption") or "", created_at=item.get("timestamp") or "",
        media_type=media_type, media_product_type=mpt, permalink=item.get("permalink") or "",
        shortcode=item.get("shortcode"), carousel_count=carousel_count, tz=tz, origin="api", fmt=fmt,
    )

    api_metrics = metrics_for_format(fmt)
    reasons: Dict[str, str] = {}
    if state.get("rate_limited"):
        got, failed = {}, {m: "rate_limited" for m in api_metrics}
    else:
        got, failed = fetch_media_insights(item["id"], api_metrics, token, version, client)
        if any(r == "rate_limited" for r in failed.values()):
            state["rate_limited"] = True
    for name, value in got.items():
        post["metrics"][tracker_name(name)] = value
    for name, reason in failed.items():
        reasons[tracker_name(name)] = reason

    # Fallback to the media node's counters when insights lack likes/comments.
    for node_key, key in (("like_count", "likes"), ("comments_count", "comments")):
        if post["metrics"].get(key) is None and isinstance(item.get(node_key), int):
            post["metrics"][key] = item[node_key]
            reasons.pop(key, None)

    incomplete = sorted(k for k in METRIC_KEYS if k in reasons and post["metrics"].get(k) is None)

    comments_fresh = False
    if with_comments:
        if state.get("rate_limited"):
            comments_ok = False
        else:
            comments, comments_ok = fetch_media_comments(item["id"], token, version, client)
            post["comments"] = comments
            comments_fresh = comments_ok
        if not comments_ok:
            incomplete.append("comments")
    else:
        comments_fresh = False

    n_wanted = len(api_metrics)
    n_missing = len([k for k in incomplete if k != "comments"])
    if not has_any_metric(post["metrics"]):
        completeness = "captions_only"
    elif n_missing or "comments" in incomplete:
        completeness = "partial"
    else:
        completeness = "full"
    # A reel whose only gaps are "empty" values is still reported as partial: say what is missing.
    post["source"] = {
        "origin": "api",
        "data_completeness": completeness,
        "incomplete_fields": incomplete,
        "unavailable_reasons": {k: v for k, v in sorted(reasons.items()) if post["metrics"].get(k) is None},
        "requested_metric_count": n_wanted,
    }
    if has_any_metric(post["metrics"]):
        post["snapshots"].append(make_snapshot(post, captured_at))
    return post, comments_fresh


def merge_into_tracker(existing: Optional[dict], fetched: List[Tuple[dict, bool]], account: dict) -> dict:
    tracker = dict(existing) if existing else {"schema_version": 1}
    old_posts = posts_of(existing) if existing else []
    by_id = {str(p.get("id")): p for p in old_posts}
    merged: Dict[str, dict] = dict(by_id)
    for new_post, fresh in fetched:
        pid = new_post["id"]
        if pid in by_id:
            merged[pid] = merge_post(by_id[pid], new_post, comments_fresh=fresh)
            continue
        twin = next(
            (k for k, p in merged.items()
             if (p.get("source") or {}).get("origin") == "export" and same_post(p, new_post)),
            None,
        )
        if twin is not None:  # earlier export import of the same publication: adopt the API id
            combined = merge_post(merged.pop(twin), new_post, comments_fresh=fresh)
            combined["id"] = pid
            merged[pid] = combined
        else:
            merged[pid] = new_post
    posts = sorted(merged.values(), key=post_sort_key, reverse=True)
    old_account = dict(tracker.get("account") or {})
    old_account.update({k: v for k, v in account.items() if v})
    tracker.update({
        "platform": "instagram",
        "account": old_account,
        "posts": posts,
        "last_updated": now_iso(),
    })
    return tracker


def print_incomplete_summary(posts: List[dict]) -> None:
    rows = [p for p in posts if (p.get("source") or {}).get("incomplete_fields")]
    if not rows:
        print("\nAll fetched posts have complete data.")
        return
    print(f"\nWarning: {len(rows)} post(s) have incomplete data:")
    for p in rows:
        src = p["source"]
        print(f"  - {p['id']} ({p.get('format')}): {', '.join(src['incomplete_fields'])}")
    print("  Null means 'not available', never 0. Insights can lag up to 48h; re-run later to fill gaps.")
    if any(v == "rate_limited" for p in rows for v in (p["source"].get("unavailable_reasons") or {}).values()):
        print("  Rate limit hit: the Instagram budget scales with your recent impressions. Re-run later.")


def main(argv: Optional[List[str]] = None) -> int:
    configure_utf8_stdout()
    parser = argparse.ArgumentParser(description="Fetch your Instagram media and insights (Instagram Login API)")
    parser.add_argument("--token", default=os.environ.get("IG_ACCESS_TOKEN", ""),
                        help="Instagram User access token (prefer IG_ACCESS_TOKEN env var)")
    parser.add_argument("--app-secret", default=os.environ.get("IG_APP_SECRET", ""),
                        help="App secret for the short->long-lived exchange (prefer IG_APP_SECRET env var)")
    parser.add_argument("--refresh-token", action="store_true",
                        help="Refresh a long-lived token (must be >=24h old and unexpired) before fetching")
    parser.add_argument("--save-token", metavar="PATH", default="",
                        help="Write the exchanged/refreshed token to PATH (mode 0600). Never printed.")
    parser.add_argument("--timezone", default="", help="IANA timezone for posting-time buckets, e.g. Asia/Taipei")
    parser.add_argument("--api-version", default=DEFAULT_API_VERSION, help=f"Graph API version (default {DEFAULT_API_VERSION})")
    parser.add_argument("--output", default=TRACKER_NAME, help=f"Output file (default {TRACKER_NAME})")
    parser.add_argument("--since", default="", help="Only media published on/after YYYY-MM-DD (UTC)")
    parser.add_argument("--limit", type=int, default=0, help="Maximum number of media to fetch (0 = all)")
    parser.add_argument("--no-comments", action="store_true", help="Skip the comments requests")
    args = parser.parse_args(argv)

    try:
        tz_name, tz, tz_source = resolve_timezone(args.timezone)
    except ValueError as exc:
        parser.error(str(exc))
    since = None
    if args.since:
        since = parse_timestamp(args.since, assume_utc=True)
        if since is None or len(args.since.strip()) != 10:
            parser.error("--since must look like YYYY-MM-DD")
    if args.limit < 0:
        parser.error("--limit must be >= 0")
    if args.save_token and not (args.app_secret or args.refresh_token):
        parser.error("--save-token needs --app-secret (exchange) or --refresh-token to have anything to save")
    if args.app_secret and args.refresh_token:
        parser.error("use either --app-secret (exchange) or --refresh-token, not both")
    token = args.token.strip()
    if not token:
        parser.error("missing token: set IG_ACCESS_TOKEN or pass --token")
    version = args.api_version.strip()
    if not version.startswith("v"):
        parser.error("--api-version must look like v25.0")

    try:
        existing = load_tracker(args.output)
    except ValueError as exc:
        print(f"Error: {exc}")
        return 1

    client = GraphClient(secrets=[token, args.app_secret])

    if args.app_secret:
        print("[1/4] Exchanging for long-lived token...")
        token, expires_at = exchange_long_lived_token_info(token, args.app_secret, client)
        if args.save_token:
            save_token(args.save_token, token, expires_at)
    elif args.refresh_token:
        print("[1/4] Refreshing long-lived token...")
        token, expires_at = refresh_long_lived_token(token, client)
        if args.save_token:
            save_token(args.save_token, token, expires_at)
    else:
        print("[1/4] Using provided token")

    print("[2/4] Fetching profile...")
    profile = get_profile(token, version, client)
    handle = f"@{profile['username']}" if profile["username"] else ""
    if handle:
        print(f"  Username: {handle}")

    print("[3/4] Listing media (stories skipped)...")
    items = list_media(token, version, client, since=since, limit=args.limit or None)
    print(f"  Found {len(items)} media item(s)")
    if not items:
        print("No media found. Check the token scope (instagram_business_basic) and that the account is Professional.")
        return 1

    print("[4/4] Fetching insights" + ("" if args.no_comments else " and comments") + "...")
    print(describe_timezone(tz_name, tz_source))
    captured_at = now_iso()
    state: Dict[str, Any] = {}
    fetched: List[Tuple[dict, bool]] = []
    for i, item in enumerate(items, 1):
        print(f"  Processing {i}/{len(items)}: {item.get('id')}")
        fetched.append(build_ig_post(item, token, version, client, tz, not args.no_comments, captured_at, state))

    tracker = merge_into_tracker(
        existing, fetched, {"handle": handle, "source": "api", "timezone": tz_name},
    )
    atomic_write_json(args.output, tracker, backup=True, keep=5)
    print(f"\nDone! Saved {len(tracker['posts'])} posts to {args.output} ({len(fetched)} refreshed)")
    print_incomplete_summary([p for p, _ in fetched])
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except requests.RequestException as exc:  # GraphAPIError subclasses this
        status = getattr(exc, "status_code", None)
        code = getattr(exc, "code", None)
        print(f"Error: Instagram API request failed (HTTP {status or 'network'}"
              f"{', code ' + str(code) if code is not None else ''}). Token and request URL were not logged.")
        sys.exit(1)
