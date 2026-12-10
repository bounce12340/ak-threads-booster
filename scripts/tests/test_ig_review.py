"""Tests for ig_review.py (no network)."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS_DIR))

import ig_review as rv  # noqa: E402

BASE = datetime(2026, 10, 1, 3, 0, tzinfo=timezone.utc)


def post(i, fmt="reel", days=0, reach=1000, likes=50, shares=10, saved=10, comments=5, snaps=None, completeness="full", **extra):
    created = BASE + timedelta(days=days)
    m = {k: None for k in ("views", "reach", "likes", "comments", "saved", "shares", "reposts", "total_interactions",
                           "follows", "profile_visits", "avg_watch_time_ms", "total_view_time_ms", "skip_rate")}
    m.update({"reach": reach, "likes": likes, "shares": shares, "saved": saved, "comments": comments, "views": reach * 2})
    if fmt == "reel":
        m.update({"avg_watch_time_ms": 5000, "skip_rate": 0.3})
    m.update(extra)
    return {"id": f"p{i}", "platform": "instagram", "format": fmt, "created_at": created.isoformat(),
            "permalink": f"https://www.instagram.com/{'reel' if fmt == 'reel' else 'p'}/C{i}/", "shortcode": f"C{i}",
            "text": f"caption {i}", "metrics": m, "snapshots": snaps or [],
            "source": {"origin": "api", "data_completeness": completeness, "incomplete_fields": []}}


def snap(p, hours, scale=1.0):
    created = datetime.fromisoformat(p["created_at"])
    return {"captured_at": (created + timedelta(hours=hours)).isoformat(), "hours_since_publish": hours,
            "metrics": {k: (v * scale if isinstance(v, (int, float)) else v) for k, v in p["metrics"].items()}}


def tracker(posts, last_updated=None):
    return {"platform": "instagram", "posts": posts, "last_updated": last_updated or (BASE + timedelta(days=200)).isoformat()}


class StatTests(unittest.TestCase):
    def test_quantiles_and_percentile(self):
        vals = [1, 2, 3, 4, 5]
        self.assertEqual(rv.quantile(vals, 0.5), 3)
        self.assertEqual(rv.quantile(vals, 0.25), 2)
        self.assertEqual(rv.quantile(vals, 0.75), 4)
        self.assertEqual(rv.percentile_rank(3, vals), 50.0)
        self.assertEqual(rv.percentile_rank(10, vals), 100.0)
        self.assertIsNone(rv.percentile_rank(1, []))

    def test_confidence_tiers(self):
        self.assertEqual([rv.tier_for(n) for n in (0, 4, 5, 14, 15, 40)], ["low", "low", "medium", "medium", "high", "high"])


class SelectionTests(unittest.TestCase):
    def test_find_target_variants(self):
        ps = [post(1, days=0), post(2, days=1), post(3, "image", days=2)]
        self.assertEqual(rv.find_target(ps, "p2", None, False)["id"], "p2")
        self.assertEqual(rv.find_target(ps, None, "https://instagram.com/p/C3/?igsh=abc", False)["id"], "p3")
        self.assertEqual(rv.find_target(ps, None, None, True)["id"], "p3")
        self.assertIsNone(rv.find_target(ps, "nope", None, False))

    def test_baseline_same_group_only_and_prior_and_window(self):
        ps = [post(i, "reel", days=i) for i in range(10)] + [post(20 + i, "image", days=i) for i in range(5)]
        target = post(99, "reel", days=11)
        base = rv.select_baseline(ps, target, "reel", 4)
        self.assertEqual(len(base), 4)
        self.assertTrue(all(p["format"] == "reel" for p in base))
        self.assertEqual(base[0]["id"], "p9")  # most recent first
        feed = rv.select_baseline(ps, post(98, "carousel", days=11), "feed", 20)
        self.assertEqual(len(feed), 5)  # image + carousel + video share the feed group

    def test_captions_only_posts_excluded_from_baseline(self):
        empty = post(1, "reel", days=1)
        empty["metrics"] = {k: None for k in empty["metrics"]}
        self.assertEqual(rv.select_baseline([empty], post(9, "reel", days=5), "reel", 20), [])


class ReviewTests(unittest.TestCase):
    def posts(self, n=20):
        return [post(i, "reel", days=i, reach=1000 + 10 * i, likes=40 + i, shares=8 + (i % 3), saved=8 + (i % 4), comments=4 + (i % 2))
                for i in range(n)]

    def test_above_baseline_and_ratios(self):
        ps = self.posts(20)
        target = post(100, "reel", days=30, reach=5000, likes=500, shares=200, saved=200, comments=60)
        r = rv.build_review(tracker(ps + [target]), target, 20)
        self.assertEqual(r["verdict"]["code"], "above")
        self.assertEqual(r["confidence"]["tier"], "high")
        row = {m["key"]: m for m in r["metrics"]}
        self.assertAlmostEqual(row["shares_per_reach"]["value"], 0.04)
        self.assertEqual(row["shares_per_reach"]["percentile"], 100.0)
        self.assertIn("avg_watch_time_ms", row)
        self.assertIn("views_per_reach", row)
        self.assertEqual(r["basis"]["type"], "latest")
        self.assertIn("未做同齡比較", r["basis"]["note"])

    def test_below_baseline_and_weakest_gets_suggestion(self):
        ps = self.posts(8)
        target = post(100, "reel", days=30, reach=200, likes=2, shares=0, saved=0, comments=0)
        r = rv.build_review(tracker(ps + [target]), target, 20)
        self.assertEqual(r["verdict"]["code"], "below")
        self.assertEqual(r["confidence"]["tier"], "medium")
        self.assertTrue(r["next_steps"])

    def test_skip_rate_is_inverted(self):
        ps = self.posts(8)
        target = post(100, "reel", days=30, skip_rate=0.9)
        r = rv.build_review(tracker(ps + [target]), target, 20)
        row = {m["key"]: m for m in r["metrics"]}
        self.assertEqual(row["skip_rate"]["percentile"], 100.0)
        self.assertFalse(row["skip_rate"]["higher_is_better"])
        self.assertEqual(rv.effective_percentile(row["skip_rate"]), 0.0)

    def test_small_sample_is_low_confidence(self):
        ps = self.posts(3)
        target = post(100, "reel", days=30)
        r = rv.build_review(tracker(ps + [target]), target, 20)
        self.assertEqual(r["confidence"]["tier"], "low")

    def test_no_baseline_is_unknown_not_fabricated(self):
        target = post(100, "reel", days=30)
        r = rv.build_review(tracker([target]), target, 20)
        self.assertEqual(r["verdict"]["code"], "unknown")
        self.assertIsNone(r["strongest"])

    def test_captions_only_target_has_no_verdict_and_lists_missing(self):
        ps = self.posts(10)
        target = post(100, "image", days=30)
        target["metrics"] = {k: None for k in target["metrics"]}
        target["source"]["data_completeness"] = "captions_only"
        r = rv.build_review(tracker(ps + [target]), target, 20)
        self.assertEqual(r["confidence"]["tier"], "none")
        self.assertEqual(r["verdict"]["code"], "unknown")
        self.assertIn("reach", r["missing"])
        self.assertIn("缺少的資料", rv.render_markdown(r))

    def test_partial_completeness_caps_confidence(self):
        ps = self.posts(20)
        target = post(100, "reel", days=30, completeness="partial")
        r = rv.build_review(tracker(ps + [target]), target, 20)
        self.assertEqual(r["confidence"]["tier"], "medium")

    def test_missing_metric_never_zero(self):
        ps = self.posts(10)
        target = post(100, "reel", days=30, saved=None)
        r = rv.build_review(tracker(ps + [target]), target, 20)
        row = {m["key"]: m for m in r["metrics"]}
        self.assertIsNone(row["saved"]["value"])
        self.assertIsNone(row["saved_per_reach"]["value"])
        self.assertIn("saved", r["missing"])

    def test_age_normalised_bucket_used_when_snapshots_exist(self):
        ps = self.posts(6)
        for p in ps:
            p["snapshots"] = [snap(p, 24, 0.5), snap(p, 72, 0.9), snap(p, 600, 1.0)]
        target = post(100, "reel", days=30, reach=900, likes=45, shares=9, saved=9, comments=4)
        target["snapshots"] = [snap(target, 25, 0.5), snap(target, 74, 0.9)]
        tr = tracker(ps + [target], last_updated=(BASE + timedelta(days=30, hours=75)).isoformat())
        r = rv.build_review(tr, target, 20)
        self.assertEqual(r["basis"]["type"], "snapshot")
        self.assertEqual(r["basis"]["bucket_hours"], 72)
        self.assertIn("72 小時", r["basis"]["note"])
        self.assertFalse(r["basis"]["provisional"])

    def test_young_post_is_provisional(self):
        ps = self.posts(10)
        target = post(100, "reel", days=30)
        target["snapshots"] = [snap(target, 5, 0.2)]
        r = rv.build_review(tracker(ps + [target]), target, 20)
        self.assertTrue(r["basis"]["provisional"])
        self.assertIn("暫定", r["basis"]["note"])

    def test_markdown_is_traditional_chinese_decision_first(self):
        ps = self.posts(10)
        target = post(100, "reel", days=30, reach=3000, likes=300, shares=100, saved=100, comments=30)
        md = rv.render_markdown(rv.build_review(tracker(ps + [target]), target, 20))
        self.assertLess(md.index("表現判定"), md.index("指標對照"))
        self.assertIn("最強訊號", md)
        self.assertIn("最弱訊號", md)
        self.assertIn("下一步可試", md)


class CliTests(unittest.TestCase):
    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = rv.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_json_output_and_latest(self):
        ps = [post(i, "reel", days=i) for i in range(8)]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "ig.json"
            path.write_text(json.dumps(tracker(ps)), encoding="utf-8")
            rc, out, _ = self.run_cli(["--tracker", str(path), "--latest", "--json"])
            self.assertEqual(rc, 0)
            data = json.loads(out)
            self.assertEqual(data["post"]["id"], "p7")
            self.assertEqual(data["baseline"]["n_posts"], 7)
            rc, out, _ = self.run_cli(["--tracker", str(path), "--permalink", "https://www.instagram.com/reel/C3/?utm=1"])
            self.assertEqual(rc, 0)
            self.assertIn("p3", out)

    def test_format_override_changes_group(self):
        ps = [post(i, "reel", days=i) for i in range(6)] + [post(10 + i, "image", days=i) for i in range(6)]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "ig.json"
            path.write_text(json.dumps(tracker(ps)), encoding="utf-8")
            rc, out, _ = self.run_cli(["--tracker", str(path), "--post", "p11", "--format", "reel", "--json"])
            self.assertEqual(json.loads(out)["post"]["format"], "reel")

    def test_missing_tracker_and_post(self):
        rc, _, err = self.run_cli(["--tracker", "/nonexistent/ig.json", "--latest"])
        self.assertEqual(rc, 1)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "ig.json"
            path.write_text(json.dumps(tracker([post(1)])), encoding="utf-8")
            rc, _, err = self.run_cli(["--tracker", str(path), "--post", "zzz"])
            self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
