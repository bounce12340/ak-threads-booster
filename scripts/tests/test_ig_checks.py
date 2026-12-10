import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS_DIR))

import ig_checks as ic  # noqa: E402
import ig_rules as R  # noqa: E402

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
needs_ffmpeg = unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe not installed")


def ids(checks, severity=None):
    return {c["id"] for c in checks if severity is None or c["severity"] == severity}


def png_bytes(w, h):
    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + b"\x00\x00\x00" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def jpeg_bytes(w, h, orientation=None):
    app1 = b""
    if orientation:
        tiff = b"MM\x00\x2a\x00\x00\x00\x08" + struct.pack(">H", 1) + struct.pack(">HHIHH", 0x0112, 3, 1, orientation, 0) + b"\x00\x00\x00\x00"
        payload = b"Exif\x00\x00" + tiff
        app1 = b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, h, w, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + app1 + sof + b"\xff\xd9"


def webp_vp8x(w, h):
    body = b"VP8X" + struct.pack("<I", 10) + b"\x00\x00\x00\x00" + (w - 1).to_bytes(3, "little") + (h - 1).to_bytes(3, "little")
    return b"RIFF" + struct.pack("<I", 4 + len(body)) + b"WEBP" + body


class ExtractTests(unittest.TestCase):
    def test_hashtags_cjk_fullwidth_punctuation_dedup(self):
        t = "開箱 #一人公司 ＃AI工具，#ai工具！ #a_b. 網址 http://x.com/p#frag #2026"
        self.assertEqual(R.extract_hashtags(t), ["一人公司", "AI工具", "a_b", "2026"])

    def test_hashtags_none(self):
        self.assertEqual(R.extract_hashtags("沒有標籤 # 只有井號"), [])
        self.assertEqual(R.extract_hashtags(""), [])

    def test_mentions(self):
        self.assertEqual(R.extract_mentions("cc @foo.bar, @Foo.Bar @baz. mail a@b.com ＠full_w"), ["foo.bar", "baz", "full_w"])


class CaptionTests(unittest.TestCase):
    def test_over_length_is_red(self):
        c = ic.check_caption("字" * 2201)
        self.assertIn("caption.length", ids(c, "red"))

    def test_length_ok_is_info(self):
        c = ic.check_caption("今天分享三個一人公司的工具。")
        self.assertIn("caption.length", ids(c, "info"))
        self.assertNotIn("caption.length", ids(c, "red"))

    def test_preview_reports_exact_truncation(self):
        text = "甲" * 130
        prev = next(x for x in ic.check_caption(text) if x["id"] == "caption.preview")
        self.assertTrue(prev["evidence"]["preview"].startswith("甲" * 125))
        self.assertTrue(prev["evidence"]["preview"].endswith("…更多"))
        self.assertEqual(prev["evidence"]["hidden_chars"], 5)

    def test_hook_problems(self):
        for first in ("#一人公司 今天來聊", "@someone 看這個", "https://example.com 看", "🔥🔥🔥"):
            c = ic.check_caption(first + "\n正文")
            self.assertIn("caption.hook", ids(c, "yellow"), first)
        self.assertIn("caption.hook", ids(ic.check_caption("你的 Reels 為什麼沒人看？\n正文"), "info"))

    def test_empty_caption(self):
        self.assertIn("caption.empty", ids(ic.check_caption("  \n"), "yellow"))

    def test_hashtag_limits(self):
        six = " ".join("#t%d" % i for i in range(6))
        self.assertIn("caption.hashtags", ids(ic.check_caption("開頭\n" + six), "yellow"))
        five = " ".join("#t%d" % i for i in range(5))
        self.assertIn("caption.hashtags", ids(ic.check_caption("開頭\n" + five), "info"))
        thirty_one = " ".join("#t%d" % i for i in range(31))
        self.assertIn("caption.hashtags", ids(ic.check_caption("開頭\n" + thirty_one), "red"))

    def test_mentions_limit(self):
        many = " ".join("@user%d" % i for i in range(21))
        self.assertIn("caption.mentions", ids(ic.check_caption("開頭\n" + many), "red"))

    def test_links_flagged(self):
        c = ic.check_caption("看這裡\nhttps://example.com/a")
        self.assertIn("caption.links", ids(c, "yellow"))

    def test_engagement_bait(self):
        for bait in ("留言+1 我就寄給你", "按讚分享抽 3 位送好禮", "tag 三位朋友一起來", "留言「教學」我就私訊你連結",
                     "Comment \"GUIDE\" and I'll send it", "Tag 3 friends who need this"):
            self.assertIn("caption.engagement_bait", ids(ic.check_caption("標題\n" + bait), "yellow"), bait)
        self.assertNotIn("caption.engagement_bait", ids(ic.check_caption("標題\n你最常卡在哪一步？")))

    def test_caps_and_emoji_spam(self):
        self.assertIn("caption.all_caps", ids(ic.check_caption("THIS IS THE BEST TOOL EVER MADE FOR YOU"), "yellow"))
        self.assertIn("caption.emoji_spam", ids(ic.check_caption("太棒了" + "🔥" * 15), "yellow"))

    def test_cjk_units_in_evidence(self):
        c = next(x for x in ic.check_caption("你好世界 hello") if x["id"] == "caption.length")
        self.assertEqual(c["evidence"]["cjk_aware_units"], 5)

    def test_check_shape(self):
        for c in ic.check_caption("#x\n" + "留言+1 " * 3):
            self.assertEqual(set(c), {"id", "severity", "message", "evidence", "source_confidence"})
            self.assertIn(c["severity"], ("red", "yellow", "info"))
            self.assertIn(c["source_confidence"], ("H", "M", "L"))


class TranscriptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write(self, name, text):
        p = os.path.join(self.tmp.name, name)
        Path(p).write_text(text, encoding="utf-8")
        return p

    SRT = "1\n00:00:00,400 --> 00:00:02,000\n大家好，我是 Josh\n\n2\n00:00:02,500 --> 00:00:04,000\n今天講三個工具\n\n3\n00:00:05,000 --> 00:00:06,000\n第三句\n"

    def test_srt_parse_and_first_3s(self):
        t = ic.parse_transcript(self.write("a.srt", self.SRT))
        self.assertEqual(len(t["cues"]), 3)
        c = ic.check_transcript(self.write("a.srt", self.SRT))
        op = next(x for x in c if x["id"] == "transcript.opening")
        self.assertEqual(op["evidence"]["text"], "大家好，我是 Josh 今天講三個工具")
        self.assertIn("transcript.hook", ids(c, "yellow"))  # greeting opening

    def test_vtt_with_tags_and_hours(self):
        vtt = "WEBVTT\n\n00:00:00.000 --> 00:00:01.500\n<c>你的影片</c>為什麼沒人看？\n\n01:00:00.000 --> 01:00:02.000\n晚很多\n"
        t = ic.parse_transcript(self.write("a.vtt", vtt))
        self.assertEqual(t["cues"][0][2], "你的影片為什麼沒人看？")
        self.assertEqual(t["cues"][1][0], 3600.0)
        c = ic.check_transcript(self.write("a.vtt", vtt))
        self.assertNotIn("transcript.hook", ids(c))

    def test_late_first_cue_is_weak(self):
        srt = "1\n00:00:04,000 --> 00:00:05,000\n終於開口\n"
        c = ic.check_transcript(self.write("late.srt", srt))
        self.assertIn("transcript.hook", ids(c, "yellow"))

    def test_txt_has_no_timing(self):
        c = ic.check_transcript(self.write("a.txt", "哈囉我是小明。今天講工具。"))
        op = next(x for x in c if x["id"] == "transcript.opening")
        self.assertEqual(op["evidence"]["timing"], "unknown")
        self.assertEqual(op["evidence"]["first_sentence"], "哈囉我是小明。")
        self.assertIn("transcript.hook", ids(c, "yellow"))

    def test_empty_and_missing(self):
        self.assertIn("transcript.empty", ids(ic.check_transcript(self.write("e.txt", "  ")), "yellow"))
        self.assertIn("transcript.unreadable", ids(ic.check_transcript(os.path.join(self.tmp.name, "nope.srt")), "yellow"))


class ImageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def save(self, name, data):
        p = os.path.join(self.tmp.name, name)
        Path(p).write_bytes(data)
        return p

    def test_header_parsing(self):
        self.assertEqual(ic.image_info(self.save("a.png", png_bytes(40, 30)))["width"], 40)
        j = ic.image_info(self.save("a.jpg", jpeg_bytes(1080, 1350)))
        self.assertEqual((j["format"], j["width"], j["height"]), ("jpeg", 1080, 1350))
        w = ic.image_info(self.save("a.webp", webp_vp8x(800, 600)))
        self.assertEqual((w["format"], w["width"], w["height"]), ("webp", 800, 600))
        self.assertIsNone(ic.image_info(self.save("junk.bin", b"not an image")))

    def test_exif_orientation_swaps(self):
        j = ic.image_info(self.save("r.jpg", jpeg_bytes(1350, 1080, orientation=6)))
        self.assertEqual((j["width"], j["height"]), (1080, 1350))

    def test_image_ok(self):
        p = self.save("ok.jpg", jpeg_bytes(1080, 1350))
        c, frames = ic.check_images([p], "image")
        self.assertEqual(ids(c, "red"), set())
        self.assertEqual(len(frames), 1)

    def test_image_bad_aspect_width(self):
        wide = self.save("wide.jpg", jpeg_bytes(1440, 600))   # 2.4:1
        tall = self.save("tall.jpg", jpeg_bytes(1080, 1920))  # 9:16 is outside 4:5
        small = self.save("small.jpg", jpeg_bytes(300, 300))
        c, _ = ic.check_images([wide, tall, small], "carousel")
        self.assertIn("image.aspect", ids(c, "red"))
        self.assertIn("image.width_small", ids(c, "red"))
        aspect = next(x for x in c if x["id"] == "image.aspect")
        self.assertEqual({f["file"] for f in aspect["evidence"]["files"]}, {"wide.jpg", "tall.jpg"})

    def test_image_big_width_is_yellow(self):
        c, _ = ic.check_images([self.save("big.jpg", jpeg_bytes(2000, 2000))], "image")
        self.assertIn("image.width_large", ids(c, "yellow"))

    def test_carousel_counts(self):
        one = self.save("1.jpg", jpeg_bytes(1080, 1350))
        c, _ = ic.check_images([one], "carousel")
        self.assertIn("carousel.count", ids(c, "red"))
        c, _ = ic.check_images([one] * 21, "carousel")
        self.assertIn("carousel.count", ids(c, "red"))
        c, _ = ic.check_images([one] * 20, "carousel")
        self.assertIn("carousel.count", ids(c, "info"))

    def test_mixed_aspect_and_cover(self):
        a = self.save("a.jpg", jpeg_bytes(1080, 1350))
        b = self.save("b.jpg", jpeg_bytes(1080, 1080))
        c, frames = ic.check_images([a, b], "carousel")
        self.assertIn("carousel.mixed_aspect", ids(c, "yellow"))
        self.assertEqual(frames[0]["path"], a)
        self.assertIn("cover", frames[0]["at"])
        self.assertEqual(len(frames), 2)

    def test_image_format_multi(self):
        a = self.save("a.jpg", jpeg_bytes(1080, 1350))
        c, _ = ic.check_images([a, a], "image")
        self.assertIn("image.count", ids(c, "yellow"))

    def test_png_notes_api_jpeg_only(self):
        c, _ = ic.check_images([self.save("a.png", png_bytes(400, 500))], "image")
        self.assertIn("image.format", ids(c, "info"))

    def test_missing_file(self):
        c, _ = ic.check_images([os.path.join(self.tmp.name, "nope.jpg")], "image")
        self.assertIn("image.missing", ids(c, "red"))


class MissingToolsTests(unittest.TestCase):
    def test_no_ffmpeg_does_not_crash(self):
        with tempfile.TemporaryDirectory() as d:
            v = os.path.join(d, "v.mp4")
            Path(v).write_bytes(b"\x00" * 64)
            with mock.patch.object(shutil, "which", return_value=None):
                res = ic.run_checks("reel", caption="標題\n正文", video=v)
        self.assertIn("video.tools_missing", ids(res["checks"], "info"))
        self.assertTrue(any(s["check"] == "video.*" and "ffmpeg" in s["reason"] for s in res["skipped"]))
        self.assertIn("caption.length", ids(res["checks"]))  # caption checks still ran
        msg = next(c for c in res["checks"] if c["id"] == "video.tools_missing")["message"]
        self.assertIn("brew install ffmpeg", msg)

    @needs_ffmpeg
    def test_ffmpeg_missing_ffprobe_present(self):
        real = shutil.which

        def fake(name, *a, **k):
            return None if name == "ffmpeg" else real(name, *a, **k)
        with tempfile.TemporaryDirectory() as d:
            v = os.path.join(d, "v.mp4")
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=540x960:r=30:d=4", "-f", "lavfi", "-i", "sine=d=4",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", v], check=True)
            with mock.patch.object(shutil, "which", side_effect=fake):
                res = ic.run_checks("reel", video=v, frames_out=os.path.join(d, "f"))
        self.assertIn("video.duration", ids(res["checks"]))
        self.assertIn("video.tools_missing", ids(res["checks"], "info"))
        self.assertEqual(res["frames_for_visual_review"], [])


@needs_ffmpeg
class VideoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.tmp.name
        cls.good = os.path.join(d, "good.mp4")      # 9:16 with audio
        cls.wide = os.path.join(d, "wide.mp4")      # 16:9, no audio
        cls.boxed = os.path.join(d, "boxed.mp4")    # 9:16 with black bars top/bottom, silent audio
        cls.black = os.path.join(d, "black.mp4")    # black for 2s then testsrc
        cls.short = os.path.join(d, "short.mp4")    # 1.5 s
        enc = ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
        def ff(*args):
            subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)
        ff("-f", "lavfi", "-i", "testsrc=s=540x960:r=30:d=5", "-f", "lavfi", "-i", "sine=f=440:d=5", *enc, "-c:a", "aac", "-shortest", cls.good)
        ff("-f", "lavfi", "-i", "testsrc=s=640x360:r=30:d=5", *enc, cls.wide)
        ff("-f", "lavfi", "-i", "testsrc=s=540x540:r=30:d=4", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
           "-vf", "pad=540:960:0:210:black", *enc, "-c:a", "aac", "-shortest", cls.boxed)
        ff("-f", "lavfi", "-i", "color=c=black:s=540x960:r=30:d=2", "-f", "lavfi", "-i", "testsrc=s=540x960:r=30:d=3",
           "-filter_complex", "[0][1]concat=n=2:v=1:a=0", *enc, cls.black)
        ff("-f", "lavfi", "-i", "testsrc=s=540x960:r=30:d=1.5", *enc, cls.short)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_reel(self, path, **kw):
        return ic.run_checks("reel", video=path, **kw)

    def test_probe(self):
        info = ic.probe_video(self.good, shutil.which("ffprobe"))
        self.assertEqual((info["width"], info["height"]), (540, 960))
        self.assertTrue(info["has_audio"])
        self.assertAlmostEqual(info["duration"], 5.0, delta=0.3)
        self.assertAlmostEqual(info["fps"], 30, delta=0.5)

    def test_good_reel_has_no_warnings(self):
        res = self.run_reel(self.good)
        self.assertEqual(ids(res["checks"], "red"), set())
        bad = ids(res["checks"], "yellow") - {"video.resolution"}  # 540 px wide test file is under the 720 px hint
        self.assertEqual(bad, set())
        self.assertIn("transcript.not_provided", ids(res["checks"], "info"))
        self.assertEqual(res["verdict"]["level"], "yellow")

    def test_wide_no_audio(self):
        res = self.run_reel(self.wide)
        y = ids(res["checks"], "yellow")
        self.assertIn("video.aspect", y)
        self.assertIn("video.no_audio", y)
        self.assertIn("video.resolution", y)

    def test_wide_video_format_is_lenient_on_aspect(self):
        res = ic.run_checks("video", video=self.wide)
        self.assertNotIn("video.aspect", ids(res["checks"], "yellow"))

    def test_letterbox_and_silent_start(self):
        res = self.run_reel(self.boxed)
        y = ids(res["checks"], "yellow")
        self.assertIn("video.borders", y)
        self.assertIn("video.silent_start", y)
        self.assertNotIn("video.aspect", y)  # the file itself is 9:16; borders are inside

    def test_black_start(self):
        res = self.run_reel(self.black)
        self.assertIn("video.black_start", ids(res["checks"], "yellow"))
        self.assertNotIn("video.black_start", ids(self.run_reel(self.good)["checks"]))

    def test_too_short_is_red(self):
        res = self.run_reel(self.short)
        self.assertIn("video.duration", ids(res["checks"], "red"))

    def test_fps_flag(self):
        slow = os.path.join(self.tmp.name, "slow.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=540x960:r=12:d=4", "-c:v", "libx264", "-pix_fmt", "yuv420p", slow], check=True)
        self.assertIn("video.fps", ids(self.run_reel(slow)["checks"], "yellow"))

    def test_missing_video_file(self):
        res = self.run_reel(os.path.join(self.tmp.name, "nope.mp4"))
        self.assertIn("video.missing", ids(res["checks"], "red"))

    def test_garbage_video_file(self):
        junk = os.path.join(self.tmp.name, "junk.mp4")
        Path(junk).write_bytes(b"this is not a video")
        self.assertIn("video.unreadable", ids(self.run_reel(junk)["checks"], "red"))

    def test_frames_and_contact_sheet(self):
        out = os.path.join(self.tmp.name, "frames")
        res = self.run_reel(self.good, frames_out=out)
        frames = res["frames_for_visual_review"]
        self.assertGreaterEqual(len(frames), 5)  # contact sheet + 0s,1s,3s,50%,last
        for f in frames:
            self.assertTrue(os.path.isfile(f["path"]) and os.path.getsize(f["path"]) > 0)
            self.assertTrue(f["judge"])
        self.assertTrue(frames[0]["path"].endswith("contact_sheet_opening.jpg"))
        self.assertTrue(any("浮水印" in j for j in frames[0]["judge"]))
        sizes = [ic.image_info(f["path"]) for f in frames[1:]]
        self.assertTrue(all(s and s["format"] == "jpeg" and s["height"] <= 720 for s in sizes))
        self.assertFalse(any(s["check"] == "frames" for s in res["skipped"]))

    def test_frames_dedupe_on_short_video(self):
        out = os.path.join(self.tmp.name, "frames_short")
        res = self.run_reel(self.short, frames_out=out)
        paths = [f["path"] for f in res["frames_for_visual_review"]]
        self.assertEqual(len(paths), len(set(paths)))
        self.assertLess(len(paths), 6)

    def test_no_frames_out_is_listed_as_skipped(self):
        res = self.run_reel(self.good)
        self.assertEqual(res["frames_for_visual_review"], [])
        self.assertTrue(any(s["check"] == "frames" for s in res["skipped"]))


class CliTests(unittest.TestCase):
    def cli(self, *args, stdin=None):
        return subprocess.run([sys.executable, str(SCRIPTS_DIR / "ig_checks.py"), *args], input=stdin,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, encoding="utf-8")

    def test_json_output_shape_and_exit_zero_with_red(self):
        p = self.cli("--format", "reel", "--caption", "字" * 2300, "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        d = json.loads(p.stdout)
        self.assertEqual(set(d) >= {"verdict", "checks", "frames_for_visual_review", "skipped"}, True)
        self.assertEqual(d["verdict"]["level"], "red")
        self.assertTrue(any(s["check"] == "video.*" for s in d["skipped"]))

    def test_human_output_groups(self):
        p = self.cli("--format", "reel", "--caption", "字" * 2300)
        self.assertEqual(p.returncode, 0)
        self.assertTrue(p.stdout.startswith("結論："))
        self.assertIn("【紅線】", p.stdout)
        self.assertIn("【資訊】", p.stdout)

    def test_caption_file_and_stdin(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "c.txt")
            Path(f).write_text("標題\n#一人公司", encoding="utf-8")
            a = json.loads(self.cli("--format", "image", "--caption-file", f, "--json").stdout)
        b = json.loads(self.cli("--format", "image", "--caption-file", "-", "--json", stdin="標題\n#一人公司").stdout)
        self.assertEqual([c["id"] for c in a["checks"]], [c["id"] for c in b["checks"]])
        self.assertIn("caption.hashtags", ids(a["checks"]))

    def test_misuse_exits_2(self):
        self.assertEqual(self.cli("--format", "story").returncode, 2)
        self.assertEqual(self.cli().returncode, 2)
        self.assertEqual(self.cli("--format", "reel", "--caption-file", "/nonexistent/x.txt").returncode, 2)

    def test_images_cli(self):
        with tempfile.TemporaryDirectory() as d:
            a = os.path.join(d, "a.jpg")
            Path(a).write_bytes(jpeg_bytes(1080, 1350))
            p = self.cli("--format", "carousel", "--images", a, a, a, "--json")
        d = json.loads(p.stdout)
        self.assertEqual(len(d["frames_for_visual_review"]), 3)
        self.assertEqual(d["verdict"]["red"], 0)


if __name__ == "__main__":
    unittest.main()
