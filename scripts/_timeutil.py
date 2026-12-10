"""Shared timestamp / timezone helpers for the tracker scripts.

Why this exists: the Threads API returns timestamps like
``2023-07-07T19:34:06+0000`` (no colon in the offset). ``datetime.fromisoformat``
rejects that on Python 3.9/3.10, and every caller used to swallow the
``ValueError`` and return ``None``. Parsing here is regex-based so the result
does not depend on the interpreter version.

Stdlib only. ``zoneinfo`` needs the ``tzdata`` package on Windows (see
requirements.txt).
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any, Optional, Tuple

try:  # Python 3.9+
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ImportError:  # pragma: no cover - only on interpreters older than 3.9
    ZoneInfo = None  # type: ignore[assignment]

    class ZoneInfoNotFoundError(KeyError):  # type: ignore[no-redef]
        pass

TIMEZONE_ENV_VAR = "THREADS_TIMEZONE"

_TS_RE = re.compile(
    r"^(?P<y>\d{4})-(?P<mo>\d{2})-(?P<d>\d{2})"
    r"(?:[T ](?P<h>\d{2}):(?P<mi>\d{2})(?::(?P<s>\d{2})(?:[.,](?P<f>\d+))?)?)?"
    r"\s*(?P<tz>Z|z|[+-]\d{2}(?::?\d{2})?)?$"
)

WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def parse_timestamp(value: Any, assume_utc: bool = False) -> Optional[datetime]:
    """Parse an ISO-8601-ish timestamp; return ``None`` when it is invalid.

    Accepts ``Z``, ``+0000``, ``+00:00``, ``+00``, fractional seconds of any
    length, and naive values. Naive values stay naive unless ``assume_utc``.
    """
    if value is None:
        return None
    match = _TS_RE.match(str(value).strip())
    if not match:
        return None
    parts = match.groupdict()
    frac = (parts["f"] or "")[:6].ljust(6, "0")
    tz_text = parts["tz"]
    tz: Optional[tzinfo] = None
    if tz_text:
        if tz_text in ("Z", "z"):
            tz = timezone.utc
        else:
            digits = tz_text[1:].replace(":", "")
            minutes = int(digits[:2]) * 60 + int(digits[2:4] or 0)
            offset = timedelta(minutes=minutes)
            tz = timezone(-offset if tz_text[0] == "-" else offset)
    elif assume_utc:
        tz = timezone.utc
    try:
        return datetime(
            int(parts["y"]), int(parts["mo"]), int(parts["d"]),
            int(parts["h"] or 0), int(parts["mi"] or 0), int(parts["s"] or 0),
            int(frac), tzinfo=tz,
        )
    except ValueError:
        return None


def _detect_system_timezone() -> Optional[str]:
    """Best-effort IANA name of the OS timezone (None when undetectable)."""
    candidates = []
    tz_env = os.environ.get("TZ", "").lstrip(":")
    if tz_env:
        candidates.append(tz_env)
    try:
        text = Path("/etc/timezone").read_text(encoding="utf-8").strip()
        if text:
            candidates.append(text)
    except OSError:
        pass
    try:
        real = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in real:
            candidates.append(real.split("zoneinfo/", 1)[1])
    except OSError:
        pass
    for name in candidates:
        if load_timezone(name) is not None:
            return name
    return None


def load_timezone(name: str) -> Optional[tzinfo]:
    """Return a tzinfo for an IANA name, or ``None`` if unknown."""
    if not name or ZoneInfo is None:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return None


def resolve_timezone(name: Optional[str] = None) -> Tuple[str, tzinfo, str]:
    """Pick the timezone to bucket posting times in.

    Order: explicit ``name`` (e.g. ``--timezone``), ``THREADS_TIMEZONE``, the
    system timezone, then UTC. Returns ``(iana_name, tzinfo, source)`` where
    ``source`` is ``"argument"``, ``"env"``, ``"system"`` or ``"fallback"``.
    Raises ``ValueError`` for an explicit name that is not a valid IANA zone.
    """
    explicit = (name or "").strip()
    if explicit:
        tz = load_timezone(explicit)
        if tz is None:
            raise ValueError(
                f"unknown timezone {explicit!r}; use an IANA name such as Asia/Taipei "
                "(on Windows: pip install tzdata)"
            )
        return explicit, tz, "argument"
    env = os.environ.get(TIMEZONE_ENV_VAR, "").strip()
    if env:
        tz = load_timezone(env)
        if tz is None:
            raise ValueError(f"${TIMEZONE_ENV_VAR}={env!r} is not a valid IANA timezone")
        return env, tz, "env"
    system = _detect_system_timezone()
    if system:
        return system, load_timezone(system), "system"  # type: ignore[return-value]
    return "UTC", timezone.utc, "fallback"


def describe_timezone(name: str, source: str) -> str:
    """One-line message so the user can see which zone was chosen and why."""
    if source == "fallback":
        return (
            "  Timezone: UTC (could not detect the system timezone; "
            "pass --timezone Asia/Taipei or set THREADS_TIMEZONE to bucket posting times locally)"
        )
    return f"  Timezone: {name} (from {source})"


def posting_time_slot(timestamp: Any, tz: Optional[tzinfo] = None) -> Optional[str]:
    """Coarse bucket such as ``Thu 18:00-23:59`` in ``tz`` (UTC when omitted)."""
    dt = parse_timestamp(timestamp, assume_utc=True)
    if dt is None:
        return None
    dt = dt.astimezone(tz or timezone.utc)
    hour = dt.hour
    if hour < 6:
        window = "00:00-05:59"
    elif hour < 12:
        window = "06:00-11:59"
    elif hour < 18:
        window = "12:00-17:59"
    else:
        window = "18:00-23:59"
    # Fixed English names: strftime('%a') follows the OS locale and would
    # break downstream matching on e.g. a zh_TW system.
    return f"{WEEKDAYS[dt.weekday()]} {window}"
