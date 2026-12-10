#!/usr/bin/env python3
"""Deterministic pre-publish checks for an Instagram Reel / video / image / carousel (zero tokens).

CLI:  python scripts/ig_checks.py --format reel|image|carousel|video
          [--caption-file F | --caption TEXT] [--video F] [--images F [F ...]]
          [--transcript F(.srt/.vtt/.txt)] [--frames-out DIR] [--json]
API:  run_checks(fmt, caption=None, video=None, images=None, transcript=None, frames_out=None) -> dict

Output (``--json``): {"verdict": {...}, "checks": [{id, severity, message, evidence, source_confidence}],
"frames_for_visual_review": [{path, at, judge[]}], "skipped": [{check, reason}]}.
Severity: red = hard platform limit or recommendation-ineligible; yellow = risk / weak signal;
info = fact or prompt for a human/agent to look.  Confidence H/M/L follows the research doc
(docs/research/instagram-api-and-rules-2026-12.md); thresholds live in ig_rules.py.

Video analysis needs ffprobe/ffmpeg on PATH.  Without them the video checks are skipped (reported
under ``skipped`` plus one info check) -- the script never crashes and never installs anything.
No OCR, no speech recognition, no ML: frames are written to disk so an agent can LOOK at them.
Exit code is 0 unless the command line is misused (argparse exit 2), matching post_checks.py.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ig_rules as R  # noqa: E402
from _textutil import count_words  # noqa: E402

FORMATS = ("reel", "image", "carousel", "video")
PROBE_TIMEOUT = 30
ANALYZE_TIMEOUT = 90
FRAME_TIMEOUT = 60

_URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"'）)]+", re.I)
_EMOJI_RANGES = ((0x1F000, 0x1FAFF), (0x2600, 0x27BF), (0x2300, 0x23FF), (0x2B00, 0x2BFF), (0x2190, 0x21FF),
                 (0xFE0F, 0xFE0F), (0x200D, 0x200D), (0x20E3, 0x20E3))

# Engagement-bait phrase list is this project's own (the official pages only say "engagement bait"
# is not recommended), so the check carries confidence M and says "risk", not "violation".
_BAIT_PATTERNS = [
    (r"留言\s*[「『\"“']?\s*[+＋]\s*1", "留言 +1"),
    (r"(?:按讚|點讚|愛心).{0,8}(?:分享|留言|追蹤).{0,12}抽", "按讚分享抽獎"),
    (r"(?:留言|分享|按讚|追蹤).{0,12}抽\s*(?:獎|[一二三四五六七八九十\d]+\s*(?:位|名|人))", "留言/分享抽獎"),
    (r"(?:tag|TAG|Tag|標記|標註|@)\s*(?:你的)?\s*(?:[一二兩三四五六七八九十\d]+)\s*(?:位|個|名)?\s*(?:朋友|好友|閨蜜|同事)", "標記朋友"),
    (r"(?:留言|回覆|私訊)\s*[「『\"“'][^」』\"”'\n]{1,12}[」』\"”'].{0,16}(?:領取|獲得|索取|寄給|傳給|私訊你|就給|免費拿|拿到)", "留言關鍵字換取"),
    (r"(?:不|沒有?)分享.{0,10}(?:倒楣|厄運|詛咒|惡運)", "連鎖訊息式恐嚇"),
    (r"(?i)\bcomment\s*[\"“'‘]?[\w+]{1,15}[\"”'’]?\s*(?:below\s*)?(?:and i(?:'ll| will)|to (?:get|receive|win)|for the)", "comment \"X\" to get"),
    (r"(?i)\b(?:like|follow)\s*(?:,|and|&)\s*(?:share|comment|follow)\b.{0,25}\b(?:to win|giveaway)", "like/share to win"),
    (r"(?i)\btag\s*(?:a|an|\d+|two|three|your)\s*(?:best\s*)?friends?\b", "tag friends"),
    (r"(?i)\bshare this (?:post |video |reel )?(?:to|if|with)\b", "share this to/if"),
]
_BAIT_RES = [(re.compile(p), label) for p, label in _BAIT_PATTERNS]

_GREETING_RE = re.compile(
    r"^\s*(?:(?:大家|各位|朋友們?|親愛的|各位朋友|Hi|Hello|Hey|嗨|哈囉|哈啰|哈嘍|你好|您好|歡迎|早安|午安|晚安|"
    r"今天(?:要|來|想)|我是|我叫|這裡是|這邊是|歡迎來到|hi everyone|hello everyone|hey guys|what's up|welcome)\b|"
    r"大家好|各位好|哈囉|嗨|你好|歡迎|我是|我叫|今天(?:要|來|想)|這裡是)", re.I)


# ----------------------------------------------------------------- helpers --

def chk(cid: str, severity: str, message: str, evidence: Any = None, conf: str = "M") -> Dict[str, Any]:
    return {"id": cid, "severity": severity, "message": message, "evidence": evidence, "source_confidence": conf}


def _in(cp: int, ranges) -> bool:
    return any(a <= cp <= b for a, b in ranges)


def _emoji_count(text: str) -> int:
    return sum(1 for ch in text if _in(ord(ch), _EMOJI_RANGES) and ord(ch) not in (0xFE0F, 0x200D, 0x20E3))


def _fmt_s(x: float) -> str:
    return f"{x:.1f}".rstrip("0").rstrip(".") if x % 1 else str(int(x))


def _run(cmd: List[str], timeout: int) -> Tuple[int, str, str]:
    """Run a command; never raise.  Returns (returncode, stdout, stderr); rc -1 = could not run / timed out."""
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, "", f"{type(e).__name__}: {e}"
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


# ----------------------------------------------------------------- caption --

def check_caption(text: str, fmt: str = "reel") -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    stripped = text.strip()
    n = len(text)
    units = count_words(text)
    if not stripped:
        out.append(chk("caption.empty", "yellow", "Caption 是空的：沒有文字就沒有搜尋關鍵字，也沒有第一句鉤子。", {"chars": 0}, "M"))
        return out

    # length
    if n > R.CAPTION_MAX:
        out.append(chk("caption.length", "red", f"Caption {n} 字元，超過上限 {R.CAPTION_MAX}（多 {n - R.CAPTION_MAX}）；發佈會失敗或被截斷。",
                       {"chars": n, "limit": R.CAPTION_MAX, "cjk_aware_units": units}, "H"))
    else:
        out.append(chk("caption.length", "info", f"Caption {n}/{R.CAPTION_MAX} 字元（中文字加英文詞約 {units} 單位）。",
                       {"chars": n, "limit": R.CAPTION_MAX, "cjk_aware_units": units}, "H"))

    # preview / hook
    preview = text[:R.CAPTION_PREVIEW_CHARS]
    truncated = n > R.CAPTION_PREVIEW_CHARS
    first_line = next((l.strip() for l in text.split("\n") if l.strip()), "")
    out.append(chk(
        "caption.preview", "info",
        f"動態牆約在前 {R.CAPTION_PREVIEW_CHARS} 字元後出現「…更多」" + ("，目前預覽如下" if truncated else "；整段都在預覽內") +
        "（估計值，換行與裝置會改變；Reels 上更短）。",
        {"preview": preview + ("…更多" if truncated else ""), "preview_chars": len(preview),
         "hidden_chars": max(0, n - R.CAPTION_PREVIEW_CHARS)}, "L"))
    out += _hook_checks(first_line, preview)

    # hashtags
    tags = R.extract_hashtags(text)
    if len(tags) > R.HASHTAG_HARD_LIMIT:
        out.append(chk("caption.hashtags", "red", f"主題標籤 {len(tags)} 個，超過 {R.HASHTAG_HARD_LIMIT} 個必定發佈失敗。",
                       {"count": len(tags), "tags": tags}, "M"))
    elif len(tags) > R.HASHTAG_SOFT_LIMIT:
        out.append(chk("caption.hashtags", "yellow",
                       f"主題標籤 {len(tags)} 個；Instagram 自 2025-12 起逐步把每則 Reels／貼文上限降到 {R.HASHTAG_SOFT_LIMIT} 個，"
                       "超過的標籤可能被擋或不計入。官方立場是少而精準。",
                       {"count": len(tags), "soft_limit": R.HASHTAG_SOFT_LIMIT, "tags": tags}, "M"))
    elif tags:
        out.append(chk("caption.hashtags", "info", f"主題標籤 {len(tags)}/{R.HASHTAG_SOFT_LIMIT} 個。", {"count": len(tags), "tags": tags}, "M"))

    # mentions
    ments = R.extract_mentions(text)
    if len(ments) > R.MENTION_LIMIT:
        out.append(chk("caption.mentions", "red", f"@提及 {len(ments)} 個，超過上限 {R.MENTION_LIMIT}。",
                       {"count": len(ments), "mentions": ments}, "M"))

    # urls
    urls = [m.group(0).rstrip(".,;、，。") for m in _URL_RE.finditer(text)]
    if urls:
        out.append(chk("caption.links", "yellow",
                       f"Caption 內有 {len(urls)} 個網址：Instagram caption 裡的連結不能點（只有個人檔案連結、限時動態連結貼紙、廣告可點）。"
                       "建議改成「連結在個人檔案」，或用貼紙。",
                       {"urls": urls}, "L"))

    # engagement bait
    hits = []
    for rx, label in _BAIT_RES:
        for m in rx.finditer(text):
            hits.append({"pattern": label, "text": m.group(0)})
    if hits:
        out.append(chk("caption.engagement_bait", "yellow",
                       "疑似誘導互動（engagement bait）用語：Instagram 說明不推薦誘導按讚、留言、分享、標記的內容，可能失去推薦資格。"
                       "請改成真正想問讀者的問題。（詞表為本工具自訂，屬風險提示，不是官方清單。）",
                       {"matches": hits[:8]}, "M"))

    # shouting / emoji spam
    letters = [c for c in text if c.isalpha() and c.isascii()]
    if len(letters) >= 20:
        upper = sum(1 for c in letters if c.isupper())
        if upper / len(letters) > 0.6:
            out.append(chk("caption.all_caps", "yellow", f"英文大寫比例 {upper * 100 // len(letters)}%，讀起來像在吼；建議改成一般大小寫。",
                           {"upper_ratio": round(upper / len(letters), 2)}, "L"))
    emojis = _emoji_count(text)
    visible = len([c for c in text if not c.isspace()])
    if emojis >= 12 or (visible >= 20 and emojis / max(visible, 1) > 0.25):
        out.append(chk("caption.emoji_spam", "yellow", f"表情符號 {emojis} 個（約佔 {emojis * 100 // max(visible, 1)}%），過多會稀釋重點；建議留少數當分段記號。",
                       {"emoji": emojis, "visible_chars": visible}, "L"))
    return out


def _hook_checks(first_line: str, preview: str) -> List[Dict[str, Any]]:
    if not first_line:
        return [chk("caption.hook", "yellow", "第一行是空的：預覽區（…更多之前）沒有任何字。", {"first_line": ""}, "L")]
    problems = []
    if first_line[0] in "#＃":
        problems.append("以主題標籤開頭")
    elif first_line[0] in "@＠":
        problems.append("以 @提及 開頭")
    elif re.match(r"^\s*(?:https?://|www\.)", first_line, re.I):
        problems.append("以網址開頭")
    elif not any(c.isalnum() for c in first_line):
        problems.append("第一行只有表情符號或符號，沒有文字")
    if _emoji_count(first_line) >= 4 and len(first_line) <= 12 and not problems:
        problems.append("第一行幾乎都是表情符號")
    if problems:
        return [chk("caption.hook", "yellow",
                    f"第一句（{'、'.join(problems)}）浪費了「…更多」前最寶貴的位置；請把主命題或讀者得到的好處放在第一句。",
                    {"first_line": first_line[:80]}, "L")]
    return [chk("caption.hook", "info", "第一句已有文字，請自行確認它在 125 字內講清楚「讀者為什麼要看」。",
                {"first_line": first_line[:80]}, "L")]


# -------------------------------------------------------------- transcript --

_TS = r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})"
_CUE_RE = re.compile(rf"{_TS}\s*-->\s*{_TS}")


def _ts(h, m, s, ms) -> float:
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + int((ms + "00")[:3]) / 1000.0


def parse_transcript(path: str) -> Dict[str, Any]:
    """Return {"kind": "srt"|"vtt"|"txt", "cues": [(start, end, text)], "text": str}.  txt has no cues."""
    raw = Path(path).read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    ext = Path(path).suffix.lower()
    cues: List[Tuple[float, float, str]] = []
    if ext in (".srt", ".vtt") or _CUE_RE.search(raw):
        for block in re.split(r"\n\s*\n", raw):
            lines = block.strip("\n").split("\n")
            for i, line in enumerate(lines):
                m = _CUE_RE.search(line)
                if m:
                    g = m.groups()
                    start, end = _ts(*g[:4]), _ts(*g[4:])
                    body = " ".join(l.strip() for l in lines[i + 1:] if l.strip())
                    body = re.sub(r"<[^>]+>|\{\\[^}]*\}", "", body).strip()
                    if body:
                        cues.append((start, end, body))
                    break
        cues.sort(key=lambda c: c[0])
        kind = "vtt" if ext == ".vtt" else "srt"
        return {"kind": kind, "cues": cues, "text": " ".join(c[2] for c in cues)}
    return {"kind": "txt", "cues": [], "text": raw.strip()}


def check_transcript(path: str, has_audio: Optional[bool] = None) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    try:
        t = parse_transcript(path)
    except OSError as e:
        return [chk("transcript.unreadable", "yellow", f"讀不到逐字稿：{e}", {"path": path}, "H")]
    if not t["text"].strip():
        return [chk("transcript.empty", "yellow", "逐字稿是空的，無法判斷開場口白。", {"path": path}, "H")]
    if t["kind"] == "txt":
        first = re.split(r"(?<=[。！？!?；;])|\n", t["text"].strip(), maxsplit=1)[0].strip()
        out.append(chk("transcript.opening", "info", "純文字逐字稿沒有時間碼，無法確定前 3 秒說了什麼；以下是第一句。",
                       {"timing": "unknown", "first_sentence": first}, "H"))
        opening = first
    else:
        early = [c for c in t["cues"] if c[0] < 3.0]
        opening = " ".join(c[2] for c in early)
        first_start = t["cues"][0][0] if t["cues"] else None
        out.append(chk("transcript.opening", "info",
                       "前 3 秒口白（以字幕時間碼判斷，整句字幕會整句列出）：" + (f"「{opening}」" if opening else "（沒有字幕）"),
                       {"window_s": 3, "first_cue_start_s": first_start, "text": opening}, "H"))
        if not early:
            out.append(chk("transcript.hook", "yellow",
                           f"前 3 秒沒有口白字幕（第一句出現在 {_fmt_s(first_start)} 秒）；若也沒有字卡或強畫面，開場會偏弱。",
                           {"first_cue_start_s": first_start}, "M"))
            return out
    if _GREETING_RE.match(opening):
        out.append(chk("transcript.hook", "yellow",
                       "開場是問候或自我介紹（如「大家好」「哈囉我是…」）：官方建議前 3 秒就要抓住注意力，"
                       "建議直接從結論、反差或問題開口，自我介紹放後面。",
                       {"opening": opening[:60]}, "M"))
    elif len(re.sub(r"\W", "", opening)) < 4:
        out.append(chk("transcript.hook", "yellow", "開場口白太短，前 3 秒幾乎沒有資訊。", {"opening": opening}, "M"))
    return out


# ------------------------------------------------------------------ images --

def _read_head(path: str, n: int = 2_000_000) -> bytes:
    with open(path, "rb") as f:
        return f.read(n)


def _exif_orientation(seg: bytes) -> int:
    """seg = APP1 payload after the 'Exif\\0\\0' header. Returns 1 when absent."""
    try:
        end = "<" if seg[:2] == b"II" else ">"
        off = struct.unpack(end + "I", seg[4:8])[0]
        n = struct.unpack(end + "H", seg[off:off + 2])[0]
        for i in range(n):
            e = seg[off + 2 + i * 12: off + 14 + i * 12]
            if struct.unpack(end + "H", e[:2])[0] == 0x0112:
                return struct.unpack(end + "H", e[8:10])[0]
    except (struct.error, IndexError):
        pass
    return 1


def image_info(path: str) -> Optional[Dict[str, Any]]:
    """Pixel size and format from the file header (PNG, JPEG, WebP, GIF) with the stdlib only.

    JPEG EXIF orientation 5-8 swaps width and height (phones store rotated pixels).  Falls back to
    Pillow when it is importable and the header parse fails.  Returns None when unreadable.
    """
    try:
        d = _read_head(path)
    except OSError:
        return None
    info = _parse_header(d)
    if info is None:
        try:  # optional, never required
            from PIL import Image  # type: ignore
            with Image.open(path) as im:
                info = {"format": (im.format or "").lower(), "width": im.width, "height": im.height}
        except Exception:
            return None
    info["bytes"] = os.path.getsize(path)
    return info


def _parse_header(d: bytes) -> Optional[Dict[str, Any]]:
    if d[:8] == b"\x89PNG\r\n\x1a\n" and len(d) >= 24:
        w, h = struct.unpack(">II", d[16:24])
        return {"format": "png", "width": w, "height": h}
    if d[:6] in (b"GIF87a", b"GIF89a") and len(d) >= 10:
        w, h = struct.unpack("<HH", d[6:10])
        return {"format": "gif", "width": w, "height": h}
    if d[:4] == b"RIFF" and d[8:12] == b"WEBP" and len(d) >= 30:
        tag = d[12:16]
        if tag == b"VP8X":
            w = 1 + int.from_bytes(d[24:27], "little")
            h = 1 + int.from_bytes(d[27:30], "little")
        elif tag == b"VP8L":
            b = int.from_bytes(d[21:25], "little")
            w, h = 1 + (b & 0x3FFF), 1 + ((b >> 14) & 0x3FFF)
        elif tag == b"VP8 ":
            w, h = struct.unpack("<HH", d[26:30])
            w, h = w & 0x3FFF, h & 0x3FFF
        else:
            return None
        return {"format": "webp", "width": w, "height": h}
    if d[:2] == b"\xff\xd8":
        i, orient = 2, 1
        while i + 4 <= len(d):
            if d[i] != 0xFF:
                i += 1
                continue
            m = d[i + 1]
            if m == 0xFF:
                i += 1
                continue
            if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
                i += 2
                continue
            seglen = struct.unpack(">H", d[i + 2:i + 4])[0]
            if m == 0xE1 and d[i + 4:i + 10] == b"Exif\x00\x00":
                orient = _exif_orientation(d[i + 10:i + 2 + seglen])
            if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                h, w = struct.unpack(">HH", d[i + 5:i + 9])
                if orient in (5, 6, 7, 8):
                    w, h = h, w
                return {"format": "jpeg", "width": w, "height": h, "exif_orientation": orient}
            i += 2 + seglen
        return None
    return None


def check_images(paths: List[str], fmt: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    checks: List[Dict[str, Any]] = []
    frames: List[Dict[str, Any]] = []
    infos: List[Tuple[str, Dict[str, Any]]] = []
    for p in paths:
        if not os.path.isfile(p):
            checks.append(chk("image.missing", "red", f"找不到檔案：{p}", {"path": p}, "H"))
            continue
        info = image_info(p)
        if not info:
            checks.append(chk("image.unreadable", "yellow", f"無法讀取圖片尺寸（不是 PNG/JPEG/WebP/GIF，或檔案損毀）：{os.path.basename(p)}",
                              {"path": p}, "H"))
            continue
        infos.append((p, info))

    n = len(paths)
    if fmt == "carousel":
        if n > R.CAROUSEL_MAX_ITEMS:
            checks.append(chk("carousel.count", "red", f"輪播 {n} 張，超過上限 {R.CAROUSEL_MAX_ITEMS} 張。", {"count": n, "max": R.CAROUSEL_MAX_ITEMS}, "M"))
        elif n < R.CAROUSEL_MIN_ITEMS:
            checks.append(chk("carousel.count", "red", f"輪播至少要 {R.CAROUSEL_MIN_ITEMS} 張，目前 {n} 張。", {"count": n, "min": R.CAROUSEL_MIN_ITEMS}, "M"))
        else:
            checks.append(chk("carousel.count", "info", f"輪播 {n} 張（{R.CAROUSEL_MIN_ITEMS}–{R.CAROUSEL_MAX_ITEMS} 張可發佈）。", {"count": n}, "M"))
    elif n > 1:
        checks.append(chk("image.count", "yellow", f"格式選了 image 但給了 {n} 張圖；多張圖是輪播，請改用 --format carousel。", {"count": n}, "M"))

    low, wide, bad_ratio, big, nonjpeg = [], [], [], [], []
    for p, info in infos:
        name = os.path.basename(p)
        w, h = info["width"], info["height"]
        ratio = w / h if h else 0
        if w < R.IMAGE_WIDTH_MIN:
            low.append({"file": name, "width": w})
        elif w > R.IMAGE_WIDTH_MAX:
            wide.append({"file": name, "width": w})
        if not (R.IMAGE_ASPECT_MIN - 0.005 <= ratio <= R.IMAGE_ASPECT_MAX + 0.005):
            bad_ratio.append({"file": name, "size": f"{w}x{h}", "ratio": round(ratio, 3)})
        if info["bytes"] > R.IMAGE_MAX_BYTES:
            big.append({"file": name, "bytes": info["bytes"]})
        if info["format"] not in R.IMAGE_API_FORMATS:
            nonjpeg.append({"file": name, "format": info["format"]})
    if low:
        checks.append(chk("image.width_small", "red", f"圖片寬度低於 {R.IMAGE_WIDTH_MIN} px（會被拒或畫質很差）。", {"files": low}, "H"))
    if wide:
        checks.append(chk("image.width_large", "yellow", f"圖片寬度超過 {R.IMAGE_WIDTH_MAX} px：API 發佈會被拒，App 內會被縮小；建議先縮到 1080–1440 px 寬。",
                          {"files": wide}, "H"))
    if bad_ratio:
        checks.append(chk("image.aspect", "red",
                          "圖片長寬比超出 4:5（0.8）到 1.91:1 的範圍：API 發佈會被拒，App 內會被迫裁切。建議用 4:5（1080x1350）。",
                          {"files": bad_ratio}, "H"))
    if big:
        checks.append(chk("image.size", "red", f"圖片超過 {R.IMAGE_MAX_BYTES // (1024 * 1024)} MB 上限。", {"files": big}, "H"))
    if nonjpeg:
        checks.append(chk("image.format", "info", "API 發佈只收 JPEG；App 內上傳其他格式會自動轉檔。若要用 API 排程請先轉成 JPEG。", {"files": nonjpeg}, "H"))

    if fmt == "carousel" and len(infos) >= 2:
        r0 = infos[0][1]["width"] / infos[0][1]["height"]
        odd = []
        for p, info in infos[1:]:
            r = info["width"] / info["height"]
            if abs(r - r0) / r0 > 0.02:
                odd.append({"file": os.path.basename(p), "size": f"{info['width']}x{info['height']}", "ratio": round(r, 3)})
        if odd:
            checks.append(chk("carousel.mixed_aspect", "yellow",
                              f"輪播各張比例不一致（第一張 {infos[0][1]['width']}x{infos[0][1]['height']}）：Instagram 會依第一張的比例裁切其餘各張，"
                              "邊緣文字可能被切掉。請統一成同一比例（建議 4:5）。",
                              {"first": round(r0, 3), "different": odd}, "M"))

    for idx, (p, info) in enumerate(infos):
        if fmt == "carousel":
            judge = (["這是封面／第一張：沒有點開前，讀者能一眼看出『這組內容給我什麼』嗎？標題字夠大、對比夠高嗎？",
                      "有沒有他 App 浮水印、邊框或大面積文字？重要字是否在中央 4:5 安全區內（網格預覽會裁成 3:4）？"] if idx == 0 else
                     ["這一張有沒有獨立資訊價值？字是否小到手機看不清？是否延續上一張、讓人想滑下一張？"])
            at = "slide 1 (cover)" if idx == 0 else f"slide {idx + 1}"
        else:
            judge = ["第一眼主體是否清楚？有沒有浮水印、邊框、被裁掉的重要內容？文字是否蓋住大半畫面？",
                     "網格預覽會置中裁成 3:4：重要主體是否仍在中央？"]
            at = "image"
        frames.append({"path": p, "at": at, "judge": judge})
    if infos:
        checks.append(chk("image.visual_review", "info",
                          "請實際看" + ("第一張（封面）" if fmt == "carousel" else "圖片") + "並判斷是否有鉤子；本工具只量尺寸，不判斷畫面。",
                          {"files": [p for p, _ in infos[:1 if fmt == 'carousel' else 5]]}, "L"))
    return checks, frames


# ------------------------------------------------------------------- video --

def _tools() -> Dict[str, Optional[str]]:
    return {"ffprobe": shutil.which("ffprobe"), "ffmpeg": shutil.which("ffmpeg")}


def probe_video(path: str, ffprobe: str) -> Optional[Dict[str, Any]]:
    rc, so, _ = _run([ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path], PROBE_TIMEOUT)
    if rc != 0:
        return None
    try:
        data = json.loads(so)
    except ValueError:
        return None
    streams = data.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video" and s.get("disposition", {}).get("attached_pic") != 1), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if v is None:
        return {"has_video": False, "has_audio": a is not None}
    w, h = int(v.get("width") or 0), int(v.get("height") or 0)
    rot = 0
    try:
        rot = int(float((v.get("tags") or {}).get("rotate", 0)))
    except (TypeError, ValueError):
        pass
    for sd in v.get("side_data_list") or []:
        if "rotation" in sd:
            try:
                rot = int(float(sd["rotation"]))
            except (TypeError, ValueError):
                pass
    if abs(rot) % 180 == 90:
        w, h = h, w

    def rate(s: str) -> float:
        try:
            num, den = str(s).split("/")
            return float(num) / float(den) if float(den) else 0.0
        except (ValueError, ZeroDivisionError):
            return 0.0
    fps = rate(v.get("avg_frame_rate", "0/0")) or rate(v.get("r_frame_rate", "0/0"))
    fmt = data.get("format") or {}
    dur = None
    for src in (fmt.get("duration"), v.get("duration")):
        try:
            dur = float(src)
            break
        except (TypeError, ValueError):
            continue
    try:
        size = int(fmt.get("size")) if fmt.get("size") else os.path.getsize(path)
    except (TypeError, ValueError):
        size = os.path.getsize(path)
    return {"has_video": True, "has_audio": a is not None, "width": w, "height": h, "fps": fps, "duration": dur, "bytes": size,
            "vcodec": v.get("codec_name"), "pix_fmt": v.get("pix_fmt"), "vbitrate": v.get("bit_rate"),
            "acodec": a.get("codec_name") if a else None, "rotation": rot, "container": fmt.get("format_name")}


def _crop_box(path: str, ffmpeg: str) -> Optional[Tuple[int, int]]:
    rc, _, se = _run([ffmpeg, "-hide_banner", "-t", "3", "-i", path, "-vf", "cropdetect=limit=24:round=2", "-an", "-f", "null", "-"], ANALYZE_TIMEOUT)
    if rc != 0:
        return None
    ws, hs = [], []
    for m in re.finditer(r"crop=(\d+):(\d+):(\d+):(\d+)", se):
        w, h = int(m.group(1)), int(m.group(2))
        if w >= 16 and h >= 16:
            ws.append(w)
            hs.append(h)
    return (max(ws), max(hs)) if ws else None


def _leading_silence(path: str, ffmpeg: str, dur: Optional[float]) -> Optional[float]:
    """Seconds of silence at the very start, looked at within the first 3 s.  None = could not analyse."""
    rc, _, se = _run([ffmpeg, "-hide_banner", "-t", "3", "-i", path, "-vn", "-af", "silencedetect=noise=-40dB:d=0.5", "-f", "null", "-"], ANALYZE_TIMEOUT)
    if rc != 0:
        return None
    window = min(3.0, dur) if dur else 3.0
    starts = [float(x) for x in re.findall(r"silence_start:\s*(-?[\d.]+)", se)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*(-?[\d.]+)", se)]
    if not starts or starts[0] > 0.3:
        return 0.0
    return max(0.0, min(ends[0], window)) if ends else window


def _leading_black(path: str, ffmpeg: str) -> Optional[float]:
    rc, _, se = _run([ffmpeg, "-hide_banner", "-t", "1", "-i", path, "-an", "-vf", "blackdetect=d=0.2:pix_th=0.10", "-f", "null", "-"], ANALYZE_TIMEOUT)
    if rc != 0:
        return None
    m = re.search(r"black_start:\s*(-?[\d.]+)\s+black_end:\s*(-?[\d.]+)", se)
    if not m or float(m.group(1)) > 0.1:
        return 0.0
    return max(0.0, float(m.group(2)) - float(m.group(1)))


_INSTALL_HINT = "安裝 ffmpeg（內含 ffprobe）：macOS `brew install ffmpeg`；Ubuntu/Debian `sudo apt-get install -y ffmpeg`；Windows `winget install Gyan.FFmpeg`。"
_FRAME_COMMON = ["有沒有 TikTok、CapCut、其他 App 的浮水印或 logo？（有浮水印的 Reels 不會被推薦）",
                 "畫面四周有沒有黑邊／白邊／模糊背景填充？",
                 "文字是否蓋住大半畫面？重要字是否在中央安全區（約中央 4:5）並避開底部 caption／按鈕區？"]


def check_video(path: str, fmt: str, frames_out: Optional[str], transcript_given: bool) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], Optional[Dict[str, Any]]]:
    checks: List[Dict[str, Any]] = []
    frames: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    if not os.path.isfile(path):
        return [chk("video.missing", "red", f"找不到影片檔：{path}", {"path": path}, "H")], frames, skipped, None
    tools = _tools()
    if not tools["ffprobe"]:
        checks.append(chk("video.tools_missing", "info",
                          "找不到 ffprobe，已略過所有影片檢查（長度、比例、fps、音訊、開頭靜音／黑畫面、取樣畫面）。" + _INSTALL_HINT,
                          {"ffprobe": None, "ffmpeg": tools["ffmpeg"]}, "H"))
        skipped.append({"check": "video.*", "reason": "ffprobe not on PATH. " + _INSTALL_HINT})
        return checks, frames, skipped, None
    info = probe_video(path, tools["ffprobe"])
    if info is None or not info.get("has_video"):
        checks.append(chk("video.unreadable", "red", "ffprobe 讀不到影片串流（檔案損毀或不是影片）。", {"path": path}, "H"))
        return checks, frames, skipped, None

    dur, w, h, fps, size = info["duration"], info["width"], info["height"], info["fps"], info["bytes"]
    ratio = w / h if h else 0
    # duration
    if dur is not None:
        ev = {"duration_s": round(dur, 2), "min_s": R.REEL_MIN_S, "recommend_max_s": R.REEL_RECOMMEND_MAX_S, "api_max_s": R.REEL_API_MAX_S}
        if dur < R.REEL_MIN_S:
            checks.append(chk("video.duration", "red", f"影片 {_fmt_s(dur)} 秒，短於 Reels 最短 {R.REEL_MIN_S} 秒。", ev, "M"))
        elif dur > R.REEL_API_MAX_S:
            checks.append(chk("video.duration", "red", f"影片 {_fmt_s(dur)} 秒，超過 API 上限 {R.REEL_API_MAX_S // 60} 分鐘。", ev, "M"))
        elif dur > R.REEL_RECOMMEND_MAX_S:
            checks.append(chk("video.duration", "yellow", f"影片 {_fmt_s(dur)} 秒：超過 3 分鐘的 Reels 不會被推薦給新觀眾（App 內可發，但只有追蹤者看得到）。", ev, "M"))
        else:
            checks.append(chk("video.duration", "info", f"影片 {_fmt_s(dur)} 秒（3 秒–3 分鐘內）。", ev, "M"))
    # resolution & aspect
    ev = {"width": w, "height": h, "aspect": round(ratio, 4), "rotation": info["rotation"]}
    if fmt == "reel":
        if abs(ratio - R.REEL_ASPECT) / R.REEL_ASPECT > R.REEL_ASPECT_TOLERANCE:
            checks.append(chk("video.aspect", "yellow",
                              f"畫面 {w}x{h}（{ratio:.3f}），不是 9:16（0.5625）。Reels 建議直式 9:16、無邊框；其他比例會被補黑邊或裁切，影響推薦。",
                              ev, "M"))
        else:
            checks.append(chk("video.aspect", "info", f"畫面 {w}x{h}，符合 9:16。", ev, "M"))
    else:
        if ratio < R.REEL_ASPECT * 0.98 or ratio > R.IMAGE_ASPECT_MAX + 0.01:
            checks.append(chk("video.aspect", "yellow", f"畫面 {w}x{h}（{ratio:.3f}）比例特殊（窄於 9:16 或寬於 1.91:1），顯示時會被裁切或補邊。", ev, "M"))
        else:
            checks.append(chk("video.aspect", "info", f"畫面 {w}x{h}（{ratio:.3f}）。直式 9:16 最適合 Reels。", ev, "M"))
    if min(w, h) < 720:
        checks.append(chk("video.resolution", "yellow", f"短邊只有 {min(w, h)} px：低解析度的 Reels 觸及較差，建議 1080x1920。", ev, "L"))
    # fps
    if fps and not (R.REEL_FPS_MIN <= round(fps) <= R.REEL_FPS_MAX):
        checks.append(chk("video.fps", "yellow", f"影格率 {fps:.1f} fps，不在 {R.REEL_FPS_MIN}–{R.REEL_FPS_MAX} fps：API 發佈會被拒，App 內多半會轉檔，建議先轉成 30 fps。",
                          {"fps": round(fps, 2)}, "M"))
    # size
    if size > R.REEL_MAX_BYTES:
        checks.append(chk("video.size", "red", f"檔案 {size / 1048576:.0f} MB，超過 API 上限 {R.REEL_MAX_BYTES // 1048576} MB。", {"bytes": size}, "M"))
    # codec info
    checks.append(chk("video.codec", "info",
                      f"編碼：{info['vcodec']}（{info['pix_fmt']}）" + (f"，音訊 {info['acodec']}" if info["acodec"] else "，無音訊") +
                      f"，容器 {info['container']}。API 發佈建議 H.264/AAC 的 MP4/MOV。",
                      {"vcodec": info["vcodec"], "acodec": info["acodec"], "pix_fmt": info["pix_fmt"], "bit_rate": info["vbitrate"]}, "L"))
    # audio
    if not info["has_audio"]:
        checks.append(chk("video.no_audio", "yellow", "影片沒有音軌：Mosseri 說明過靜音的 Reels 觸及較差；至少放背景音樂或口白。",
                          {"has_audio": False}, "M"))

    # deep analysis needs ffmpeg
    if not tools["ffmpeg"]:
        checks.append(chk("video.tools_missing", "info",
                          "找不到 ffmpeg，已略過：邊框偵測、開頭靜音、開頭黑畫面、取樣畫面。" + _INSTALL_HINT, {"ffmpeg": None}, "H"))
        skipped.append({"check": "video.borders,video.silent_start,video.black_start,frames", "reason": "ffmpeg not on PATH. " + _INSTALL_HINT})
    else:
        ff = tools["ffmpeg"]
        box = _crop_box(path, ff)
        if box and w and h:
            cw, ch = box
            lost_w, lost_h = (w - cw) / w, (h - ch) / h
            if lost_w > 0.04 or lost_h > 0.04:
                checks.append(chk("video.borders", "yellow",
                                  f"偵測到畫面邊框／黑邊：有效內容約 {cw}x{ch}（整幅 {w}x{h}）。有邊框的 Reels 不會被推薦，請裁掉或放大內容填滿 9:16。"
                                  "（以前 3 秒偵測，深色畫面可能誤判，請看取樣畫面確認。）",
                                  {"content": f"{cw}x{ch}", "frame": f"{w}x{h}", "lost_width_pct": round(lost_w * 100, 1), "lost_height_pct": round(lost_h * 100, 1)}, "M"))
        elif box is None:
            skipped.append({"check": "video.borders", "reason": "ffmpeg cropdetect produced no result"})
        if info["has_audio"]:
            sil = _leading_silence(path, ff, dur)
            if sil is None:
                skipped.append({"check": "video.silent_start", "reason": "ffmpeg silencedetect failed"})
            elif sil >= 1.5:
                checks.append(chk("video.silent_start", "yellow", f"開頭約 {_fmt_s(sil)} 秒沒有聲音：前 3 秒沒有口白或聲音鉤子，容易被滑走。",
                                  {"silent_s": round(sil, 2), "window_s": 3}, "M"))
        blk = _leading_black(path, ff)
        if blk is None:
            skipped.append({"check": "video.black_start", "reason": "ffmpeg blackdetect failed"})
        elif blk >= 0.5:
            checks.append(chk("video.black_start", "yellow", f"開頭約 {_fmt_s(blk)} 秒是黑畫面：第一秒沒有畫面鉤子。", {"black_s": round(blk, 2), "window_s": 1}, "M"))
        if frames_out:
            frames, fskip = extract_frames(path, ff, dur or 0.0, frames_out)
            skipped += fskip
    if not frames_out:
        skipped.append({"check": "frames", "reason": "no --frames-out given; pass a directory to get frames and a contact sheet for visual review"})
    if info["has_audio"] and not transcript_given:
        checks.append(chk("transcript.not_provided", "info",
                          "影片有聲音但沒有提供逐字稿（--transcript），因此沒有檢查開場口白；本工具不會自動做語音辨識。", {"has_audio": True}, "H"))
    return checks, frames, skipped, info


def extract_frames(path: str, ffmpeg: str, dur: float, out_dir: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    frames: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    try:
        os.makedirs(out_dir, exist_ok=True)
    except OSError as e:
        return frames, [{"check": "frames", "reason": f"cannot create {out_dir}: {e}"}]
    last = max(0.0, dur - 0.5)
    cand = [("0s", 0.0, "開場第 0 秒"), ("1s", 1.0, "第 1 秒"), ("3s", 3.0, "第 3 秒"), ("50pct", dur * 0.5, "影片中段 50%"), ("last", last, "結尾前 0.5 秒")]
    judge = {
        "0s": ["這是滑到時的第一格：有沒有視覺鉤子（人臉、動作、大字承諾、反差）？是不是黑畫面、logo 片頭或只有背景？"],
        "1s": ["第 1 秒：畫面是否已經在講『為什麼要看』？字卡是否看得清？"],
        "3s": ["第 3 秒：官方建議前 3 秒就要抓住注意力；此刻觀眾能否說出這支影片在講什麼、能得到什麼？"],
        "50pct": ["中段：畫面是否仍在推進（換鏡、字幕、資訊變化），還是一直重複？文字密度是否過高？"],
        "last": ["結尾：有沒有收束或下一步（追蹤、儲存、傳給誰）？有沒有他 App 的片尾浮水印或貼片？"],
    }
    seen: Dict[float, Dict[str, Any]] = {}
    limit = max(0.0, dur - 0.05)
    for idx, (key, t, label) in enumerate(cand):
        t = min(t, limit) if dur else 0.0
        rk = round(t, 1)
        if rk in seen:
            seen[rk]["at"] += f" / {label}"
            continue
        dest = os.path.join(out_dir, f"frame_{idx}_{key}.jpg")
        rc, _, _ = _run([ffmpeg, "-hide_banner", "-y", "-ss", f"{t:.3f}", "-i", path, "-frames:v", "1",
                         "-vf", "scale=-2:'min(720,ih)'", "-q:v", "3", dest], FRAME_TIMEOUT)
        if rc == 0 and os.path.isfile(dest) and os.path.getsize(dest) > 0:
            item = {"path": dest, "at": f"{label} ({_fmt_s(t)}s)", "judge": judge[key]}
            frames.append(item)
            seen[rk] = item
        else:
            skipped.append({"check": f"frame.{key}", "reason": f"ffmpeg could not extract a frame at {_fmt_s(t)}s"})
    sheet = os.path.join(out_dir, "contact_sheet_opening.jpg")
    rc, _, _ = _run([ffmpeg, "-hide_banner", "-y", "-t", "6", "-i", path, "-vf", "fps=2,scale=-2:360,tile=6x2", "-frames:v", "1", "-q:v", "3", sheet], FRAME_TIMEOUT)
    if rc == 0 and os.path.isfile(sheet) and os.path.getsize(sheet) > 0:
        frames.insert(0, {"path": sheet, "at": "contact sheet: first 6 s at 2 frames/s, left-to-right, top-to-bottom",
                          "judge": ["先看這張總覽：前 3 秒（左邊 6 格）的畫面有沒有變化、有沒有人臉或強視覺？節奏是慢還是有推進？"] + _FRAME_COMMON})
    else:
        skipped.append({"check": "frames.contact_sheet", "reason": "ffmpeg tile filter failed"})
    return frames, skipped


# ------------------------------------------------------------------- driver --

def _verdict(checks: List[Dict[str, Any]]) -> Dict[str, Any]:
    c = {"red": 0, "yellow": 0, "info": 0}
    for k in checks:
        c[k["severity"]] += 1
    if c["red"]:
        level, summary = "red", f"有 {c['red']} 項紅線（硬性限制或失去推薦資格），另有 {c['yellow']} 項注意：發佈前請先處理紅線。"
    elif c["yellow"]:
        level, summary = "yellow", f"沒有紅線，但有 {c['yellow']} 項注意：建議看過再發。"
    else:
        level, summary = "ok", "沒有發現紅線或注意事項；自動檢查只看規格，畫面與鉤子仍需人工看過。"
    return {"level": level, "red": c["red"], "yellow": c["yellow"], "info": c["info"], "summary": summary}


def run_checks(fmt: str, caption: Optional[str] = None, video: Optional[str] = None, images: Optional[List[str]] = None,
               transcript: Optional[str] = None, frames_out: Optional[str] = None) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []
    frames: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    if caption is not None:
        checks += check_caption(caption, fmt)
    else:
        skipped.append({"check": "caption.*", "reason": "no --caption / --caption-file given"})

    info = None
    if fmt in ("reel", "video"):
        if video:
            c, f, s, info = check_video(video, fmt, frames_out, bool(transcript))
            checks += c
            frames += f
            skipped += s
        else:
            skipped.append({"check": "video.*", "reason": "no --video given"})
        if images:
            checks.append(chk("input.ignored_images", "info", "格式為 reel/video，--images 已忽略。", {"count": len(images)}, "H"))
    else:
        if images:
            c, f = check_images(images, fmt)
            checks += c
            frames += f
        else:
            skipped.append({"check": "image.*", "reason": "no --images given"})
        if video:
            checks.append(chk("input.ignored_video", "info", "格式為 image/carousel，--video 已忽略。", {"path": video}, "H"))

    if transcript:
        checks += check_transcript(transcript, info.get("has_audio") if info else None)
    elif fmt in ("reel", "video") and not (info and info.get("has_audio")):
        skipped.append({"check": "transcript.*", "reason": "no --transcript given"})

    order = {"red": 0, "yellow": 1, "info": 2}
    checks.sort(key=lambda k: order[k["severity"]])  # stable: keeps check order inside a severity
    return {"format": fmt, "verdict": _verdict(checks), "checks": checks, "frames_for_visual_review": frames, "skipped": skipped}


def _print_human(res: Dict[str, Any]) -> None:
    print(f"結論：{res['verdict']['summary']}")
    titles = {"red": "【紅線】", "yellow": "【注意】", "info": "【資訊】"}
    for sev in ("red", "yellow", "info"):
        items = [c for c in res["checks"] if c["severity"] == sev]
        if not items:
            continue
        print(f"\n{titles[sev]}")
        for c in items:
            print(f"- [{c['id']}] {c['message']}  (信心 {c['source_confidence']})")
            if c["evidence"] not in (None, {}, []):
                print(f"    證據：{json.dumps(c['evidence'], ensure_ascii=False)}")
    if res["frames_for_visual_review"]:
        print("\n【請實際看這些畫面再判斷】")
        for f in res["frames_for_visual_review"]:
            print(f"- {f['path']}  ({f['at']})")
            for j in f["judge"]:
                print(f"    * {j}")
    if res["skipped"]:
        print("\n【略過的檢查】")
        for s in res["skipped"]:
            print(f"- {s['check']}: {s['reason']}")


def main(argv=None) -> int:
    try:
        from _atomic import configure_utf8_stdout
        configure_utf8_stdout()
    except Exception:
        pass
    p = argparse.ArgumentParser(description="Deterministic pre-publish checks for an Instagram post (Reel, video, image, carousel).")
    p.add_argument("--format", required=True, choices=FORMATS)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--caption-file", help="caption text file ('-' = stdin)")
    g.add_argument("--caption", help="caption text")
    p.add_argument("--video", help="video file (reel/video)")
    p.add_argument("--images", nargs="+", help="image files in posting order (image/carousel)")
    p.add_argument("--transcript", help="transcript file (.srt/.vtt/.txt)")
    p.add_argument("--frames-out", help="directory to write sample frames and a contact sheet for visual review")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    caption = a.caption
    if a.caption_file:
        try:
            caption = sys.stdin.read() if a.caption_file == "-" else Path(a.caption_file).read_text(encoding="utf-8-sig")
        except OSError as e:
            p.error(f"cannot read --caption-file: {e}")
    res = run_checks(a.format, caption, a.video, a.images, a.transcript, a.frames_out)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        _print_human(res)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
