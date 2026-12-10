#!/usr/bin/env python3
"""
AK-Threads-Booster: Instagram post-publish review against your own baseline.

Usage:
    python ig_review.py [--tracker ig_daily_tracker.json]
                        (--post ID | --permalink URL | --latest)
                        [--format auto|reel|image|carousel|video]
                        [--window 20] [--json]

Compares one post with the median / p25 / p75 of YOUR last N posts of the
same kind (reels vs reels; image/carousel/video vs feed posts), on counts and
per-reach ratios. Age-normalised (24h / 72h / 7d snapshot) when snapshots
allow it, otherwise latest values with a stated caveat. Never invents
metrics: anything missing is listed as missing.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _atomic import configure_utf8_stdout, parse_iso_or_min  # noqa: E402
from _igtracker import (  # noqa: E402
    TRACKER_NAME,
    has_any_metric,
    load_tracker,
    normalize_permalink,
    posts_of,
    shortcode_from_permalink,
)
from _timeutil import parse_timestamp  # noqa: E402

BUCKETS = (168, 72, 24)  # hours, tried largest first
BUCKET_LABELS = {24: "24 小時", 72: "72 小時", 168: "7 天"}
BUCKET_TOLERANCE = 0.4  # snapshot must be within +-40% of the bucket
MIN_BASELINE_FOR_PERCENTILE = 3
MIN_BUCKET_BASELINE = 3
CORE_PERCENTILE_HIGH = 60.0
CORE_PERCENTILE_LOW = 40.0

LABELS = {
    "reach": "觸及", "views": "觀看", "likes": "按讚", "comments": "留言", "saved": "收藏",
    "shares": "分享/私訊轉傳", "reposts": "轉發", "total_interactions": "總互動",
    "follows": "新增追蹤", "profile_visits": "個人檔案造訪",
    "avg_watch_time_ms": "平均觀看時間(ms)", "total_view_time_ms": "總觀看時間(ms)",
    "skip_rate": "跳過率",
    "likes_per_reach": "按讚/觸及", "shares_per_reach": "分享/觸及(私訊轉傳代理)",
    "saved_per_reach": "收藏/觸及", "comments_per_reach": "留言/觸及",
    "follows_per_reach": "追蹤/觸及", "views_per_reach": "觀看/觸及",
}

RATIOS = {
    "likes_per_reach": "likes", "shares_per_reach": "shares", "saved_per_reach": "saved",
    "comments_per_reach": "comments", "follows_per_reach": "follows", "views_per_reach": "views",
}
RAW_COUNTS = ("reach", "views", "likes", "comments", "saved", "shares", "reposts", "total_interactions",
              "follows", "profile_visits")
REEL_ONLY = ("avg_watch_time_ms", "total_view_time_ms", "skip_rate")
LOWER_IS_BETTER = {"skip_rate"}

EXPECTED = {
    "reel": ("views", "reach", "likes", "comments", "saved", "shares", "reposts", "total_interactions",
             "avg_watch_time_ms", "total_view_time_ms", "skip_rate"),
    "feed": ("views", "reach", "likes", "comments", "saved", "shares", "reposts", "total_interactions",
             "follows", "profile_visits"),
}

SUGGESTIONS = {
    "shares_per_reach": "分享/觸及偏弱：試一支「可以直接轉給某個朋友」的內容（清單、對照、冷知識），結尾點名適合轉給誰。",
    "saved_per_reach": "收藏/觸及偏弱：試把內容做成可回頭查的步驟、清單或速查表。",
    "likes_per_reach": "按讚/觸及偏弱：試改前 3 秒（Reel）或首張圖（圖文/輪播）的鉤子，讓價值一眼可見。",
    "comments_per_reach": "留言/觸及偏弱：試在結尾問一個可用一句話回答的具體問題。",
    "follows_per_reach": "追蹤/觸及偏弱：試用系列化標題或在內容中點明帳號定位，讓新觀眾知道追蹤後會得到什麼。",
    "reach": "觸及偏弱：試換一個與近期不同的主題角度，或調整發佈時段，並與同格式下一篇比較。",
    "avg_watch_time_ms": "平均觀看時間偏弱：試縮短片長、前移重點，並刪掉開場鋪陳。",
    "skip_rate": "跳過率偏高：試重寫開頭 3 秒的畫面與第一句話。",
}
STRONG_NOTE = "最強訊號可作為下一篇的延伸方向：保留這個元素，只改一個變數再測。"


# ----------------------------------------------------------- statistics

def quantile(sorted_vals: List[float], q: float) -> float:
    """Linear-interpolation quantile of an already sorted list."""
    if not sorted_vals:
        raise ValueError("empty")
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = (len(sorted_vals) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return float(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo))


def percentile_rank(value: float, population: List[float]) -> Optional[float]:
    """Mid-rank percentile (0-100) of ``value`` within ``population``."""
    if not population:
        return None
    less = sum(1 for v in population if v < value)
    equal = sum(1 for v in population if v == value)
    return round(100.0 * (less + 0.5 * equal) / len(population), 1)


# ----------------------------------------------------------- selection

def group_of(fmt: str) -> str:
    return "reel" if fmt == "reel" else "feed"


def find_target(posts: List[dict], post_id: Optional[str], permalink: Optional[str], latest: bool) -> Optional[dict]:
    if post_id:
        return next((p for p in posts if str(p.get("id")) == str(post_id)), None)
    if permalink:
        want = normalize_permalink(permalink)
        code = shortcode_from_permalink(permalink)
        for p in posts:
            if normalize_permalink(p.get("permalink")) == want and want:
                return p
        if code:
            return next((p for p in posts if p.get("shortcode") == code), None)
        return None
    if latest and posts:
        return max(posts, key=lambda p: parse_iso_or_min(p.get("created_at")))
    return None


def select_baseline(posts: List[dict], target: dict, group: str, window: int) -> List[dict]:
    """Last ``window`` posts of the same group with metrics, published before the target."""
    t = parse_iso_or_min(target.get("created_at"))
    pool = [
        p for p in posts
        if p is not target and str(p.get("id")) != str(target.get("id"))
        and group_of(p.get("format") or "image") == group
        and parse_iso_or_min(p.get("created_at")) < t
        and (has_any_metric(p.get("metrics")) or any(has_any_metric(s.get("metrics")) for s in p.get("snapshots") or []))
    ]
    pool.sort(key=lambda p: parse_iso_or_min(p.get("created_at")), reverse=True)
    return pool[:max(1, window)]


def snapshot_near(post: dict, bucket: int) -> Optional[dict]:
    best, best_gap = None, None
    for snap in post.get("snapshots") or []:
        h = snap.get("hours_since_publish")
        if not isinstance(h, (int, float)) or not has_any_metric(snap.get("metrics")):
            continue
        gap = abs(h - bucket)
        if gap <= BUCKET_TOLERANCE * bucket and (best_gap is None or gap < best_gap):
            best, best_gap = snap, gap
    return best["metrics"] if best else None


def data_age_hours(target: dict, tracker: dict, now: Optional[datetime]) -> Optional[float]:
    created = parse_timestamp(target.get("created_at"), assume_utc=True)
    if created is None:
        return None
    stamps = [parse_timestamp(s.get("captured_at"), assume_utc=True) for s in target.get("snapshots") or []]
    stamps = [s for s in stamps if s]
    captured = max(stamps) if stamps else parse_timestamp(tracker.get("last_updated"), assume_utc=True)
    captured = captured or now or datetime.now(timezone.utc)
    return round((captured - created).total_seconds() / 3600, 2)


def choose_basis(target: dict, baseline: List[dict], age: Optional[float]) -> Tuple[str, Optional[int], Dict[str, Any], List[Dict[str, Any]]]:
    """Return (kind, bucket, target_metrics, baseline_metrics_list)."""
    for bucket in BUCKETS:
        if age is not None and age < bucket * (1 - BUCKET_TOLERANCE):
            continue
        tm = snapshot_near(target, bucket)
        if not tm:
            continue
        bms = [m for m in (snapshot_near(p, bucket) for p in baseline) if m]
        if len(bms) >= MIN_BUCKET_BASELINE:
            return "snapshot", bucket, tm, bms
    bms = [p.get("metrics") or {} for p in baseline if has_any_metric(p.get("metrics"))]
    return "latest", None, dict(target.get("metrics") or {}), bms


# ----------------------------------------------------------- computation

def _num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def metric_value(metrics: Dict[str, Any], key: str) -> Optional[float]:
    if key in RATIOS:
        reach, top = _num(metrics.get("reach")), _num(metrics.get(RATIOS[key]))
        if not reach or reach <= 0 or top is None:
            return None
        return top / reach
    return _num(metrics.get(key))


def compare_metric(key: str, target_metrics: Dict[str, Any], baseline_metrics: List[Dict[str, Any]]) -> Dict[str, Any]:
    value = metric_value(target_metrics, key)
    pop = sorted(v for v in (metric_value(m, key) for m in baseline_metrics) if v is not None)
    row: Dict[str, Any] = {
        "key": key, "label": LABELS.get(key, key), "value": value, "n": len(pop),
        "median": quantile(pop, 0.5) if pop else None,
        "p25": quantile(pop, 0.25) if pop else None,
        "p75": quantile(pop, 0.75) if pop else None,
        "percentile": None, "higher_is_better": key not in LOWER_IS_BETTER,
    }
    if value is not None and len(pop) >= MIN_BASELINE_FOR_PERCENTILE:
        row["percentile"] = percentile_rank(value, pop)
    return row


def effective_percentile(row: Dict[str, Any]) -> Optional[float]:
    p = row.get("percentile")
    if p is None:
        return None
    return p if row["higher_is_better"] else round(100.0 - p, 1)


def tier_for(n: int) -> str:
    return "low" if n < 5 else ("medium" if n < 15 else "high")


def build_review(
    tracker: dict, target: dict, window: int, fmt_override: Optional[str] = None, now: Optional[datetime] = None
) -> Dict[str, Any]:
    posts = posts_of(tracker)
    fmt = fmt_override or target.get("format") or "image"
    group = group_of(fmt)
    baseline = select_baseline(posts, target, group, window)
    age = data_age_hours(target, tracker, now)
    kind, bucket, tm, bms = choose_basis(target, baseline, age)
    provisional = age is not None and age < 24

    keys = ["reach"] + list(RATIOS) + [k for k in RAW_COUNTS if k != "reach"] + (list(REEL_ONLY) if group == "reel" else [])
    keys = [k for k in dict.fromkeys(keys) if not (group == "reel" and k in ("follows", "profile_visits", "follows_per_reach"))]
    if group != "reel":
        keys = [k for k in keys if k != "views_per_reach"]
    rows = [compare_metric(k, tm, bms) for k in keys]
    by_key = {r["key"]: r for r in rows}

    core = ["reach", "likes_per_reach", "shares_per_reach", "saved_per_reach", "comments_per_reach"]
    core += ["avg_watch_time_ms", "skip_rate"] if group == "reel" else ["follows_per_reach"]
    scored = [(k, effective_percentile(by_key[k])) for k in core if effective_percentile(by_key[k]) is not None]

    completeness = (target.get("source") or {}).get("data_completeness") or "unknown"
    reasons: List[str] = []
    n_base = len(bms)
    tier = tier_for(n_base)
    reasons.append(f"同格式基準樣本 {n_base} 篇")
    if completeness == "captions_only" or not has_any_metric(tm):
        tier = "none"
        reasons.append("本篇沒有成效數據（僅有文案）")
    else:
        if completeness == "partial" and tier == "high":
            tier = "medium"
            reasons.append("本篇資料不完整（partial），信心上限為 medium")
        elif completeness == "partial":
            reasons.append("本篇資料不完整（partial）")
        if provisional and tier == "high":
            tier = "medium"
            reasons.append("發佈不足 24 小時，結果暫定")

    if not scored or tier == "none":
        verdict = {"code": "unknown", "label": "無法判定", "median_percentile": None, "signals_used": [k for k, _ in scored]}
    else:
        vals = sorted(v for _, v in scored)
        med = quantile(vals, 0.5)
        code = "above" if med >= CORE_PERCENTILE_HIGH else ("below" if med <= CORE_PERCENTILE_LOW else "at")
        label = {"above": "高於你的基準", "at": "與你的基準持平", "below": "低於你的基準"}[code]
        verdict = {"code": code, "label": label, "median_percentile": round(med, 1), "signals_used": [k for k, _ in scored]}

    strongest = weakest = None
    if scored:
        ordered = sorted(scored, key=lambda kv: kv[1])
        if len(ordered) >= 2 or ordered[0][1] is not None:
            weakest = {"key": ordered[0][0], "label": LABELS[ordered[0][0]], "effective_percentile": ordered[0][1]}
            strongest = {"key": ordered[-1][0], "label": LABELS[ordered[-1][0]], "effective_percentile": ordered[-1][1]}

    expected = EXPECTED["reel" if group == "reel" else "feed"]
    missing = [k for k in expected if _num(tm.get(k)) is None]
    reasons_map = (target.get("source") or {}).get("unavailable_reasons") or {}

    if kind == "snapshot":
        basis_note = f"同齡比較：本篇與基準貼文都取最接近 {BUCKET_LABELS[bucket]} 的快照"
    else:
        basis_note = "未做同齡比較（快照不足），使用最新數值；基準貼文通常已累積較久，對新貼文偏保守"
        if age is not None and age < 72:
            basis_note += "，本篇較新請特別保守解讀"
    if provisional:
        basis_note += "；發佈未滿 24 小時，結果僅供暫定參考"

    steps: List[str] = []
    if verdict["code"] != "unknown":
        if weakest and weakest["effective_percentile"] is not None and weakest["effective_percentile"] < 50 and weakest["key"] in SUGGESTIONS:
            steps.append(SUGGESTIONS[weakest["key"]])
        if strongest and strongest["effective_percentile"] is not None and strongest["effective_percentile"] >= 60:
            steps.append(f"最強訊號是「{strongest['label']}」。{STRONG_NOTE}")
        if tier in ("low", "medium"):
            steps.append("樣本偏少：把這些當作待驗證的假設，同一變數至少再測 2-3 篇再下結論。")
    if missing:
        steps.append("補齊缺少的指標（重新執行 fetch_instagram.py；洞察資料可能延遲至 48 小時）。")

    return {
        "post": {
            "id": target.get("id"), "permalink": target.get("permalink") or None, "format": fmt,
            "group": "reels" if group == "reel" else "feed (image/carousel/video)",
            "created_at": target.get("created_at"), "data_completeness": completeness,
        },
        "basis": {
            "type": kind, "bucket_hours": bucket, "target_age_hours": age,
            "provisional": provisional, "note": basis_note,
        },
        "baseline": {"window": window, "n_posts": n_base, "post_ids": [str(p.get("id")) for p in baseline]},
        "confidence": {"tier": tier, "reasons": reasons},
        "verdict": verdict,
        "strongest": strongest,
        "weakest": weakest,
        "metrics": rows,
        "missing": missing,
        "missing_reasons": {k: reasons_map[k] for k in missing if k in reasons_map},
        "next_steps": steps,
    }


# ----------------------------------------------------------- rendering

def _fmt_num(key: str, v: Optional[float]) -> str:
    if v is None:
        return "—"
    if key in RATIOS:
        return f"{v * 100:.2f}%"
    if key == "skip_rate":
        return f"{v:.3g}"
    return f"{v:,.0f}" if abs(v) >= 100 else f"{v:.3g}"


def render_markdown(r: Dict[str, Any]) -> str:
    p, v, c = r["post"], r["verdict"], r["confidence"]
    tier_zh = {"none": "無（沒有成效數據）", "low": "低", "medium": "中", "high": "高"}[c["tier"]]
    lines = [
        f"# IG 發佈後檢討：{p['id']}",
        "",
        f"- 格式：{p['format']}（比較對象：{p['group']}）｜發佈：{p['created_at']}",
    ]
    if p["permalink"]:
        lines.append(f"- 連結：{p['permalink']}")
    lines += [
        "",
        f"## 表現判定：{v['label']}",
        f"- 信心：{tier_zh}（{'；'.join(c['reasons'])}）",
        f"- 比較基準：最近 {r['baseline']['n_posts']} 篇同格式貼文（視窗上限 {r['baseline']['window']}）",
        f"- 比較方式：{r['basis']['note']}",
    ]
    if v["median_percentile"] is not None:
        lines.append(f"- 核心訊號百分位中位數：{v['median_percentile']}（≥60 高於、≤40 低於）")
    if r["strongest"]:
        lines.append(f"- 最強訊號：{r['strongest']['label']}（百分位 {r['strongest']['effective_percentile']}）")
    if r["weakest"]:
        lines.append(f"- 最弱訊號：{r['weakest']['label']}（百分位 {r['weakest']['effective_percentile']}）")
    lines += ["", "## 指標對照", "", "| 指標 | 本篇 | 中位數 | p25 | p75 | 百分位 | 基準篇數 |", "|---|---|---|---|---|---|---|"]
    for m in r["metrics"]:
        if m["value"] is None and m["n"] == 0:
            continue
        pct = "—" if m["percentile"] is None else f"{m['percentile']}"
        if m["percentile"] is not None and not m["higher_is_better"]:
            pct += "（越低越好）"
        lines.append(
            f"| {m['label']} | {_fmt_num(m['key'], m['value'])} | {_fmt_num(m['key'], m['median'])} | "
            f"{_fmt_num(m['key'], m['p25'])} | {_fmt_num(m['key'], m['p75'])} | {pct} | {m['n']} |"
        )
    lines.append("")
    if r["missing"]:
        names = "、".join(LABELS.get(k, k) for k in r["missing"])
        lines.append(f"## 缺少的資料\n- 本篇沒有：{names}（未補 0，也未估算）")
        lines.append("")
    if r["next_steps"]:
        lines.append("## 下一步可試")
        lines += [f"- {s}" for s in r["next_steps"]]
        lines.append("")
    lines.append("> 百分位是你自己帳號的相對位置，不是平台的保證；樣本少時請當作假設。")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    configure_utf8_stdout()
    parser = argparse.ArgumentParser(description="Review an Instagram post against your own same-format baseline")
    parser.add_argument("--tracker", default=TRACKER_NAME, help=f"Tracker file (default {TRACKER_NAME})")
    sel = parser.add_mutually_exclusive_group(required=True)
    sel.add_argument("--post", help="Post id in the tracker")
    sel.add_argument("--permalink", help="Instagram permalink (query string ignored)")
    sel.add_argument("--latest", action="store_true", help="Most recently published post")
    parser.add_argument("--format", default="auto", choices=["auto", "reel", "image", "carousel", "video"])
    parser.add_argument("--window", type=int, default=20, help="Baseline size: last N same-format posts (default 20)")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of markdown")
    args = parser.parse_args(argv)
    if args.window < 1:
        parser.error("--window must be >= 1")
    try:
        tracker = load_tracker(args.tracker)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if tracker is None:
        print(f"Error: tracker not found: {args.tracker} (run fetch_instagram.py or parse_ig_export.py first)", file=sys.stderr)
        return 1
    posts = posts_of(tracker)
    target = find_target(posts, args.post, args.permalink, args.latest)
    if target is None:
        print("Error: post not found in tracker", file=sys.stderr)
        return 1
    review = build_review(tracker, target, args.window, None if args.format == "auto" else args.format)
    if args.json:
        print(json.dumps(review, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(review))
    return 0


if __name__ == "__main__":
    sys.exit(main())
