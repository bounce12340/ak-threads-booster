"""Shared helpers for the Instagram tracker (ig_daily_tracker.json).

Used by fetch_instagram.py, parse_ig_export.py and ig_review.py.

Schema notes (see templates/ig-tracker-template.json):
  * the caption lives in ``text`` (same field the Threads tracker uses, so
    ``voice.py --tracker ig_daily_tracker.json`` reads IG captions unchanged);
  * every metric is optional: ``None`` means "not available", never 0;
  * ``format`` is one of reel / image / carousel / video.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _textutil import count_words  # noqa: E402
from _timeutil import parse_timestamp, posting_time_slot  # noqa: E402

try:  # shared contract with the rules module
    from ig_rules import extract_hashtags, extract_mentions  # noqa: E402
except ImportError:  # pragma: no cover - defensive fallback only
    _TAG = re.compile(r"(?<![\w&/])[#＃]([\w·]+)", re.UNICODE)
    _MEN = re.compile(r"(?<![\w.@/])[@＠]([A-Za-z0-9_](?:[A-Za-z0-9_.]{0,28}[A-Za-z0-9_])?)")

    def extract_hashtags(text: str) -> List[str]:  # type: ignore[no-redef]
        seen: List[str] = []
        for m in _TAG.findall(text or ""):
            if m.lower() not in {s.lower() for s in seen}:
                seen.append(m)
        return seen

    def extract_mentions(text: str) -> List[str]:  # type: ignore[no-redef]
        seen: List[str] = []
        for m in _MEN.findall(text or ""):
            if m.lower() not in {s.lower() for s in seen}:
                seen.append(m)
        return seen


TRACKER_NAME = "ig_daily_tracker.json"
FORMATS = ("reel", "image", "carousel", "video")

METRIC_KEYS = (
    "views", "reach", "likes", "comments", "saved", "shares", "reposts",
    "total_interactions", "follows", "profile_visits",
    "avg_watch_time_ms", "total_view_time_ms", "skip_rate",
)


def empty_metrics() -> Dict[str, Optional[float]]:
    return {k: None for k in METRIC_KEYS}


def derive_format(media_type: Optional[str], media_product_type: Optional[str]) -> str:
    """reel / image / carousel / video from Graph media_type + media_product_type."""
    mpt = (media_product_type or "").upper()
    mt = (media_type or "").upper()
    if mpt == "REELS":
        return "reel"
    if mt == "CAROUSEL_ALBUM":
        return "carousel"
    if mt == "VIDEO":
        return "video"
    return "image"


def shortcode_from_permalink(permalink: Optional[str]) -> Optional[str]:
    m = re.search(r"instagram\.com/(?:[^/]+/)?(?:p|reel|reels|tv)/([^/?#]+)", permalink or "")
    return m.group(1) if m else None


def normalize_permalink(url: Optional[str]) -> str:
    """Lower-case host + path without query/fragment/trailing slash."""
    text = (url or "").strip()
    text = re.sub(r"[?#].*$", "", text)
    text = re.sub(r"^https?://(www\.)?", "", text, flags=re.I).rstrip("/")
    return text.lower()


def to_utc_iso(value: Any) -> str:
    dt = parse_timestamp(value, assume_utc=True)
    if dt is None:
        return str(value or "")
    return dt.astimezone(timezone.utc).isoformat()


def build_post(
    *,
    post_id: str,
    caption: str,
    created_at: str,
    media_type: str,
    media_product_type: Optional[str],
    permalink: str = "",
    shortcode: Optional[str] = None,
    carousel_count: Optional[int] = None,
    tz=None,
    origin: str = "api",
    fmt: Optional[str] = None,
) -> Dict[str, Any]:
    """New tracker post with all text-derived fields filled and metrics null."""
    caption = caption or ""
    hashtags = extract_hashtags(caption)
    created_iso = to_utc_iso(created_at) if created_at else ""
    return {
        "id": str(post_id),
        "platform": "instagram",
        "format": fmt or derive_format(media_type, media_product_type),
        "media_type": media_type,
        "media_product_type": media_product_type,
        "permalink": permalink or "",
        "shortcode": shortcode or shortcode_from_permalink(permalink),
        "created_at": created_iso,
        "posting_time_slot": posting_time_slot(created_iso, tz) if created_iso else None,
        "text": caption,
        "word_count": count_words(caption),
        "hashtags": hashtags,
        "hashtag_count": len(hashtags),
        "mentions": extract_mentions(caption),
        "carousel_count": carousel_count,
        "metrics": empty_metrics(),
        "snapshots": [],
        "comments": [],
        "source": {"origin": origin, "data_completeness": "captions_only", "incomplete_fields": []},
    }


def hours_since(created_at: str, captured_at: str) -> Optional[float]:
    a = parse_timestamp(created_at, assume_utc=True)
    b = parse_timestamp(captured_at, assume_utc=True)
    if a is None or b is None:
        return None
    return round((b - a).total_seconds() / 3600, 2)


def make_snapshot(post: Dict[str, Any], captured_at: str) -> Dict[str, Any]:
    return {
        "captured_at": captured_at,
        "hours_since_publish": hours_since(post.get("created_at", ""), captured_at),
        "metrics": dict(post.get("metrics") or {}),
    }


def has_any_metric(metrics: Optional[Dict[str, Any]]) -> bool:
    return any(v is not None for v in (metrics or {}).values())


def merge_post(old: Dict[str, Any], new: Dict[str, Any], *, comments_fresh: bool = True) -> Dict[str, Any]:
    """Merge a freshly built post into an existing one.

    * unknown/user fields on ``old`` (topics, notes ...) are kept;
    * metrics: new non-null values win, old values survive where new is null;
    * snapshots: old + new appended (never dropped);
    * comments: replaced only when the new fetch succeeded;
    * text fields: filled from ``new`` when ``old`` has none.
    """
    out = dict(old)
    for key, value in new.items():
        if key in ("metrics", "snapshots", "comments", "source"):
            continue
        if key not in out or out.get(key) in (None, "", []):
            out[key] = value
        elif key in ("permalink", "shortcode", "media_type", "media_product_type", "format"):
            if value not in (None, ""):
                out[key] = value
    if (new.get("source") or {}).get("origin") == "api" and (new.get("text") or "").strip():
        for key in ("text", "word_count", "hashtags", "hashtag_count", "mentions"):
            out[key] = new[key]
    metrics = empty_metrics()
    metrics.update({k: v for k, v in (old.get("metrics") or {}).items()})
    for k, v in (new.get("metrics") or {}).items():
        if v is not None:
            metrics[k] = v
    out["metrics"] = metrics

    snaps = list(old.get("snapshots") or [])
    snaps.extend(new.get("snapshots") or [])
    out["snapshots"] = snaps

    if comments_fresh:
        out["comments"] = list(new.get("comments") or [])
    else:  # failed / skipped fetch: keep what we had (partial new data only if nothing old)
        out["comments"] = list(old.get("comments") or []) or list(new.get("comments") or [])

    nsrc = dict(new.get("source") or {})
    osrc = dict(old.get("source") or {})
    if nsrc.get("origin") == "api" or not osrc:
        osrc["origin"] = nsrc.get("origin", osrc.get("origin", "api"))
    osrc["data_completeness"] = nsrc.get("data_completeness", osrc.get("data_completeness"))
    osrc["incomplete_fields"] = nsrc.get("incomplete_fields", [])
    out["source"] = osrc
    return out


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def same_post(old: Dict[str, Any], new: Dict[str, Any]) -> bool:
    """Same publication: timestamps within 2 minutes and compatible captions.

    Used to match export-imported posts (synthetic ids) with API posts.
    """
    a = parse_timestamp(old.get("created_at"), assume_utc=True)
    b = parse_timestamp(new.get("created_at"), assume_utc=True)
    if a is None or b is None or abs((a - b).total_seconds()) > 120:
        return False
    ca, cb = _norm(old.get("text", "")), _norm(new.get("text", ""))
    return not ca or not cb or ca == cb


def load_tracker(path) -> Optional[Dict[str, Any]]:
    """Existing tracker dict, or None when missing; raises ValueError if corrupt."""
    p = Path(path)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"{p} is not valid JSON ({exc}); refusing to overwrite it") from None
    if not isinstance(data, dict):
        raise ValueError(f"{p} is not a tracker object; refusing to overwrite it")
    return data


def posts_of(tracker: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = tracker.get("posts") or []
    if isinstance(raw, dict):
        raw = list(raw.values())
    return [p for p in raw if isinstance(p, dict)]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
