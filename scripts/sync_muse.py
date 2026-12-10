#!/usr/bin/env python3
"""
AK-Threads-Booster: regenerate the text-only knowledge copy in muse/knowledge/.

`knowledge/` is the source of truth. Every managed file in `muse/knowledge/`
is its source with the explicit, mechanical REWRITE_RULES below applied (path
flattening and removal of references to Python scripts, which the text-only
edition cannot run). Edit `knowledge/`, then run this script; never edit a
managed muse file by hand.

Usage:
    python scripts/sync_muse.py            # write mode: regenerate muse/knowledge
    python scripts/sync_muse.py --check    # exit 1 and print a unified diff if stale

Files in muse/knowledge/ that have no entry in SOURCE_MAP are reported as
unmanaged and never touched.
"""

import argparse
import difflib
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
MUSE_DIR = Path("muse") / "knowledge"

# muse file name -> source path (relative to repo root). knowledge/ wins.
SOURCE_MAP: Dict[str, str] = {
    "red-lines.md": "knowledge/_shared/red-lines.md",
    "recommender-decision-layer.md": "knowledge/_shared/recommender-decision-layer.md",
    "operator-observations.md": "knowledge/_shared/operator-observations.md",
    "algorithm.md": "knowledge/algorithm.md",
    "ai-detection.md": "knowledge/ai-detection.md",
    "psychology.md": "knowledge/psychology.md",
    "data-confidence.md": "knowledge/data-confidence.md",
    "ai-tone-card.md": "knowledge/cards/ai-tone-card.md",
    "algorithm-card.md": "knowledge/cards/algorithm-card.md",
    "psychology-card.md": "knowledge/cards/psychology-card.md",
    "recommender-card.md": "knowledge/cards/recommender-card.md",
}

# Applied in order to every managed file. (name, pattern, replacement)
REWRITE_RULES: List[Tuple[str, "re.Pattern[str]", str]] = [
    # 1. The text-only edition is flat: `_shared/x.md` -> `x.md`,
    #    `knowledge/_shared/x.md` -> `knowledge/x.md`, `Glob **/knowledge/_shared/x.md` likewise.
    ("flatten-shared-path", re.compile(r"_shared/"), ""),
    # 2. Drop parenthetical pointers to a check implemented in a Python script.
    ("drop-post-checks-ref", re.compile(r"（`post_checks\.py` 的 `[A-Za-z_]+`）"), ""),
    # 3. voice.py cannot run in the text-only edition: point at the voice card instead.
    ("voice-source-zh",
     re.compile(r"來源以 `python scripts/voice\.py profile` 與 `voice\.py check` 的結果為準。"),
     "來源以聲音卡為準。"),
    ("voice-source-en",
     re.compile(r"Source: `python scripts/voice\.py profile` \(habit phrases, registers\) and `voice\.py check`\."),
     "Source: the voice card."),
]


def transform(text: str) -> str:
    for _name, pattern, replacement in REWRITE_RULES:
        text = pattern.sub(replacement, text)
    return text


def read_text(path: Path) -> Optional[str]:
    if not path.exists():
        return None
    # newline="" keeps CRLF/LF exactly as stored so the comparison is byte-faithful.
    with path.open("r", encoding="utf-8", newline="") as handle:
        return handle.read()


def plan(root: Path) -> Tuple[List[Tuple[str, str, Optional[str], str]], List[str], List[str]]:
    """Return (entries, unmanaged, missing_sources).

    entries: (muse_rel_path, source_rel_path, current_text_or_None, expected_text)
    """
    entries = []
    missing = []
    for muse_name, source_rel in sorted(SOURCE_MAP.items()):
        source = read_text(root / source_rel)
        if source is None:
            missing.append(source_rel)
            continue
        muse_rel = (MUSE_DIR / muse_name).as_posix()
        entries.append((muse_rel, source_rel, read_text(root / muse_rel), transform(source)))
    muse_dir = root / MUSE_DIR
    existing = sorted(p.name for p in muse_dir.glob("*.md")) if muse_dir.is_dir() else []
    unmanaged = [(MUSE_DIR / name).as_posix() for name in existing if name not in SOURCE_MAP]
    return entries, unmanaged, missing


def unified_diff(rel: str, current: Optional[str], expected: str) -> str:
    return "".join(difflib.unified_diff(
        (current or "").splitlines(keepends=True),
        expected.splitlines(keepends=True),
        fromfile=f"a/{rel}",
        tofile=f"b/{rel}",
    ))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Regenerate muse/knowledge/ from knowledge/ (source of truth) using explicit rewrite rules.")
    parser.add_argument("--check", action="store_true",
                        help="Do not write; print a unified diff and exit 1 if any muse file is stale.")
    parser.add_argument("--root", default=str(ROOT), help="Repository root. Defaults to this checkout.")
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    root = Path(args.root).resolve()
    entries, unmanaged, missing = plan(root)
    if missing:
        for rel in missing:
            print(f"error: source file missing: {rel}", file=sys.stderr)
        return 2

    stale = [(m, s, cur, exp) for (m, s, cur, exp) in entries if cur != exp]
    if unmanaged:
        print("unmanaged (no source in knowledge/, left alone): " + ", ".join(unmanaged))

    if args.check:
        for muse_rel, _source, current, expected in stale:
            sys.stdout.write(unified_diff(muse_rel, current, expected))
        if stale:
            print(f"muse/knowledge is out of sync ({len(stale)} file(s)). "
                  "Run: python scripts/sync_muse.py", file=sys.stderr)
            return 1
        print(f"muse/knowledge is in sync ({len(entries)} managed file(s)).")
        return 0

    for muse_rel, _source, _current, expected in stale:
        target = root / muse_rel
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8", newline="") as handle:
            handle.write(expected)
        print(f"updated {muse_rel}")
    print(f"{len(stale)} updated, {len(entries) - len(stale)} already in sync.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
