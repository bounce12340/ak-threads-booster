"""check_skill_update.py: release-tag default, --branch-head opt-in, worktree validation.

Uses a temporary local git repo as the "remote"; no network.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "check_skill_update.py"

GIT_ENV = dict(
    os.environ,
    GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
    GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com",
    GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
)

PASSING_TEST = (
    "import unittest\n"
    "class T(unittest.TestCase):\n"
    "    def test_ok(self):\n"
    "        self.assertTrue(True)\n"
)
FAILING_TEST = PASSING_TEST.replace("assertTrue(True)", "assertTrue(False)")


def git(cwd, *args):
    proc = subprocess.run(["git", *args], cwd=str(cwd), text=True, capture_output=True, env=GIT_ENV)
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {proc.stderr}")
    return proc.stdout.strip()


def commit(repo, name, content, test=PASSING_TEST, message="c"):
    (repo / name).write_text(content, encoding="utf-8")
    tests = repo / "scripts" / "tests"
    tests.mkdir(parents=True, exist_ok=True)
    (tests / "__init__.py").write_text("", encoding="utf-8")
    (tests / "test_smoke.py").write_text(test, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


class UpdateTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.remote = base / "remote"
        self.local = base / "local"
        self.remote.mkdir()
        git(self.remote, "init", "-q", "-b", "main")
        self.first = commit(self.remote, "a.txt", "1")
        git(self.remote, "tag", "v1.0.0")
        git(base, "clone", "-q", str(self.remote), str(self.local))

    def tearDown(self):
        self._tmp.cleanup()

    def run_update(self, *extra):
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.local), *extra],
            text=True, capture_output=True, env=GIT_ENV, encoding="utf-8",
        )
        return proc.returncode, json.loads(proc.stdout)

    def local_head(self):
        return git(self.local, "rev-parse", "HEAD")


class ReleaseTagDefaultTest(UpdateTestBase):
    def test_up_to_date_at_newest_tag(self):
        code, out = self.run_update()
        self.assertEqual((code, out["status"], out["mode"]), (0, "up_to_date", "release"))

    def test_unreleased_branch_commits_are_ignored_by_default(self):
        commit(self.remote, "a.txt", "2", message="unreleased")
        code, out = self.run_update("--apply")
        self.assertEqual((code, out["status"]), (0, "up_to_date"))
        self.assertEqual(self.local_head(), self.first)

    def test_applies_newest_semver_tag_not_branch_head(self):
        second = commit(self.remote, "a.txt", "2")
        git(self.remote, "tag", "v1.2.0")
        git(self.remote, "tag", "v1.10.0-rc1")  # prerelease: ignored
        git(self.remote, "tag", "latest")        # non-semver: ignored
        commit(self.remote, "a.txt", "3", message="unreleased after tag")
        code, out = self.run_update()
        self.assertEqual((code, out["status"], out["release_tag"]), (0, "update_available", "v1.2.0"))
        self.assertEqual(self.local_head(), self.first)
        code, out = self.run_update("--apply")
        self.assertEqual((code, out["status"], out["applied"]), (0, "updated", True))
        self.assertEqual(self.local_head(), second)

    def test_semver_ordering_is_numeric(self):
        commit(self.remote, "a.txt", "2")
        git(self.remote, "tag", "v1.9.0")
        tenth = commit(self.remote, "a.txt", "3")
        git(self.remote, "tag", "v1.10.0")
        _code, out = self.run_update("--apply")
        self.assertEqual(out["release_tag"], "v1.10.0")
        self.assertEqual(self.local_head(), tenth)

    def test_annotated_tag_is_peeled(self):
        second = commit(self.remote, "a.txt", "2")
        git(self.remote, "tag", "-a", "v1.1.0", "-m", "release")
        _code, out = self.run_update("--apply")
        self.assertEqual(out["status"], "updated")
        self.assertEqual(self.local_head(), second)

    def test_no_release_tags_does_nothing(self):
        git(self.remote, "tag", "-d", "v1.0.0")
        commit(self.remote, "a.txt", "2")
        code, out = self.run_update("--apply")
        self.assertEqual((code, out["status"]), (0, "no_release_tags"))
        self.assertFalse(out["applied"])
        self.assertIn("--branch-head", out["blockers"][0])
        self.assertEqual(self.local_head(), self.first)


class BranchHeadTest(UpdateTestBase):
    def test_branch_head_requires_flag_and_fast_forwards(self):
        head = commit(self.remote, "a.txt", "2")
        code, out = self.run_update("--branch-head", "--branch", "main")
        self.assertEqual((code, out["status"], out["mode"]), (0, "update_available", "branch_head"))
        code, out = self.run_update("--branch-head", "--apply")
        self.assertEqual((code, out["status"]), (0, "updated"))
        self.assertEqual(self.local_head(), head)

    def test_branch_head_works_without_tags(self):
        git(self.remote, "tag", "-d", "v1.0.0")
        head = commit(self.remote, "a.txt", "2")
        _code, out = self.run_update("--branch-head", "--apply")
        self.assertEqual(out["status"], "updated")
        self.assertEqual(self.local_head(), head)


class SafetyGuaranteesTest(UpdateTestBase):
    def setUp(self):
        super().setUp()
        commit(self.remote, "a.txt", "2")
        git(self.remote, "tag", "v1.1.0")

    def test_dirty_tree_blocks(self):
        (self.local / "mine.txt").write_text("wip", encoding="utf-8")
        code, out = self.run_update("--apply", "--validate")
        self.assertEqual((code, out["status"]), (1, "blocked_dirty_worktree"))
        self.assertEqual(self.local_head(), self.first)
        self.assertTrue((self.local / "mine.txt").exists())

    def test_local_commits_block(self):
        git(self.local, "config", "user.name", "t")
        git(self.local, "config", "user.email", "t@example.com")
        (self.local / "b.txt").write_text("local", encoding="utf-8")
        git(self.local, "add", "b.txt")
        git(self.local, "commit", "-q", "-m", "local")
        mine = self.local_head()
        code, out = self.run_update("--apply")
        self.assertEqual((code, out["status"]), (1, "blocked_local_commits"))
        self.assertEqual(self.local_head(), mine)


class ValidationTest(UpdateTestBase):
    def worktrees(self):
        return [l for l in git(self.local, "worktree", "list").splitlines()]

    def test_passing_tests_then_fast_forward_and_worktree_removed(self):
        second = commit(self.remote, "a.txt", "2")
        git(self.remote, "tag", "v1.1.0")
        code, out = self.run_update("--apply", "--validate")
        self.assertEqual((code, out["status"]), (0, "updated"))
        self.assertTrue(out["validation"]["tests"]["passed"])
        self.assertTrue(out["validation"]["passed"])
        self.assertEqual(self.local_head(), second)
        self.assertEqual(len(self.worktrees()), 1)

    def test_failing_tests_block_and_leave_repo_untouched(self):
        commit(self.remote, "a.txt", "2", test=FAILING_TEST)
        git(self.remote, "tag", "v1.1.0")
        code, out = self.run_update("--apply", "--validate")
        self.assertEqual((code, out["status"], out["applied"]), (1, "blocked_validation_failed", False))
        self.assertFalse(out["validation"]["tests"]["passed"])
        self.assertEqual(self.local_head(), self.first)
        self.assertEqual(git(self.local, "status", "--porcelain"), "")
        self.assertEqual(len(self.worktrees()), 1)

    def test_validate_without_apply_does_not_run_tests(self):
        commit(self.remote, "a.txt", "2", test=FAILING_TEST)
        git(self.remote, "tag", "v1.1.0")
        code, out = self.run_update("--validate")
        self.assertEqual((code, out["status"]), (0, "update_available"))
        self.assertNotIn("validation", out)


class HelpContractTest(unittest.TestCase):
    def test_help_lists_flags(self):
        proc = subprocess.run([sys.executable, str(SCRIPT), "--help"], text=True, capture_output=True,
                              encoding="utf-8", env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        for flag in ("--branch-head", "--branch", "--remote", "--apply", "--validate"):
            self.assertIn(flag, proc.stdout)


if __name__ == "__main__":
    unittest.main()
