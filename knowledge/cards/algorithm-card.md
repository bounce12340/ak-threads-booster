# Algorithm Quick Card

Version: 1.2.0

Use this for `standard` runtime. Load `knowledge/algorithm.md` only in `deep` mode or when an edge case is unclear.

Evidence order (see `knowledge/data-confidence.md`): **official > reproducible multi-account > single account**. Every claim needs source/URL/date/scope; otherwise label it 未驗證 (unverified) and treat it only as a hypothesis. 「爆文」 = views > 3× the account's own median views (state window and n) — account-internal only.

---

## Reach Model (account-observed hypothesis, 2026-07)

This account has shown stranger-heavy distribution, but without discovery-surface data it remains an account hypothesis. Use the cold-reader test as a quality check; do not state a universal follower/stranger mix.

- **Cold-reader test**: every post must be fully understandable and valuable to someone who has never seen the account.
- Outbound replying to others' posts (海巡) is currently the cheapest exposure lever — quality over volume (algorithm.md A3).

## Time and routine (2026-12 hypothesis, not an official window)

- Slow burn over 24 to 36 hours, with a second wave possible at 15 to 24 hours: 0-2h ask a follow-up, 6-8h add a new angle, 15-24h come back for non-followers.
- Heavy posts: the Taiwan Tue-Thu 20:00-22:00 window is **unverified** (single-operator hypothesis, no multi-account or official source); schedule by the account's own history first and drop the window if history does not support it.
- External link goes in the first comment, one topic tag, one proposition in the first two sentences, rotate angles, check Account Status periodically.
- Patrol: long replies with a view and first-hand case under same-field accounts; never "推/同意".

## Red lines: read the canonical file

**R1–R12 definitions, triggers, and the exact warning format live in `knowledge/_shared/red-lines.md` — the single source. Do not restate them here.** This card only carries the three-round *scan flow* and the S-signal checklist; load `red-lines.md` for the definitions when running the scan.

## Round 1: Direct Red Lines (scan)

Scan official/policy red lines R1, R2, R3, R4, R6, R7, R10, R11. Treat R5 as a graded account-calibrated freshness risk, not a direct platform warning.

## Round 2: Suppression Risks (scan)

Flag as risks, not commands: R8, R9, R12 (stacking — raise when 2+ weak risks appear together), plus the unnumbered risks in `red-lines.md` (topic-freshness decay, low stranger-fit — weight heavily under stranger-first reach, follower-continuity/series format, low share incentive, weak body payoff).

## Round 3: Positive Signals

Look for:

- S1 share/repost potential (track as an account feature; no universal multiplier).
- S2 in-depth comment trigger.
- S3 dwell time from useful detail or narrative motion.
- S6 text/media combination when media exists.
- S7 semantic neighborhood consistency.
- S8 account consistency ("Trust Graph" is an unverified term, not a known official signal; see algorithm.md S8).
- S9 recommendability to strangers (apply the cold-reader test).
- S14 topic freshness budget.
- S15 one precise topic tag / community.
- S16 high-information visual.

## Downgraded claims (do not state as fact)

Unverified until source/URL/date/scope are supplied (detail: algorithm.md §八): DM-share weight 3–5× likes; Buffer 2026 52M+ posts and image/link percentages (incl. the derived link-vs-text +17%); Trust Graph; topic posts getting more views; ML detection coverage/OCR; ~84-day intimacy window; Taiwan Tue–Thu 20:00–22:00 window. The late-2026/2027 four rules (single proposition in first two sentences, link in first comment, one topic tag, 24–36h follow-up) are a single-account operator hypothesis (https://www.threads.com/@darkseoking/post/DgrSstWE8Jl, 2026-12-08), not official.

## Load Full Algorithm When

- A red-line hit is ambiguous.
- Sensitive topics, realistic media, or link destinations are central.
- The user asks for a deep algorithm audit.
- Quick card and tracker evidence conflict.

## reason + strip_when

Reason: Most runs need the checklist, not the full explanatory algorithm knowledge base.

Strip when: The full knowledge file becomes small enough to load routinely, or retrieval can fetch only the relevant section without prompt cost.
