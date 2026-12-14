"""Shared text-hash helpers — two deliberately different variants.

Both variants are persisted in user data, so they must NOT be unified
into one algorithm/length; changing either would orphan existing rows:

- ``text_hash_sha1_12`` (sha1, first 12 hex chars, ``None`` treated as
  ``""``): audience engine.  Stored as ``text_hash`` in
  ``audience_labels.jsonl`` and embedded in preflight run ids / draft
  hashes (``audience_engine._util.text_hash`` re-exports this).
- ``text_hash_sha256_16`` (sha256, first 16 hex chars, no ``None``
  guard): voice engine.  Stored as ``text_hash`` in
  ``voice_pairs.jsonl``; a pair is current only while it matches the
  post's present text (``voice_engine.pairs.text_hash`` re-exports
  this).

Stdlib only.
"""

from __future__ import annotations

import hashlib


def text_hash_sha1_12(text: str) -> str:
    """Audience-engine hash: sha1 of UTF-8 text, first 12 hex chars."""
    return hashlib.sha1((text or "").encode("utf-8")).hexdigest()[:12]


def text_hash_sha256_16(text: str) -> str:
    """Voice-engine hash: sha256 of UTF-8 text, first 16 hex chars."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
