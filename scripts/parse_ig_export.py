#!/usr/bin/env python3
"""
AK-Threads-Booster: import Instagram posts and reels from the
"Download your information" JSON export (no API token needed).

Usage:
    python parse_ig_export.py --input <export dir or .zip> [--timezone Asia/Taipei]
                              [--output ig_daily_tracker.json]

How to get the export: Instagram > Accounts Center > Your information and
permissions > Download your information > Some of your information > choose
"Content" (posts, reels) > Format: JSON > Create files.

What is imported: captions, timestamps, carousel item counts, format. The
export carries NO reach/views/likes insights, so imported posts get
source.origin "export", data_completeness "captions_only" and null metrics.
If the output tracker already exists, posts are merged without touching
metrics/snapshots/comments that came from the API.

Meta exports store UTF-8 text as latin-1 escapes (mojibake, e.g. "æ¸¬è©¦" for
"測試"); this script repairs that so Chinese captions come out correct.
Stories are never imported.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Iterable, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _atomic import atomic_write_json, configure_utf8_stdout, post_sort_key  # noqa: E402
from _igtracker import TRACKER_NAME, build_post, load_tracker, now_iso, posts_of, same_post  # noqa: E402
from _timeutil import describe_timezone, resolve_timezone  # noqa: E402

POST_FILE_RE = re.compile(r"^posts_\d+\.json$", re.I)
REEL_FILE_NAMES = {"reels.json"}
VIDEO_EXT = (".mp4", ".mov", ".m4v", ".webm")
MAX_JSON_BYTES = 200 * 1024 * 1024


def fix_mojibake(value: str) -> str:
    """Repair UTF-8 text that Meta wrote as latin-1 escapes. Safe on clean text."""
    if not value or all(ord(c) < 128 for c in value):
        return value
    if any(ord(c) > 255 for c in value):
        return value  # already real Unicode
    try:
        return value.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value


def fix_tree(obj: Any) -> Any:
    if isinstance(obj, str):
        return fix_mojibake(obj)
    if isinstance(obj, list):
        return [fix_tree(x) for x in obj]
    if isinstance(obj, dict):
        return {fix_mojibake(k) if isinstance(k, str) else k: fix_tree(v) for k, v in obj.items()}
    return obj


# ------------------------------------------------------------ sources

def iter_export_files(path: Path) -> Iterable[Tuple[str, bytes]]:
    """Yield (posix name, bytes) of candidate JSON files from a dir or zip.

    Zip members are read in memory (never extracted), so path traversal in
    archive names cannot write anywhere.
    """
    if path.is_dir():
        for f in sorted(path.rglob("*.json")):
            if _wanted(f.as_posix()):
                if f.stat().st_size <= MAX_JSON_BYTES:
                    yield f.relative_to(path).as_posix(), f.read_bytes()
    elif path.is_file() and zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as zf:
            for info in zf.infolist():
                if info.is_dir() or not info.filename.lower().endswith(".json"):
                    continue
                if _wanted(info.filename) and info.file_size <= MAX_JSON_BYTES:
                    yield PurePosixPath(info.filename).as_posix(), zf.read(info)
    else:
        raise FileNotFoundError(f"{path} is not a directory or a .zip file")


def _wanted(name: str) -> bool:
    low = name.lower().replace("\\", "/")
    base = low.rsplit("/", 1)[-1]
    if "stories" in base or "/stories/" in low:
        return False
    return bool(POST_FILE_RE.match(base)) or base in REEL_FILE_NAMES or base == "personal_information.json"


def _file_kind(name: str) -> str:
    base = name.lower().replace("\\", "/").rsplit("/", 1)[-1]
    if base in REEL_FILE_NAMES:
        return "reel"
    if base == "personal_information.json":
        return "profile"
    return "post"


# ------------------------------------------------------------ parsing

def _entries(data: Any) -> List[dict]:
    """Top-level list of entries from either a bare list or a wrapper dict."""
    if isinstance(data, list):
        return [e for e in data if isinstance(e, dict)]
    if isinstance(data, dict):
        out: List[dict] = []
        for value in data.values():
            if isinstance(value, list):
                out.extend(e for e in value if isinstance(e, dict))
        return out
    return []


def _ts(value: Any) -> Optional[int]:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    if n > 10_000_000_000:  # milliseconds
        n //= 1000
    return n if n > 0 else None


def parse_entry(entry: dict, kind: str) -> Optional[dict]:
    """One export entry -> raw post dict (caption, ts, format, media_type, count)."""
    media = [m for m in (entry.get("media") or []) if isinstance(m, dict)]
    caption = entry.get("title")
    if not isinstance(caption, str) or not caption.strip():
        caption = next((m.get("title") for m in media if isinstance(m.get("title"), str) and m["title"].strip()), "")
    ts = _ts(entry.get("creation_timestamp"))
    if ts is None:
        ts = next((t for t in (_ts(m.get("creation_timestamp")) for m in media) if t), None)
    if ts is None:
        return None
    uris = [str(m.get("uri") or "").lower() for m in media]
    n = len(media)
    if kind == "reel":
        fmt, media_type, mpt = "reel", "VIDEO", "REELS"
    elif n > 1:
        fmt, media_type, mpt = "carousel", "CAROUSEL_ALBUM", "FEED"
    elif uris and uris[0].endswith(VIDEO_EXT):
        fmt, media_type, mpt = "video", "VIDEO", "FEED"
    else:
        fmt, media_type, mpt = "image", "IMAGE", "FEED"
    return {
        "caption": (caption or "").replace("\r\n", "\n").strip(),
        "ts": ts, "format": fmt, "media_type": media_type, "media_product_type": mpt,
        "carousel_count": n if fmt == "carousel" else None,
    }


def parse_username(data: Any) -> str:
    """Best-effort Instagram username from personal_information.json."""
    try:
        for item in data.get("profile_user", []):
            val = (item.get("string_map_data") or {}).get("Username", {}).get("value")
            if val:
                return str(val)
    except AttributeError:
        pass
    return ""


def parse_export(path: Path) -> Tuple[List[dict], str, List[str]]:
    """Return (raw posts, username, warnings)."""
    raw: List[dict] = []
    username = ""
    warnings: List[str] = []
    seen_files = 0
    for name, blob in iter_export_files(path):
        seen_files += 1
        try:
            data = fix_tree(json.loads(blob.decode("utf-8")))
        except (ValueError, UnicodeDecodeError):
            warnings.append(f"{name}: not valid JSON, skipped (is this the HTML export?)")
            continue
        kind = _file_kind(name)
        if kind == "profile":
            username = username or parse_username(data)
            continue
        for entry in _entries(data):
            parsed = parse_entry(entry, kind)
            if parsed:
                raw.append(parsed)
            else:
                warnings.append(f"{name}: entry without timestamp skipped")
    if seen_files == 0:
        warnings.append("no posts_*.json / reels.json found (export must be JSON and include 'Content')")
    return raw, username, warnings


# ------------------------------------------------------------ tracker

def _iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def to_tracker_posts(raw: List[dict], tz) -> List[dict]:
    posts: List[dict] = []
    used: Dict[str, int] = {}
    for r in raw:
        digest = hashlib.sha1(r["caption"].encode("utf-8")).hexdigest()[:6]
        pid = f"export_{r['ts']}_{digest}"
        used[pid] = used.get(pid, 0) + 1
        if used[pid] > 1:
            pid = f"{pid}_{used[pid]}"
        post = build_post(
            post_id=pid, caption=r["caption"], created_at=_iso(r["ts"]), media_type=r["media_type"],
            media_product_type=r["media_product_type"], carousel_count=r["carousel_count"],
            tz=tz, origin="export", fmt=r["format"],
        )
        post["source"] = {
            "origin": "export", "data_completeness": "captions_only",
            "incomplete_fields": ["metrics", "comments", "permalink"],
        }
        posts.append(post)
    return posts


def merge_export(existing: Optional[dict], new_posts: List[dict], account: dict) -> Tuple[dict, int, int]:
    """Merge without clobbering API data. Returns (tracker, added, matched)."""
    tracker = dict(existing) if existing else {"schema_version": 1}
    posts = posts_of(existing) if existing else []
    ids = {str(p.get("id")) for p in posts}
    added = matched = 0
    for new in new_posts:
        hit = None
        if new["id"] in ids:
            hit = next(p for p in posts if str(p.get("id")) == new["id"])
        else:
            hit = next((p for p in posts if same_post(p, new)), None)
        if hit is None:
            posts.append(new)
            ids.add(new["id"])
            added += 1
            continue
        matched += 1
        # Only fill gaps; never touch metrics, snapshots, comments or source of API posts.
        for key in ("text", "carousel_count", "format", "media_type", "media_product_type", "created_at"):
            if hit.get(key) in (None, "") and new.get(key) not in (None, ""):
                hit[key] = new[key]
        if hit.get("text") == new.get("text"):
            for key in ("word_count", "hashtags", "hashtag_count", "mentions"):
                if hit.get(key) in (None, [], 0) and new.get(key):
                    hit[key] = new[key]
        if not hit.get("posting_time_slot"):
            hit["posting_time_slot"] = new.get("posting_time_slot")
    posts.sort(key=post_sort_key, reverse=True)
    acct = dict(tracker.get("account") or {})
    for k, v in account.items():
        if v and not acct.get(k):
            acct[k] = v
    tracker.update({"platform": "instagram", "account": acct, "posts": posts, "last_updated": now_iso()})
    return tracker, added, matched


def main(argv: Optional[List[str]] = None) -> int:
    configure_utf8_stdout()
    parser = argparse.ArgumentParser(description="Import Instagram posts/reels from a 'Download your information' JSON export")
    parser.add_argument("--input", required=True, help="Export folder or .zip")
    parser.add_argument("--timezone", default="", help="IANA timezone, e.g. Asia/Taipei")
    parser.add_argument("--output", default=TRACKER_NAME, help=f"Output tracker (default {TRACKER_NAME})")
    args = parser.parse_args(argv)
    try:
        tz_name, tz, tz_source = resolve_timezone(args.timezone)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        existing = load_tracker(args.output)
    except ValueError as exc:
        print(f"Error: {exc}")
        return 1
    try:
        raw, username, warnings = parse_export(Path(args.input))
    except (OSError, zipfile.BadZipFile) as exc:
        print(f"Error: cannot read export: {exc}")
        return 1
    for w in warnings:
        print(f"  Warning: {w}")
    if not raw:
        print("No posts or reels found; nothing written.")
        return 1
    print(describe_timezone(tz_name, tz_source))
    new_posts = to_tracker_posts(raw, tz)
    handle = f"@{username}" if username else ""
    tracker, added, matched = merge_export(existing, new_posts, {"handle": handle, "source": "export", "timezone": tz_name})
    atomic_write_json(args.output, tracker, backup=True, keep=5)
    print(f"Done! {added} new, {matched} matched existing posts; {len(tracker['posts'])} total in {args.output}")
    print("Imported posts have captions only (data_completeness: captions_only); run fetch_instagram.py for insights.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
