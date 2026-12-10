# IG metrics and baselines

Used by `/ig` modes check and review. Source: `docs/research/instagram-api-and-rules-2026-12.md` section A4 and `knowledge/ig/algorithm-card.md`. The script (`scripts/ig_review.py`) computes; this file explains what the numbers mean.

## Metrics per format

| Metric | Reel | Image / carousel | Meaning and caution |
|---|---|---|---|
| `views` | yes | yes | Replaced plays and impressions (removed 2025). Includes replays |
| `reach` | yes | yes | Unique accounts, estimated. The denominator for every ratio |
| `likes`, `comments` | yes | yes | Like count is absent when the owner hides it |
| `shares` | yes | yes | Shares, used here as the sends proxy (DM sends are the signal Mosseri calls out; the API does not split DM from other shares) |
| `saved` | yes | yes | Save-worthiness |
| `follows` | no | yes | Follows from the post; not available for Reels |
| `total_interactions` | yes | yes | Likes + saves + comments + shares, net of undo |
| `ig_reels_avg_watch_time` | yes | no | Milliseconds. Official lead signal for Reels (watch time) |
| `reels_skip_rate` | yes | no | Share of views skipped in the first 3 seconds; added 2025-12; descriptive only, the card finds no official statement that it ranks Reels |
| `profile_visits` | no | yes | Optional, only if the tracker has it |

Absent or empty means unknown. Never write 0, never average over unknowns, never impute.

## Ratios (per reach)

For each core metric the script computes `metric / reach` for the target post, then the baseline's median, p25, p75 and the target's percentile inside the baseline (`percentile`; for lower-is-better metrics such as skip rate the verdict uses the flipped value). Report per-reach value, baseline median and percentile in plain words ("在你同格式貼文中排前 30%"), not a multiplier the script did not give. Reasons: reach differs hugely between posts, so raw counts mostly measure reach; per-reach ratios isolate how the people who saw it behaved. Reach itself is reported as its own line (distribution), not as quality.

Verdict code from the script: `above` (median percentile of the core signals at or over 60), `at` (between 40 and 60), `below` (at or under 40), `unknown` (no metrics or tier none). Core signals: reach, likes, shares (sends proxy), saves and comments per reach, plus average watch time and skip rate for Reels or follows per reach for image and carousel. `strongest` and `weakest` come from the same list.

Official ranking signals (card, 官方說法轉述): watch time, likes per reach, sends per reach. Weights are not published. "Sends matter more for non-followers, likes slightly more for followers" is the only ordering offered; do not turn it into a multiplier.

## Age buckets and lag

The script tries a 7 day, 72 hour, then 24 hour snapshot (a snapshot within 40 percent of the bucket age counts) and compares the post only with baseline posts that have a snapshot at the same bucket (`basis.type` is `snapshot`). With too few snapshots it falls back to the latest values (`basis.type` is `latest`): baseline posts are then usually older, so read a new post conservatively and say so. A post under 24 hours is `provisional`. Insights lag up to 48 hours and are lifetime values, so a later pull can change them.

## Confidence tiers

From the script (`confidence.tier` with `confidence.reasons`), by the number of same-format baseline posts:

| Tier | Meaning | How to speak |
|---|---|---|
| high | 15 or more same-format posts | State the verdict plainly, still as a hypothesis |
| medium | 5 to 14 posts, or high capped by partial data or a post under 24h | Verdict with a caveat sentence |
| low | under 5 posts | Directional only, name the upgrade condition |
| none | no metrics for the post (captions-only export) | No verdict: say what is missing, ask for an API pull |

Reels and image or carousel posts are separate baselines (video posts follow the feed group; the script reports `group`). Never mix them, and never compare with the Threads tracker.

## What the data cannot say

- Where viewers came from (feed, Reels tab, Explore, profile): not in the insights used here. Do not infer a source mix.
- Why: a ratio is an observation. A cause is a hypothesis; label it with the card's source tier.
- Platform changes: a claimed change is an account hypothesis, not a rule.
