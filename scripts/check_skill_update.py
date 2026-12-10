#!/usr/bin/env python3
"""
AK-Threads-Booster: safely check or apply upstream skill updates.

Usage:
    python scripts/check_skill_update.py                       # newest release tag (vX.Y.Z)
    python scripts/check_skill_update.py --apply --validate    # test in a temp worktree, then fast-forward
    python scripts/check_skill_update.py --branch-head --remote origin --branch main

By default the target is the newest semver release tag (vX.Y.Z) on the
remote. Unreleased branch-head commits are only considered with the explicit
--branch-head flag. With --apply --validate the target is first checked out
into a temporary git worktree and `scripts/tests` must pass there before the
local repo is fast-forwarded.

This script never stashes, resets, rebases, or overwrites local changes.
It only applies updates when the working tree is clean and the update can
fast-forward.
"""

import argparse
import importlib.util
import json
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SEMVER_TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
TEST_TIMEOUT_SECONDS = 900


def run_git(args: List[str], cwd: Path, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        text=True,
        capture_output=True,
        check=check,
    )


def lines(value: str) -> List[str]:
    return [line.strip() for line in value.splitlines() if line.strip()]


def git_output(args: List[str], cwd: Path, check: bool = True) -> str:
    return run_git(args, cwd, check=check).stdout.strip()


def validate_python_files(repo: Path, changed_files: List[str]) -> Dict[str, Any]:
    py_files = [repo / path for path in changed_files if path.endswith(".py") and (repo / path).exists()]
    results = []
    for path in py_files:
        try:
            py_compile.compile(str(path), doraise=True)
            results.append({"file": str(path.relative_to(repo)), "status": "ok"})
        except py_compile.PyCompileError as exc:
            results.append({"file": str(path.relative_to(repo)), "status": "failed", "error": str(exc)})
    return {
        "checked_python_files": [item["file"] for item in results],
        "passed": all(item["status"] == "ok" for item in results),
        "results": results,
    }


def list_release_tags(repo: Path, remote: str) -> List[Tuple[Tuple[int, int, int], str, str]]:
    """Remote semver release tags as (version, tag, commit sha), newest first.

    Annotated tags are peeled to their commit. Pre-release or non-semver tags
    (v1.2.3-rc1, latest, ...) are ignored.
    """
    out = git_output(["ls-remote", "--tags", remote], repo)
    direct: Dict[str, str] = {}
    peeled: Dict[str, str] = {}
    for line in lines(out):
        parts = line.split()
        if len(parts) != 2 or not parts[1].startswith("refs/tags/"):
            continue
        name = parts[1][len("refs/tags/"):]
        if name.endswith("^{}"):
            peeled[name[:-3]] = parts[0]
        else:
            direct[name] = parts[0]
    tags = []
    for name, sha in direct.items():
        match = SEMVER_TAG.match(name)
        if match:
            version = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
            tags.append((version, name, peeled.get(name, sha)))
    tags.sort(reverse=True)
    return tags


def run_tests_in(path: Path) -> Dict[str, Any]:
    """Run the repo's test suite inside `path` (pytest, else unittest discover)."""
    if not (path / "scripts" / "tests").is_dir():
        return {"passed": False, "runner": None, "error": "scripts/tests not found in target"}
    if importlib.util.find_spec("pytest") is not None:
        runner, cmd = "pytest", [sys.executable, "-m", "pytest", "-q", "scripts/tests"]
    else:
        runner, cmd = "unittest", [sys.executable, "-m", "unittest", "discover", "-s", "scripts/tests", "-t", "."]
    try:
        proc = subprocess.run(cmd, cwd=str(path), text=True, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=TEST_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        return {"passed": False, "runner": runner, "error": f"tests timed out after {TEST_TIMEOUT_SECONDS}s"}
    tail = "\n".join((proc.stdout + proc.stderr).strip().splitlines()[-15:])
    return {"passed": proc.returncode == 0, "runner": runner, "returncode": proc.returncode, "output_tail": tail}


def validate_in_worktree(repo: Path, commit: str) -> Dict[str, Any]:
    """Check `commit` out into a throwaway worktree, run tests there, then remove it."""
    tmp = Path(tempfile.mkdtemp(prefix="ak-update-"))
    worktree = tmp / "wt"
    added = False
    try:
        add = run_git(["worktree", "add", "--detach", str(worktree), commit], repo, check=False)
        if add.returncode != 0:
            return {"passed": False, "runner": None, "error": "git worktree add failed: " + add.stderr.strip()}
        added = True
        return run_tests_in(worktree)
    finally:
        if added:
            run_git(["worktree", "remove", "--force", str(worktree)], repo, check=False)
        run_git(["worktree", "prune"], repo, check=False)
        shutil.rmtree(str(tmp), ignore_errors=True)


def emit(result: Dict[str, Any], code: int) -> int:
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return code


def main() -> int:
    parser = argparse.ArgumentParser(description="Check or apply AK-Threads-Booster upstream updates safely.")
    parser.add_argument("--repo", default=".", help="Repository path. Defaults to current directory.")
    parser.add_argument("--remote", default="origin", help="Git remote to fetch from.")
    parser.add_argument("--branch", default="main",
                        help="Remote branch to compare against. Only used with --branch-head.")
    parser.add_argument("--branch-head", action="store_true",
                        help="Target the remote branch head (unreleased commits) instead of the newest "
                             "vX.Y.Z release tag. Explicit opt-in.")
    parser.add_argument("--apply", action="store_true", help="Apply update with fast-forward only when safe.")
    parser.add_argument("--validate", action="store_true",
                        help="With --apply: run scripts/tests in a temporary git worktree of the target first and "
                             "only fast-forward if they pass; then py_compile the changed Python files.")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    mode = "branch_head" if args.branch_head else "release"
    result: Dict[str, Any] = {
        "repo": str(repo),
        "remote": args.remote,
        "branch": args.branch,
        "mode": mode,
        "applied": False,
        "status": "unknown",
        "blockers": [],
    }

    try:
        git_output(["rev-parse", "--is-inside-work-tree"], repo)
    except subprocess.CalledProcessError as exc:
        result.update({"status": "not_git_repo", "error": exc.stderr.strip()})
        return emit(result, 2)

    target_label: str
    try:
        if args.branch_head:
            run_git(["fetch", "--prune", args.remote], repo)
            target_label = f"{args.remote}/{args.branch}"
            target = git_output(["rev-parse", target_label], repo)
        else:
            tags = list_release_tags(repo, args.remote)
            result["release_tags"] = [tag for _v, tag, _sha in tags[:10]]
            if not tags:
                result["status"] = "no_release_tags"
                result["blockers"].append(
                    "Remote has no vX.Y.Z release tags; nothing was changed. "
                    "Use --branch-head to explicitly target unreleased branch commits."
                )
                return emit(result, 0)
            _version, tag, tag_sha = tags[0]
            # Fetch only the tag object graph; no local refs are created or moved.
            run_git(["fetch", "--no-tags", args.remote, f"refs/tags/{tag}"], repo)
            target = git_output(["rev-parse", "FETCH_HEAD^{commit}"], repo)
            target_label = tag
            result["release_tag"] = tag
    except subprocess.CalledProcessError as exc:
        result.update({"status": "fetch_failed", "error": (exc.stderr or str(exc)).strip()})
        return emit(result, 2)

    current_branch = git_output(["branch", "--show-current"], repo, check=False) or "detached"
    local_head = git_output(["rev-parse", "HEAD"], repo)
    dirty = lines(git_output(["status", "--porcelain"], repo, check=False))
    local_only = lines(git_output(["log", "--oneline", f"{target}..HEAD"], repo, check=False))
    upstream_only = lines(git_output(["log", "--oneline", f"HEAD..{target}"], repo, check=False))
    changed_files = lines(git_output(["diff", "--name-only", "HEAD", target], repo, check=False))

    result.update({
        "target": target_label,
        "current_branch": current_branch,
        "local_head": local_head,
        "remote_head": target,
        "dirty_files": dirty,
        "local_only_commits": local_only,
        "upstream_commits": upstream_only,
        "changed_files": changed_files,
    })

    if local_head == target:
        result["status"] = "up_to_date"
        return emit(result, 0)

    if not upstream_only:
        if mode == "release":
            result["status"] = "up_to_date"
            result["note"] = "HEAD already contains the newest release tag."
            return emit(result, 0)
        result["status"] = "local_ahead_or_diverged"
        result["blockers"].append("No fast-forward update is available from upstream.")
        return emit(result, 1)

    if dirty:
        result["status"] = "blocked_dirty_worktree"
        result["blockers"].append("Working tree has uncommitted or untracked files.")
        return emit(result, 1)

    if local_only:
        result["status"] = "blocked_local_commits"
        result["blockers"].append("Local-only commits exist; automatic update would need a human decision.")
        return emit(result, 1)

    if not args.apply:
        result["status"] = "update_available"
        return emit(result, 0)

    validation: Dict[str, Any] = {}
    if args.validate:
        tests = validate_in_worktree(repo, target)
        validation["tests"] = tests
        if not tests["passed"]:
            validation["passed"] = False
            result["validation"] = validation
            result["status"] = "blocked_validation_failed"
            result["blockers"].append("Target failed tests in a temporary worktree; local repo was not changed.")
            return emit(result, 1)

    merge = run_git(["merge", "--ff-only", target], repo, check=False)
    result["merge_stdout"] = merge.stdout.strip()
    result["merge_stderr"] = merge.stderr.strip()
    if merge.returncode != 0:
        result["status"] = "blocked_fast_forward_failed"
        result["blockers"].append("Fast-forward merge failed.")
        return emit(result, 1)

    result["applied"] = True
    result["status"] = "updated"
    result["new_head"] = git_output(["rev-parse", "HEAD"], repo)

    if args.validate:
        compiled = validate_python_files(repo, changed_files)
        validation.update(compiled)
        validation["passed"] = compiled["passed"] and validation["tests"]["passed"]
        result["validation"] = validation
        if not validation["passed"]:
            result["status"] = "updated_validation_failed"
            return emit(result, 1)

    return emit(result, 0)


if __name__ == "__main__":
    raise SystemExit(main())
