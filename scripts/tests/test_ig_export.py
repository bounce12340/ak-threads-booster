"""Tests for parse_ig_export.py (no network)."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS_DIR))

import _igtracker  # noqa: E402
import parse_ig_export as pe  # noqa: E402

CAPTION = "測試貼文 🌟 #標籤 @friend"
TS = 1764583200  # 2025-12-01T10:00:00Z


def moji(text: str) -> str:
    """What Meta writes: UTF-8 bytes shown as latin-1 characters."""
    return text.encode("utf-8").decode("latin-1")


def posts_json():
    return [
        {"media": [{"uri": "media/posts/a.jpg", "creation_timestamp": TS, "title": moji(CAPTION)}]},
        {"media": [{"uri": "media/posts/b1.jpg", "creation_timestamp": TS + 100},
                   {"uri": "media/posts/b2.jpg", "creation_timestamp": TS + 100},
                   {"uri": "media/posts/b3.mp4", "creation_timestamp": TS + 100}],
         "title": moji("輪播說明"), "creation_timestamp": TS + 100},
        {"media": [{"uri": "media/posts/v.mp4", "creation_timestamp": TS + 200, "title": "plain video"}]},
    ]


def reels_json():
    return {"ig_reels_media": [{"media": [{"uri": "media/reels/r.mp4", "creation_timestamp": TS + 300, "title": moji("短影音 #reel")}]}]}


def write_export(root: Path):
    content = root / "your_instagram_activity" / "content"
    content.mkdir(parents=True)
    (content / "posts_1.json").write_text(json.dumps(posts_json()), encoding="utf-8")
    (content / "reels.json").write_text(json.dumps(reels_json()), encoding="utf-8")
    (content / "stories.json").write_text(json.dumps({"ig_stories": [{"uri": "s.jpg", "creation_timestamp": TS, "title": "story"}]}), encoding="utf-8")


class MojibakeTests(unittest.TestCase):
    def test_repairs_chinese_and_emoji(self):
        self.assertEqual(pe.fix_mojibake(moji(CAPTION)), CAPTION)

    def test_leaves_clean_text_alone(self):
        for s in ("plain ascii", CAPTION, "café"):
            self.assertEqual(pe.fix_mojibake(s), s)

    def test_recurses(self):
        self.assertEqual(pe.fix_tree({"a": [moji("中文")]}), {"a": ["中文"]})


class ParseTests(unittest.TestCase):
    def check_raw(self, raw):
        by = {r["ts"]: r for r in raw}
        self.assertEqual(len(raw), 4)  # stories ignored
        self.assertEqual(by[TS]["caption"], CAPTION)
        self.assertEqual(by[TS]["format"], "image")
        self.assertEqual(by[TS + 100]["format"], "carousel")
        self.assertEqual(by[TS + 100]["carousel_count"], 3)
        self.assertEqual(by[TS + 100]["caption"], "輪播說明")
        self.assertEqual(by[TS + 200]["format"], "video")
        self.assertEqual(by[TS + 300]["format"], "reel")
        self.assertEqual(by[TS + 300]["caption"], "短影音 #reel")

    def test_directory(self):
        with tempfile.TemporaryDirectory() as d:
            write_export(Path(d))
            raw, _, warnings = pe.parse_export(Path(d))
            self.check_raw(raw)
            self.assertEqual(warnings, [])

    def test_zip_without_extraction(self):
        with tempfile.TemporaryDirectory() as d:
            zp = Path(d) / "export.zip"
            with zipfile.ZipFile(zp, "w") as zf:
                zf.writestr("instagram-x/your_instagram_activity/content/posts_1.json", json.dumps(posts_json()))
                zf.writestr("instagram-x/your_instagram_activity/content/reels.json", json.dumps(reels_json()))
                zf.writestr("../evil/posts_2.json", "[]")
            raw, _, _ = pe.parse_export(zp)
            self.assertEqual(len(raw), 4)
            self.assertFalse((Path(d).parent / "evil").exists())

    def test_empty_export_warns(self):
        with tempfile.TemporaryDirectory() as d:
            raw, _, warnings = pe.parse_export(Path(d))
            self.assertEqual(raw, [])
            self.assertTrue(warnings)

    def test_username_from_personal_information(self):
        data = {"profile_user": [{"string_map_data": {"Username": {"value": "creator_name"}}}]}
        self.assertEqual(pe.parse_username(data), "creator_name")


class TrackerTests(unittest.TestCase):
    def build(self, d):
        write_export(Path(d))
        raw, _, _ = pe.parse_export(Path(d))
        return pe.to_tracker_posts(raw, None)

    def test_post_shape_and_completeness(self):
        with tempfile.TemporaryDirectory() as d:
            posts = self.build(d)
        p = next(x for x in posts if x["format"] == "image")
        self.assertEqual(p["text"], CAPTION)
        self.assertEqual(p["hashtags"], ["標籤"])
        self.assertEqual(p["mentions"], ["friend"])
        self.assertEqual(p["created_at"], "2025-12-01T10:00:00+00:00")
        self.assertEqual(p["source"]["origin"], "export")
        self.assertEqual(p["source"]["data_completeness"], "captions_only")
        self.assertTrue(all(v is None for v in p["metrics"].values()))
        self.assertEqual(p["platform"], "instagram")
        ids = [x["id"] for x in posts]
        self.assertEqual(len(ids), len(set(ids)))

    def test_merge_does_not_clobber_api_metrics(self):
        api = _igtracker.build_post(post_id="1789", caption=CAPTION, created_at="2025-12-01T10:00:01+0000",
                                    media_type="IMAGE", media_product_type="FEED", permalink="https://www.instagram.com/p/AAA/")
        api["metrics"]["reach"] = 321
        api["comments"] = [{"user": "u", "text": "c", "created_at": "t"}]
        api["snapshots"] = [{"captured_at": "x", "hours_since_publish": 24, "metrics": {"reach": 300}}]
        api["source"] = {"origin": "api", "data_completeness": "full", "incomplete_fields": []}
        with tempfile.TemporaryDirectory() as d:
            new_posts = self.build(d)
        tracker, added, matched = pe.merge_export({"posts": [api], "account": {"handle": "@me"}}, new_posts, {"handle": "@x", "timezone": "UTC"})
        self.assertEqual((added, matched), (3, 1))
        kept = next(p for p in tracker["posts"] if p["id"] == "1789")
        self.assertEqual(kept["metrics"]["reach"], 321)
        self.assertEqual(kept["source"]["origin"], "api")
        self.assertEqual(len(kept["snapshots"]), 1)
        self.assertEqual(kept["comments"][0]["text"], "c")
        self.assertEqual(tracker["account"]["handle"], "@me")
        self.assertEqual(len(tracker["posts"]), 4)

    def test_cli_roundtrip_and_rerun_is_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            exp = Path(d) / "exp"
            write_export(exp)
            out = Path(d) / "ig.json"
            for _ in range(2):
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = pe.main(["--input", str(exp), "--output", str(out), "--timezone", "Asia/Taipei"])
                self.assertEqual(rc, 0)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(len(data["posts"]), 4)
            self.assertEqual(data["platform"], "instagram")
            self.assertEqual(data["account"]["timezone"], "Asia/Taipei")
            top = data["posts"][0]
            self.assertEqual(top["format"], "reel")
            self.assertEqual(top["posting_time_slot"], "Mon 18:00-23:59")


if __name__ == "__main__":
    unittest.main()
