"""Tests for timestamp/timezone/word-count helpers and the Threads API client.

No network: ``requests.Session`` is replaced with a fake.
"""

from __future__ import annotations

import contextlib
import io
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS_DIR))

import build_compiled_memory  # noqa: E402
import fetch_threads  # noqa: E402
import parse_export  # noqa: E402
from _atomic import parse_iso_or_min  # noqa: E402
from _textutil import count_words  # noqa: E402
from _timeutil import parse_timestamp, resolve_timezone  # noqa: E402

TOKEN = "SECRET_TOKEN_123"


class FakeResponse:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code = status
        self._payload = payload if payload is not None else {}
        self.headers = headers or {}

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": params, "timeout": timeout})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def make_client(responses, **kwargs):
    sleeps = []
    session = FakeSession(responses)
    client = fetch_threads.ThreadsClient(session=session, sleep=sleeps.append, **kwargs)
    return client, session, sleeps


class TimestampParsingTest(unittest.TestCase):
    def test_api_offset_without_colon(self):
        dt = parse_timestamp("2023-07-07T19:34:06+0000")
        self.assertIsNotNone(dt)
        self.assertEqual((dt.hour, dt.utcoffset().total_seconds()), (19, 0))

    def test_other_forms(self):
        for value in ("2023-07-07T19:34:06Z", "2023-07-07T19:34:06+00:00",
                      "2023-07-07T19:34:06.123Z", "2023-07-07T19:34:06+00"):
            self.assertEqual(parse_timestamp(value).hour, 19, value)
        self.assertIsNone(parse_timestamp("not a date"))
        self.assertIsNone(parse_timestamp(""))
        self.assertIsNone(parse_timestamp("2023-13-45T00:00:00Z"))

    def test_naive_and_negative_offset(self):
        self.assertIsNone(parse_timestamp("2023-07-07T19:34:06").tzinfo)
        self.assertIsNotNone(parse_timestamp("2023-07-07T19:34:06", assume_utc=True).tzinfo)
        dt = parse_timestamp("2023-07-07T19:34:06-0530")
        self.assertEqual(dt.utcoffset().total_seconds(), -5.5 * 3600)

    def test_shared_callers_accept_api_format(self):
        ts = "2023-07-07T19:34:06+0000"
        self.assertEqual(parse_iso_or_min(ts).hour, 19)
        self.assertEqual(build_compiled_memory.parse_iso(ts).hour, 19)
        self.assertIsNotNone(fetch_threads.parse_iso_datetime(ts))
        self.assertEqual(fetch_threads.build_posting_time_slot(ts), "Fri 18:00-23:59")

    def test_snapshot_hours_since_publish(self):
        snap = fetch_threads.build_metric_snapshot(
            {}, "2023-07-07T00:00:00+0000", captured_at="2023-07-08T00:00:00+00:00"
        )
        self.assertEqual(snap["hours_since_publish"], 24.0)


class TimezoneSlotTest(unittest.TestCase):
    def test_taipei_conversion(self):
        _, tz, _ = resolve_timezone("Asia/Taipei")
        # 14:30 UTC is 22:30 in Taipei -> evening bucket, same weekday.
        self.assertEqual(
            fetch_threads.build_posting_time_slot("2026-12-10T14:30:00+0000", tz),
            "Thu 18:00-23:59",
        )
        self.assertEqual(
            parse_export.build_posting_time_slot("2026-12-10T14:30:00+0000", tz),
            "Thu 18:00-23:59",
        )
        # Default (UTC) keeps the old behavior.
        self.assertEqual(
            fetch_threads.build_posting_time_slot("2026-12-10T14:30:00+0000"),
            "Thu 12:00-17:59",
        )

    def test_weekday_rolls_over(self):
        _, tz, _ = resolve_timezone("Asia/Taipei")
        # Thu 20:00 UTC is Fri 04:00 in Taipei.
        self.assertEqual(
            fetch_threads.build_posting_time_slot("2026-12-10T20:00:00Z", tz),
            "Fri 00:00-05:59",
        )

    def test_resolution_order(self):
        with mock.patch.dict(os.environ, {"THREADS_TIMEZONE": "Asia/Tokyo"}):
            self.assertEqual(resolve_timezone(None)[::2], ("Asia/Tokyo", "env"))
            self.assertEqual(resolve_timezone("Asia/Taipei")[::2], ("Asia/Taipei", "argument"))
        with self.assertRaises(ValueError):
            resolve_timezone("Not/AZone")

    def test_fallback_to_utc(self):
        with mock.patch.dict(os.environ, {"THREADS_TIMEZONE": ""}), \
                mock.patch("_timeutil._detect_system_timezone", return_value=None):
            self.assertEqual(resolve_timezone(None)[::2], ("UTC", "fallback"))

    def test_tracker_records_timezone(self):
        tracker = parse_export.build_tracker([], "Asia/Taipei")
        self.assertEqual(tracker["account"]["timezone"], "Asia/Taipei")


class WordCountTest(unittest.TestCase):
    def test_cjk_counts_characters(self):
        self.assertEqual(count_words("今天天氣很好"), 6)
        self.assertEqual(count_words("こんにちは"), 5)
        self.assertEqual(count_words("안녕하세요"), 5)

    def test_latin_and_mixed(self):
        self.assertEqual(count_words("Hello world 123"), 3)
        self.assertEqual(count_words("AI 工具 2026"), 4)
        self.assertEqual(count_words(""), 0)
        self.assertEqual(count_words("，。！ ..."), 0)

    def test_single_implementation(self):
        self.assertIs(fetch_threads.count_words, count_words)
        self.assertIs(parse_export.count_words, count_words)
        self.assertEqual(build_compiled_memory.word_count("今天天氣很好"), 6)

    def test_compiled_memory_recomputes_from_text(self):
        post = {"id": "1", "text": "今天天氣很好", "word_count": 1, "created_at": "2026-01-01T00:00:00Z"}
        self.assertEqual(build_compiled_memory.post_feature_row(post)["word_count"], 6)


class ClientRetryTest(unittest.TestCase):
    def test_timeout_is_passed(self):
        client, session, _ = make_client([FakeResponse(200, {"ok": 1})])
        client.get("https://graph.threads.net/v1.0/me", params={"access_token": TOKEN})
        self.assertEqual(session.calls[0]["timeout"], fetch_threads.REQUEST_TIMEOUT)
        self.assertTrue(all(isinstance(t, (int, float)) for t in session.calls[0]["timeout"]))

    def test_retry_on_429_honors_retry_after(self):
        client, session, sleeps = make_client([
            FakeResponse(429, headers={"Retry-After": "7"}),
            FakeResponse(200, {"data": []}),
        ])
        with contextlib.redirect_stdout(io.StringIO()):
            result = client.get("https://graph.threads.net/v1.0/x")
        self.assertEqual(result, {"data": []})
        self.assertEqual(len(session.calls), 2)
        self.assertEqual(sleeps, [7.0])

    def test_exponential_backoff_on_5xx_then_give_up(self):
        client, session, sleeps = make_client([FakeResponse(503)] * 3, max_attempts=3)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(fetch_threads.ThreadsAPIError) as ctx:
            client.get("https://graph.threads.net/v1.0/x", params={"access_token": TOKEN})
        self.assertEqual(sleeps, [2.0, 4.0])
        self.assertEqual(ctx.exception.status_code, 503)
        self.assertEqual(len(session.calls), 3)

    def test_no_retry_on_4xx(self):
        client, session, sleeps = make_client([FakeResponse(400)])
        with self.assertRaises(fetch_threads.ThreadsAPIError):
            client.get("https://graph.threads.net/v1.0/x")
        self.assertEqual((len(session.calls), sleeps), (1, []))

    def test_hourly_budget_pauses(self):
        now = [0.0]
        sleeps = []

        def fake_sleep(seconds):
            sleeps.append(seconds)
            now[0] += seconds

        session = FakeSession([FakeResponse(200, {})] * 3)
        client = fetch_threads.ThreadsClient(
            session=session, budget=2, sleep=fake_sleep, clock=lambda: now[0]
        )
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            for _ in range(3):
                client.get("https://graph.threads.net/v1.0/x")
        self.assertEqual(len(sleeps), 1)
        self.assertGreaterEqual(sleeps[0], 3600)
        self.assertIn("Rate-limit budget reached", out.getvalue())


class TokenSecrecyTest(unittest.TestCase):
    def test_token_not_in_errors_or_output(self):
        import requests

        next_url = f"https://graph.threads.net/v1.0/1/threads?access_token={TOKEN}&after=abc"
        boom = requests.ConnectionError(f"Max retries exceeded with url: /x?access_token={TOKEN}")
        client, _, _ = make_client([boom, FakeResponse(500), FakeResponse(404)], max_attempts=3)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(fetch_threads.ThreadsAPIError) as ctx:
            client.get(next_url)
        text = out.getvalue() + str(ctx.exception) + repr(ctx.exception)
        self.assertNotIn(TOKEN, text)
        self.assertIsNone(ctx.exception.__cause__)
        self.assertTrue(ctx.exception.__suppress_context__ or ctx.exception.__context__ is None)

    def test_replies_failure_logged_without_token(self):
        client, _, _ = make_client([
            FakeResponse(200, {
                "data": [{"username": "a", "text": "hi", "timestamp": "t"}],
                "paging": {"next": f"https://graph.threads.net/v1.0/9/replies?access_token={TOKEN}"},
            }),
            FakeResponse(403),
        ])
        issues = []
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            replies = fetch_threads.fetch_thread_replies("9", TOKEN, client=client, issues=issues)
            fetch_threads.print_incomplete_summary(issues)
        self.assertEqual(len(replies), 1)
        self.assertEqual([i["kind"] for i in issues], ["replies"])
        self.assertIn("incomplete", out.getvalue())
        self.assertNotIn(TOKEN, out.getvalue() + str(issues))

    def test_insights_failure_recorded(self):
        client, _, _ = make_client([FakeResponse(400)])
        issues = []
        with contextlib.redirect_stdout(io.StringIO()):
            metrics = fetch_threads.fetch_thread_insights("5", TOKEN, client=client, issues=issues)
        self.assertEqual(metrics["views"], 0)
        self.assertEqual(issues[0]["post_id"], "5")

    def test_exchange_and_save_token(self):
        client, _, _ = make_client([FakeResponse(200, {"access_token": "LONG_TOKEN", "expires_in": 5184000})])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            token, expires_at = fetch_threads.exchange_long_lived_token_info("short", "secret", client=client)
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "token.txt"
                fetch_threads.save_token(str(path), token, expires_at)
                self.assertEqual(path.read_text(encoding="utf-8").strip(), "LONG_TOKEN")
                if os.name != "nt":
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(token, "LONG_TOKEN")
        self.assertIsNotNone(expires_at)
        printed = out.getvalue()
        self.assertNotIn("LONG_TOKEN", printed)
        self.assertNotIn("secret", printed)
        self.assertIn("Expires", printed)


if __name__ == "__main__":
    unittest.main()
