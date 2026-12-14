"""File helpers for the voice engine; every write goes through scripts/_atomic.py.

``atomic_write_json`` / ``atomic_write_text`` are the single
implementation in ``_atomic`` (backup, temp file, atomic
``os.replace``, prune); the wrapper below only preserves this
module's historical ``keep=5`` default and import path.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable, List

try:  # scripts/ on sys.path (CLI, tests)
    import _atomic  # type: ignore
    from _post_features import tracker_posts  # type: ignore  # noqa: F401
except ModuleNotFoundError:  # imported as scripts.voice_engine
    from scripts import _atomic  # type: ignore
    from scripts._post_features import tracker_posts  # type: ignore  # noqa: F401

atomic_write_json = _atomic.atomic_write_json


def atomic_write_text(path, text: str, *, backup: bool = True, keep: int = 5) -> None:
    """Delegate to ``_atomic.atomic_write_text`` (voice default keep=5)."""
    _atomic.atomic_write_text(path, text, backup=backup, keep=keep)


def read_text(path) -> str:
    p = Path(path)
    if not p.exists():
        return ""
    try:
        return p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def read_jsonl(path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for line in read_text(path).splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def write_jsonl(path, rows: Iterable[Dict[str, Any]], *, backup: bool = False) -> None:
    body = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    atomic_write_text(path, body, backup=backup)


def append_jsonl(path, row: Dict[str, Any]) -> None:
    """Append-only log written as read + atomic replace (keeps a backup)."""
    existing = read_text(path)
    if existing and not existing.endswith("\n"):
        existing += "\n"
    atomic_write_text(path, existing + json.dumps(row, ensure_ascii=False) + "\n", backup=True)
