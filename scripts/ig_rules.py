"""Instagram platform rules and text extractors (stdlib only, Python 3.9+).

Every constant cites its row in docs/research/instagram-api-and-rules-2026-12.md ("research doc")
with the confidence level recorded there: H = official page read directly, M = official but
summarised / reliable secondary, L = third party or conflicting.  Rules change often; re-check
before treating a low-confidence value as a hard limit.
"""

from __future__ import annotations

import re
from typing import List

# ------------------------------------------------------------------ caption --
CAPTION_MAX = 2200            # research B "Caption max length" -- H (API container docs)
CAPTION_PREVIEW_CHARS = 125   # research B "Chars before ...more" -- L (third-party heuristic; varies by device/line breaks)
HASHTAG_SOFT_LIMIT = 5        # research B "Hashtag limit": in-app cap rolled out from 2025-12-18 -- M (secondary quoting official post)
HASHTAG_HARD_LIMIT = 30       # research B "Hashtag limit": older limit, API doc still says 30 -- M
MENTION_LIMIT = 20            # research B "@mentions" -- M (API doc)
ALT_TEXT_MAX = 1000           # research B "Alt text" (image posts, API, 2025-03-24) -- H
COLLABORATOR_MAX = 3          # research B "Collaborators" -- M

# ----------------------------------------------------------------- carousel --
CAROUSEL_MAX_ITEMS = 20       # research B "Carousel items" (API: up to 20 mixed) -- M
CAROUSEL_MIN_ITEMS = 2        # API requires at least 2 children -- M (general API knowledge, not a research-doc row)

# -------------------------------------------------------------------- reels --
REEL_MIN_S = 3                # research B "Reels duration - API" 3 s min -- M
REEL_RECOMMEND_MAX_S = 180    # research B "Reels duration - in-app": 3 min or less for recommendations (creators.instagram.com) -- M
REEL_API_MAX_S = 900          # research B "Reels duration - API" 15 min -- M
REEL_MAX_BYTES = 300 * 1024 * 1024  # research B API 300 MB -- M
REEL_FPS_MIN = 23             # research B API 23-60 fps -- M
REEL_FPS_MAX = 60
REEL_ASPECT = 9 / 16          # research B "Reels shape": vertical 9:16, no borders (creators.instagram.com) -- M
REEL_ASPECT_TOLERANCE = 0.02  # my tolerance for rounding of 1080x1920-like encodes
REEL_SAFE_ZONE_ASPECT = 4 / 5  # research B "Reels safe zone": central 4:5 (Planoly, third party) -- L
STORY_VIDEO_MAX_S = 60        # research B "Story" -- M
STORY_VIDEO_MAX_BYTES = 100 * 1024 * 1024

# ------------------------------------------------------------- feed images --
IMAGE_ASPECT_MIN = 4 / 5      # research B "Feed image (API)": 4:5 .. 1.91:1 -- H
IMAGE_ASPECT_MAX = 1.91
IMAGE_WIDTH_MIN = 320         # research B "Feed image (API)": width 320-1440 px -- H
IMAGE_WIDTH_MAX = 1440
IMAGE_MAX_BYTES = 8 * 1024 * 1024  # research B "Feed image (API)": <= 8 MB -- H
IMAGE_API_FORMATS = ("jpeg",)  # API accepts JPEG only -- H (the app converts uploads; only matters for API publishing)
GRID_ASPECT = 3 / 4           # research B "Profile grid": tile 3:4, centre-cropped -- M (change) / L (px)

# ------------------------------------------------------- recommendation ----
# research B "Recommendation eligibility" Source A/B -- M-H: watermarked, blurry, bordered, text-covered,
# unoriginal and engagement-bait content is not recommended to non-followers.
RECOMMENDATION_RULES_NOTE = "creators.instagram.com recommendations-eligibility / recommendations-and-originality"

# ------------------------------------------------------------- extractors --
# Hashtag body: letters/digits/underscore in any script (\w covers CJK, kana, hangul).  Stops at
# whitespace and punctuation (ASCII and CJK), and does not start inside a word (so a URL fragment
# "page#section" or an email-like "a#b" is not a hashtag).
_TAG_BODY = r"[\w·]+"
_HASHTAG_RE = re.compile(r"(?<![\w&/])[#＃](" + _TAG_BODY + r")", re.UNICODE)
# Instagram usernames: letters, digits, '.', '_' (max 30); trailing '.' is punctuation, not part of the name.
_MENTION_RE = re.compile(r"(?<![\w.@/])[@＠]([A-Za-z0-9_](?:[A-Za-z0-9_.]{0,28}[A-Za-z0-9_])?)")


def extract_hashtags(text: str) -> List[str]:
    """Hashtags in order of first appearance, without '#', de-duplicated case-insensitively.

    Handles CJK (``#一人公司``) and the full-width ``＃``.  Pure-digit tags (``#1``) are kept: Instagram
    accepts them, so they count toward the limit.
    """
    out: List[str] = []
    seen = set()
    for m in _HASHTAG_RE.finditer(text or ""):
        tag = m.group(1).strip("·")
        if not tag:
            continue
        key = tag.casefold()
        if key not in seen:
            seen.add(key)
            out.append(tag)
    return out


def extract_mentions(text: str) -> List[str]:
    """@mentions in order of first appearance, without '@', de-duplicated case-insensitively."""
    out: List[str] = []
    seen = set()
    for m in _MENTION_RE.finditer(text or ""):
        name = m.group(1)
        key = name.casefold()
        if key not in seen:
            seen.add(key)
            out.append(name)
    return out
