"""Tests for fetch_instagram.py / _graphclient.py / _igtracker.py (no network)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS_DIR))

import _igtracker  # noqa: E402
import fetch_instagram as fi  # noqa: E402
from _graphclient import GraphAPIError, GraphClient  # noqa: E402

TOKEN = "IGQSECRET_TOKEN_123"
SECRET = "APPSECRET_456"


class Resp:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code = status
        self._payload = payload if payload is not None else {}
        self.headers = headers or {}

    def json(self):
        return self._payload


def gerr(code, msg="boom", status=400):
    return Resp(status, {"error": {"message": msg, "type": "OAuthException", "code": code}})


class RouteSession:
    """Routes by URL substring (first match); a list value is consumed in order."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, dict(params or {})))
        for needle, handler in self.routes:
            if needle in url:
                if isinstance(handler, list):
                    item = handler.pop(0) if len(handler) > 1 else handler[0]
                elif callable(handler):
                    item = handler(url, params or {})
                else:
                    item = handler
                if isinstance(item, Exception):
                    raise item
                return item
        raise AssertionError(f"unrouted {url}")


def client_for(routes, sleeps=None):
    sess = RouteSession(routes)
    sl = sleeps if sleeps is not None else []
    return GraphClient(session=sess, sleep=sl.append, secrets=[TOKEN, SECRET]), sess, sl


def insights_payload(**kw):
    return {"data": [{"name": k, "period": "lifetime", "values": [{"value": v}]} for k, v in kw.items()]}


def media_item(i="m1", mt="VIDEO", mpt="REELS", ts="2026-12-01T10:00:00+0000", cap="標題 #tag @bob", **extra):
    d = {"id": i, "media_type": mt, "media_product_type": mpt, "timestamp": ts, "caption": cap,
         "permalink": f"https://www.instagram.com/reel/{i}/"}
    d.update(extra)
    return d


class FormatTests(unittest.TestCase):
    def test_derive_format(self):
        f = _igtracker.derive_format
        self.assertEqual(f("VIDEO", "REELS"), "reel")
        self.assertEqual(f("CAROUSEL_ALBUM", "FEED"), "carousel")
        self.assertEqual(f("IMAGE", "FEED"), "image")
        self.assertEqual(f("VIDEO", "FEED"), "video")
        self.assertEqual(f("IMAGE", None), "image")

    def test_metric_lists_per_format(self):
        self.assertIn("reels_skip_rate", fi.metrics_for_format("reel"))
        self.assertNotIn("follows", fi.metrics_for_format("reel"))
        self.assertIn("follows", fi.metrics_for_format("carousel"))
        self.assertNotIn("ig_reels_avg_watch_time", fi.metrics_for_format("image"))


class ClientTests(unittest.TestCase):
    def test_retry_after_on_429_then_success(self):
        c, sess, sleeps = client_for([("/x", [Resp(429, {}, {"Retry-After": "7"}), Resp(200, {"ok": 1})])])
        self.assertEqual(c.get("https://graph.instagram.com/x", {"access_token": TOKEN}), {"ok": 1})
        self.assertEqual(sleeps, [7.0])

    def test_graph_rate_limit_code_on_http_400_is_retried(self):
        c, _, sleeps = client_for([("/x", [gerr(4), gerr(613), Resp(200, {"ok": 1})])])
        self.assertEqual(c.get("https://graph.instagram.com/x"), {"ok": 1})
        self.assertEqual(len(sleeps), 2)

    def test_non_rate_limit_error_not_retried_and_carries_code(self):
        c, sess, sleeps = client_for([("/x", gerr(100, "bad field"))])
        with self.assertRaises(GraphAPIError) as cm:
            c.get("https://graph.instagram.com/x")
        self.assertEqual(cm.exception.code, 100)
        self.assertFalse(cm.exception.rate_limited)
        self.assertEqual(len(sess.calls), 1)
        self.assertEqual(sleeps, [])

    def test_exhausted_rate_limit_flagged(self):
        c, _, _ = client_for([("/x", gerr(17))])
        with self.assertRaises(GraphAPIError) as cm:
            c.get("https://graph.instagram.com/x")
        self.assertTrue(cm.exception.rate_limited)

    def test_token_never_in_error_even_via_paging_url_or_message(self):
        import requests

        nxt = f"https://graph.instagram.com/v25.0/me/media?access_token={TOKEN}&after=ZZ"
        c, _, _ = client_for([("/me/media", [requests.ConnectionError(f"failed for {nxt}")])])
        c.max_attempts = 2
        with self.assertRaises(GraphAPIError) as cm:
            c.get(nxt)
        self.assertNotIn(TOKEN, str(cm.exception))
        c2, _, _ = client_for([("/y", Resp(400, {"error": {"code": 190, "message": f"Invalid access_token={TOKEN} {SECRET}"}}))])
        with self.assertRaises(GraphAPIError) as cm2:
            c2.get("https://graph.instagram.com/y")
        self.assertNotIn(TOKEN, str(cm2.exception))
        self.assertNotIn(SECRET, str(cm2.exception))


class MediaListTests(unittest.TestCase):
    def test_paging_skips_stories_and_stops_at_limit(self):
        p1 = {"data": [media_item("a"), media_item("s", mt="IMAGE", mpt="STORY")],
              "paging": {"next": f"https://graph.instagram.com/v25.0/me/media?after=1&access_token={TOKEN}"}}
        p2 = {"data": [media_item("b"), media_item("c")]}
        c, sess, _ = client_for([("after=1", Resp(200, p2)), ("/me/media", Resp(200, p1))])
        items = fi.list_media(TOKEN, "v25.0", c, limit=3)
        self.assertEqual([i["id"] for i in items], ["a", "b", "c"])
        self.assertEqual(len(sess.calls), 2)
        c2, _, _ = client_for([("after=1", Resp(200, p2)), ("/me/media", Resp(200, p1))])
        self.assertEqual([i["id"] for i in fi.list_media(TOKEN, "v25.0", c2, limit=2)], ["a", "b"])

    def test_since_stops_paging(self):
        from _timeutil import parse_timestamp

        data = {"data": [media_item("new", ts="2026-12-05T00:00:00+0000"), media_item("old", ts="2026-01-01T00:00:00+0000")],
                "paging": {"next": "https://graph.instagram.com/next"}}
        c, sess, _ = client_for([("/me/media", Resp(200, data))])
        items = fi.list_media(TOKEN, "v25.0", c, since=parse_timestamp("2026-06-01", assume_utc=True))
        self.assertEqual([i["id"] for i in items], ["new"])
        self.assertEqual(len(sess.calls), 1)

    def test_field_error_retries_with_reduced_fields(self):
        calls = []

        def handler(url, params):
            calls.append(params.get("fields"))
            return gerr(100, "field") if "children" in params["fields"] or "like_count" in params["fields"] else Resp(200, {"data": [media_item("a")]})

        c, _, _ = client_for([("/me/media", handler)])
        items = fi.list_media(TOKEN, "v25.0", c)
        self.assertEqual(len(items), 1)
        self.assertGreaterEqual(len(calls), 2)
        self.assertEqual(calls[0], fi.MEDIA_FIELDS_FULL)
        self.assertNotIn("children", calls[-1])


class InsightsTests(unittest.TestCase):
    def test_reel_all_metrics_mapped(self):
        payload = insights_payload(views=100, reach=80, saved=3, shares=4, total_interactions=20, likes=9,
                                   comments=2, reposts=1, ig_reels_avg_watch_time=4500,
                                   ig_reels_video_view_total_time=450000, reels_skip_rate=0.31)
        c, sess, _ = client_for([("/insights", Resp(200, payload))])
        state = {}
        post, fresh = fi.build_ig_post(media_item(), TOKEN, "v25.0", c, None, False, "2026-12-02T10:00:00+00:00", state)
        m = post["metrics"]
        self.assertEqual((m["avg_watch_time_ms"], m["total_view_time_ms"], m["skip_rate"]), (4500, 450000, 0.31))
        self.assertEqual(post["format"], "reel")
        self.assertEqual(post["source"]["data_completeness"], "full")
        self.assertEqual(post["hashtags"], ["tag"])
        self.assertEqual(post["mentions"], ["bob"])
        self.assertEqual(post["snapshots"][0]["hours_since_publish"], 24.0)
        self.assertNotIn("follows", sess.calls[0][1]["metric"])
        self.assertFalse(fresh)

    def test_error_triggers_per_metric_retry_and_records_unsupported(self):
        def handler(url, params):
            metric = params["metric"]
            if "," in metric:
                return gerr(100, "unsupported combo")
            if metric == "follows":
                return gerr(100, "no")
            return Resp(200, insights_payload(**{metric: 7}))

        c, _, _ = client_for([("/insights", handler)])
        item = media_item("p1", mt="IMAGE", mpt="FEED")
        post, _ = fi.build_ig_post(item, TOKEN, "v25.0", c, None, False, "2026-12-02T10:00:00+00:00", {})
        self.assertEqual(post["metrics"]["reach"], 7)
        self.assertIsNone(post["metrics"]["follows"])
        self.assertIn("follows", post["source"]["incomplete_fields"])
        self.assertEqual(post["source"]["data_completeness"], "partial")
        self.assertEqual(post["source"]["unavailable_reasons"]["follows"], "error_100")

    def test_empty_data_is_null_not_zero(self):
        c, _, _ = client_for([("/insights", Resp(200, {"data": []}))])
        post, _ = fi.build_ig_post(media_item("p2", mt="IMAGE", mpt="FEED"), TOKEN, "v25.0", c, None, False, "2026-12-02T10:00:00+00:00", {})
        self.assertTrue(all(v is None for v in post["metrics"].values()))
        self.assertEqual(post["source"]["data_completeness"], "captions_only")
        self.assertEqual(post["snapshots"], [])

    def test_node_counts_fill_likes_when_insights_empty(self):
        c, _, _ = client_for([("/insights", Resp(200, {"data": []}))])
        post, _ = fi.build_ig_post(media_item("p3", mt="IMAGE", mpt="FEED", like_count=12, comments_count=3),
                                   TOKEN, "v25.0", c, None, False, "2026-12-02T10:00:00+00:00", {})
        self.assertEqual((post["metrics"]["likes"], post["metrics"]["comments"]), (12, 3))
        self.assertNotIn("likes", post["source"]["incomplete_fields"])

    def test_rate_limit_stops_further_calls_without_crash(self):
        c, sess, _ = client_for([("/insights", gerr(4))])
        state = {}
        p1, _ = fi.build_ig_post(media_item("a"), TOKEN, "v25.0", c, None, True, "2026-12-02T10:00:00+00:00", state)
        n = len(sess.calls)
        p2, _ = fi.build_ig_post(media_item("b"), TOKEN, "v25.0", c, None, True, "2026-12-02T10:00:00+00:00", state)
        self.assertTrue(state["rate_limited"])
        self.assertEqual(len(sess.calls), n)  # no new requests once throttled
        self.assertIn("comments", p2["source"]["incomplete_fields"])
        self.assertEqual(p1["source"]["unavailable_reasons"]["reach"], "rate_limited")


class CommentsTests(unittest.TestCase):
    def test_comments_paged(self):
        p1 = {"data": [{"id": "1", "text": "hi", "timestamp": "t", "username": "u"}],
              "paging": {"next": f"https://graph.instagram.com/c?after=2&access_token={TOKEN}"}}
        p2 = {"data": [{"id": "2", "text": "yo", "timestamp": "t2", "username": "v"}]}
        c, _, _ = client_for([("after=2", Resp(200, p2)), ("/comments", Resp(200, p1))])
        got, ok = fi.fetch_media_comments("m1", TOKEN, "v25.0", c)
        self.assertTrue(ok)
        self.assertEqual([x["user"] for x in got], ["u", "v"])
        self.assertEqual(set(got[0]), {"user", "text", "created_at"})

    def test_comment_failure_keeps_old_comments_on_merge(self):
        c, _, _ = client_for([("/insights", Resp(200, insights_payload(reach=50))), ("/comments", gerr(10, status=403))])
        new, fresh = fi.build_ig_post(media_item("m9", mt="IMAGE", mpt="FEED"), TOKEN, "v25.0", c, None, True, "2026-12-03T10:00:00+00:00", {})
        self.assertFalse(fresh)
        old = dict(new, comments=[{"user": "a", "text": "kept", "created_at": "x"}], metrics={**new["metrics"], "reach": 10, "likes": 5})
        tracker = fi.merge_into_tracker({"posts": [old], "account": {"handle": "@me"}}, [(new, fresh)], {"handle": "@me", "timezone": "UTC"})
        post = tracker["posts"][0]
        self.assertEqual(post["comments"][0]["text"], "kept")
        self.assertEqual(post["metrics"]["reach"], 50)  # updated
        self.assertEqual(post["metrics"]["likes"], 5)  # old value survives a null


class MergeTests(unittest.TestCase):
    def test_snapshots_append_and_unknown_fields_survive(self):
        def make(reach, at):
            c, _, _ = client_for([("/insights", Resp(200, insights_payload(reach=reach)))])
            return fi.build_ig_post(media_item("m1", mt="IMAGE", mpt="FEED"), TOKEN, "v25.0", c, None, False, at, {})

        first, f1 = make(10, "2026-12-01T20:00:00+00:00")
        t1 = fi.merge_into_tracker(None, [(first, f1)], {"handle": "@me", "source": "api", "timezone": "UTC"})
        t1["posts"][0]["topics"] = ["mine"]
        second, f2 = make(99, "2026-12-04T10:00:00+00:00")
        t2 = fi.merge_into_tracker(t1, [(second, f2)], {"handle": "@me", "source": "api", "timezone": "UTC"})
        post = t2["posts"][0]
        self.assertEqual(len(t2["posts"]), 1)
        self.assertEqual(len(post["snapshots"]), 2)
        self.assertEqual(post["metrics"]["reach"], 99)
        self.assertEqual(post["topics"], ["mine"])
        self.assertEqual(t2["platform"], "instagram")

    def test_api_post_adopts_export_twin(self):
        exported = _igtracker.build_post(post_id="export_1", caption="標題 #tag @bob", created_at="2026-12-01T10:00:00+0000",
                                         media_type="VIDEO", media_product_type="REELS", origin="export")
        exported["source"] = {"origin": "export", "data_completeness": "captions_only", "incomplete_fields": []}
        c, _, _ = client_for([("/insights", Resp(200, insights_payload(reach=5)))])
        new, f = fi.build_ig_post(media_item("999"), TOKEN, "v25.0", c, None, False, "2026-12-02T10:00:00+00:00", {})
        t = fi.merge_into_tracker({"posts": [exported]}, [(new, f)], {})
        self.assertEqual([p["id"] for p in t["posts"]], ["999"])
        self.assertEqual(t["posts"][0]["source"]["origin"], "api")


class MainTests(unittest.TestCase):
    def _run(self, argv, routes, env=None):
        sess = RouteSession(routes)
        real = fi.GraphClient
        buf = io.StringIO()
        with mock.patch.object(fi, "GraphClient", lambda **kw: real(session=sess, sleep=lambda s: None, **kw)), \
                mock.patch.dict(os.environ, env or {}, clear=False), contextlib.redirect_stdout(buf):
            rc = fi.main(argv)
        return rc, buf.getvalue(), sess

    def test_end_to_end_exchange_save_token_and_no_token_in_output(self):
        routes = [
            ("/access_token", Resp(200, {"access_token": "LONGTOKEN_789", "expires_in": 5184000})),
            ("/me/media", Resp(200, {"data": [media_item("m1")]})),
            ("/insights", Resp(200, insights_payload(views=10, reach=8))),
            ("/comments", Resp(200, {"data": []})),
            ("/me", Resp(200, {"id": "42", "username": "creator"})),
        ]
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "ig.json"
            tokfile = Path(d) / "tok"
            rc, stdout, sess = self._run(
                ["--token", TOKEN, "--app-secret", SECRET, "--save-token", str(tokfile), "--output", str(out), "--timezone", "Asia/Taipei"], routes)
            self.assertEqual(rc, 0)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(data["account"]["handle"], "@creator")
            self.assertEqual(data["posts"][0]["posting_time_slot"], "Tue 18:00-23:59")
            self.assertEqual(data["posts"][0]["text"], "標題 #tag @bob")
            self.assertEqual(tokfile.read_text().strip(), "LONGTOKEN_789")
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(tokfile.stat().st_mode), 0o600)
            for secret in (TOKEN, SECRET, "LONGTOKEN_789"):
                self.assertNotIn(secret, stdout)
            self.assertIn("grant_type", str(sess.calls[0][1]))
            self.assertEqual(sess.calls[0][1]["grant_type"], "ig_exchange_token")
            # media calls use the long-lived token
            self.assertEqual([c for c in sess.calls if "/me/media" in c[0]][0][1]["access_token"], "LONGTOKEN_789")

    def test_refresh_token_flag(self):
        routes = [
            ("/refresh_access_token", Resp(200, {"access_token": "REFRESHED", "expires_in": 5184000})),
            ("/me/media", Resp(200, {"data": [media_item("m1")]})),
            ("/insights", Resp(200, insights_payload(reach=8))),
            ("/me", Resp(200, {"id": "42", "username": "creator"})),
        ]
        with tempfile.TemporaryDirectory() as d:
            rc, _, sess = self._run(["--token", TOKEN, "--refresh-token", "--no-comments", "--output", str(Path(d) / "o.json")], routes)
            self.assertEqual(rc, 0)
            self.assertEqual(sess.calls[0][1]["grant_type"], "ig_refresh_token")

    def test_corrupt_existing_tracker_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "o.json"
            out.write_text("{not json", encoding="utf-8")
            rc, stdout, _ = self._run(["--token", TOKEN, "--output", str(out)], [])
            self.assertEqual(rc, 1)
            self.assertEqual(out.read_text(encoding="utf-8"), "{not json")


class VoiceCompatTests(unittest.TestCase):
    def test_voice_cli_accepts_ig_tracker_and_reads_captions(self):
        caps = [
            "今天分享一個整理桌面的小技巧。先把用不到的東西收起來，再把每天會用的放在手邊。",
            "很多人問我怎麼安排一週的行程，其實我只做三件事：列清單、排優先、留空白。",
            "早起不是重點，重點是前一晚就把明天第一件事想好。這樣隔天打開眼睛就能開始。",
            "我以前也覺得記帳很麻煩。後來改成每天只記一筆最大的支出，反而撐了一整年。",
            "拍照的時候別急著按快門，先觀察光從哪裡來。光對了，手機也能拍出質感。",
            "寫文案最常犯的錯：第一句就想講完所有事。先留一個問題，讓人想看下去。",
            "週末的早午餐我固定做這一道。材料很少，十分鐘完成，洗碗也很快。",
            "新手剪片最容易忽略的是節奏。每三秒換一次畫面，觀眾就不容易滑走。",
            "整理照片的方法很簡單：每個月留十張最喜歡的，其他的就放心刪掉。",
            "問我最常用的 App 是哪個？答案是備忘錄。因為想法來的時候，它最快。",
            "旅行打包我只帶七件衣服，全部可以互相搭配。輕一點，心情也輕一點。",
            "學英文不要背單字表。把喜歡的歌詞抄下來，查每個不懂的字，一週就有感。",
        ]
        posts = [
            _igtracker.build_post(post_id=f"p{i}", caption=c, created_at=f"2026-10-{i + 1:02d}T02:00:00+0000",
                                  media_type="IMAGE", media_product_type="FEED")
            for i, c in enumerate(caps)
        ]
        with tempfile.TemporaryDirectory() as d:
            tracker = Path(d) / "ig_daily_tracker.json"
            tracker.write_text(json.dumps({"platform": "instagram", "account": {}, "posts": posts}, ensure_ascii=False), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "voice.py"), "--tracker", str(tracker), "--out-dir", str(Path(d) / "out"), "build"],
                capture_output=True, text=True, encoding="utf-8", timeout=120,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("12 usable / 12 posts", proc.stdout)


if __name__ == "__main__":
    unittest.main()
