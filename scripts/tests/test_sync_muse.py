"""sync_muse.py: the repo's muse/knowledge copy is in sync, and the rewrite rules work."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import sync_muse  # noqa: E402


class RepoInSyncTest(unittest.TestCase):
    def test_check_passes_on_repo(self):
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "sync_muse.py"), "--check"],
                              text=True, capture_output=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_every_muse_file_is_managed_or_listed(self):
        managed = set(sync_muse.SOURCE_MAP)
        for name in managed:
            self.assertTrue((ROOT / sync_muse.SOURCE_MAP[name]).exists(), name)
        self.assertEqual(sorted(p.name for p in (ROOT / "muse" / "knowledge").glob("*.md") if p.name not in managed), [])


class RewriteRulesTest(unittest.TestCase):
    def test_flattens_shared_paths(self):
        self.assertEqual(sync_muse.transform("見 `_shared/operator-observations.md`"), "見 `operator-observations.md`")
        self.assertEqual(sync_muse.transform("Glob **/knowledge/_shared/red-lines.md"),
                         "Glob **/knowledge/red-lines.md")
        self.assertEqual(sync_muse.transform("`knowledge/_shared/x.md`"), "`knowledge/x.md`")

    def test_drops_post_checks_reference(self):
        self.assertEqual(sync_muse.transform("提示（`post_checks.py` 的 `external_link`）；目的"), "提示；目的")

    def test_voice_script_references(self):
        zh = "來源以 `python scripts/voice.py profile` 與 `voice.py check` 的結果為準。"
        en = "Source: `python scripts/voice.py profile` (habit phrases, registers) and `voice.py check`."
        self.assertEqual(sync_muse.transform(zh), "來源以聲音卡為準。")
        self.assertEqual(sync_muse.transform(en), "Source: the voice card.")

    def test_untouched_text_is_identical(self):
        text = "plain\r\ntext with `knowledge/algorithm.md`\n"
        self.assertEqual(sync_muse.transform(text), text)


class FixtureSyncTest(unittest.TestCase):
    def make_root(self, tmp: Path):
        (tmp / "knowledge" / "_shared").mkdir(parents=True)
        (tmp / "knowledge" / "cards").mkdir()
        (tmp / "muse" / "knowledge").mkdir(parents=True)
        for rel in sync_muse.SOURCE_MAP.values():
            (tmp / rel).write_text("plain\n", encoding="utf-8")
        (tmp / "knowledge" / "_shared" / "red-lines.md").write_text(
            "Glob **/knowledge/_shared/red-lines.md\n", encoding="utf-8")
        (tmp / "muse" / "knowledge" / "extra-note.md").write_text("muse only\n", encoding="utf-8")

    def test_write_then_check_and_unmanaged_untouched(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            self.make_root(tmp)
            self.assertEqual(sync_muse.main(["--root", str(tmp), "--check"]), 1)
            self.assertEqual(sync_muse.main(["--root", str(tmp)]), 0)
            self.assertEqual((tmp / "muse" / "knowledge" / "red-lines.md").read_text(encoding="utf-8"),
                             "Glob **/knowledge/red-lines.md\n")
            self.assertEqual(sync_muse.main(["--root", str(tmp), "--check"]), 0)
            self.assertEqual((tmp / "muse" / "knowledge" / "extra-note.md").read_text(encoding="utf-8"),
                             "muse only\n")

    def test_hand_edit_is_detected_and_reverted(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            self.make_root(tmp)
            sync_muse.main(["--root", str(tmp)])
            target = tmp / "muse" / "knowledge" / "algorithm.md"
            target.write_text("drifted\n", encoding="utf-8")
            self.assertEqual(sync_muse.main(["--root", str(tmp), "--check"]), 1)
            sync_muse.main(["--root", str(tmp)])
            self.assertEqual(target.read_text(encoding="utf-8"), "plain\n")


if __name__ == "__main__":
    unittest.main()
