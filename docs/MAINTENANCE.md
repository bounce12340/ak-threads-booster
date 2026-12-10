# AK-Threads-Booster — Maintenance Rationale

Editor-only companion to `knowledge/_shared/runtime.md`. It holds the `reason` / `strip_when` justification for every runtime rule so the runtime file stays lean. **Runtime never loads this file**: it tells a future maintainer why a rule exists and when to retire it.

Rewritten for 3.0.0; extended in 3.1.0 with Voice 2 and the virtual audience. The former token-mode gate, voice runtime pack and exemplar generation feedback were removed with the old voice pipeline.

---

## Config toggles (`threads_booster_config.json`)

| Component | Reason | Strip when |
|---|---|---|
| `discussion_mode` toggle | Users differ: some want dialogue, some want fast output. | >95% of users keep one mode: remove the toggle, adopt that mode. |
| `research_angle_expansion` toggle | Surfaced angles sometimes derail users who already know what to say. | Accepted angles consistently lift performance: make it always-on and remove the toggle. |
| `ask` mode | Reduces friction for users who do not yet know which mode fits. | Logs show `ask` rarely persists: collapse to a default plus one setup question. |
| `runtime.depth` override | Depth is automatic (`standard`, or `deep` for important posts, full rationale or ambiguous red lines); the key lets a user pin it. | Automatic depth is never overridden in practice. |
| `runtime.compiled_memory` | Daily runs use source-linked summaries with tracker fallback. | The tracker moves to a queryable store with cheap filtered reads. |
| `analyze.output_mode` | Most users need the decision layer more than the full report. | Users consistently choose `full`, or the UI collapses sections for free. |
| `analyze.what_if` | What-If can be misread as causal proof, so it is gated. | Users reliably understand the historical-analogy boundary and evals show no causal-lift leaks. |

Legacy `token_mode` is ignored without error. It was removed because the question cost every run a turn and users could not judge the tradeoff in advance; the skill now decides depth from the request.

## Runtime components

| Component | Reason | Strip when |
|---|---|---|
| Automatic depth | Saves loading full knowledge on routine runs without asking. | Context cost stops mattering, or section-level retrieval makes full loads cheap. |
| `knowledge/INDEX.md` | Skills load the card and heading a decision needs instead of preloading files. | The platform offers reliable section-level retrieval with provenance. |
| Compiled memory preference | Comparison sets are mostly deterministic and can be precomputed with provenance. | Native retrieval over the tracker is cheap. |
| Brief analyze output | Output is part of the cost; many runs need only the decision layer. | Users consistently request full reports. |
| Adaptive rerun dispatch | Saves cost on small revisions. | The platform provides diff-aware rerun caching. |
| `scripts/post_checks.py` first | Counts, fold line, link limit and lexical red-line candidates are deterministic; scripts do them for free and with no drift. | Judgment is never needed on these items (never expected). |

## Voice model (3.0)

| Component | Reason | Strip when |
|---|---|---|
| Real posts as the generator (`voice.py packet`) | Complete verbatim posts carry layout, rhythm and openers that a descriptive profile loses. | A validated authorship model replaces retrieval. |
| Script checker (`voice.py check`) | Model self-assessment of "sounds like me" is unreliable; a script gives a repeatable, per-account calibrated score. | Blind user preference and correction cost become the primary gate. |
| Per-account `voice.py eval` | Discrimination differs by account and corpus size; the number must be measured, not assumed. | Never; keep per account. |
| Edit learning (`voice.py learn`) | The user's edits are the strongest, cheapest signal of "not me". | A consented learned retriever or native A/B system replaces it. |
| Three-section `brand_voice.md` | Only human-owned lists and one machine block remain, so nothing generated can overwrite the user's words. | Never; ownership boundary. |
| Check after the red-line gate | Voice fixes must not reintroduce a red line. | Both gates merge into one deterministic pass. |

## Voice 2 and virtual audience (3.1)

| Component | Reason | Strip when |
|---|---|---|
| Holdout (`voice.py holdout init`) | Accuracy measured on posts the engine learned from is meaningless; the fixed holdout is the only honest test set. | Never; a differently seeded holdout replaces the set only with consent. |
| Neutral pairs | The author-vs-neutral contrast is what makes distinctive wording and rewrite rules measurable for any author and topic. | A validated automatic neutraliser replaces the language pass. |
| Verbatim-quote validation of rules and mind | LLM-written inductions are plausible by default; requiring a quote that exists in the cited post is the cheapest hallucination guard. | The induction is done by a deterministic miner. |
| Judge validation before any verdict | A judge that cannot tell the real post from its neutral paraphrase says nothing about drafts. | Never. |
| Agents from labelled real comments | The 2.x agents were invented and scored their own drafts. Evidence-linked, editable agents keep the concept without that failure. | Real survey or native A/B audience data exists. |
| Isolated run, hook gate first, forced negative, script caps | Each answers one sycophancy path: self-scoring, rescuing a weak hook with the body, all-positive output, uncapped optimism. | The leave-one-out backtest shows the agents add nothing over the baseline: keep only the deterministic brief. |
| Baseline always shown, `review` and `loo` | Calibration is the only evidence the agents are worth reading; an honest "no demonstrated advantage" is a valid result. | Never. |
| Reader versus author text in the tracker schema | Mixing the author's replies into reader text made the old audience layer analyse the author's own words. | The importer guarantees the split. |

## Instagram (`/ig`, 3.1)

| Component | Reason | Strip when |
|---|---|---|
| Separate `ig_daily_tracker.json` | Instagram metrics, formats and baselines differ from Threads; mixing them would corrupt both baselines. | Never; one tracker per platform. |
| Instagram API with Instagram Login (no Facebook Page) | Simplest official read path for one's own Professional account, Standard Access without App Review; scopes limited to `instagram_business_basic` and `instagram_business_manage_comments`. | Meta changes the login or scope model, or a Page-linked flow becomes the only route for insights. |
| Export parser fallback | Personal accounts cannot use the API; captions still support voice and the pre-publish check, but review has no metrics to compare. | Never; the fallback is the only route for personal accounts. |
| Script-first check, then agent opens listed frames | Watermarks, hook, text density and safe zones are visual; scripts only measure (ratio, duration, caption). Requiring the agent to open each listed image prevents claims about frames it never saw. | A deterministic detector replaces visual review for a given check. |
| Per-reach ratios against the user's same-format baseline, age buckets, confidence tiers | Reach differs enormously between posts and metrics lag up to 48 hours; Reels and image/carousel behave differently. | The platform exposes a native own-account benchmark. |
| `knowledge/ig/algorithm-card.md` with source tiers | Official sources publish signals without weights; many popular numbers are third-party. Tiering keeps hypotheses from being quoted as facts. | A rule is promoted from a hypothesis to a hard check after verification on the official page. |
| Stories and publishing excluded | Story insights vanish after 24 hours and need polling; publishing needs extra scopes and risks unattended posts. | Never for auto-posting (the skill does not post for the user). |

Maintenance notes: `knowledge/ig/algorithm-card.md` is a quick card (version 0.1.0 draft) backed by `docs/research/instagram-api-and-rules-2026-12.md`; re-verify any item taken from relayed pages before turning it into a blocking rule. Metric names change (plays, impressions and video_views were removed): update `scripts/fetch_instagram.py` and `skills/ig/references/metrics.md` together. The Instagram card is not part of the text-only edition: `/ig` needs scripts and image reading, so `scripts/sync_muse.py` does not copy it.

## Workspace

`threads_workspace.json` is the shared hand-off between skills and agent sessions. Reason: ideas, drafts and the queue must survive across sessions and tools. Strip when they share a database. Writes re-read and bump `revision` so neither side overwrites the other.

---

## Config conflict resolution

If a skill's documented behavior contradicts the config schema in `runtime.md`, the schema wins; update the skill to match.

---

## Workflows

### `muse/knowledge/` (text-only edition)

`muse/knowledge/` is a generated copy of files from `knowledge/` and `knowledge/_shared/` (plus `knowledge/cards/*-card.md`) for agents that can only read text. **`knowledge/` is the source of truth. Edit `knowledge/`, then run `python scripts/sync_muse.py`; never edit a managed muse file by hand.** The script applies the explicit `REWRITE_RULES` in `scripts/sync_muse.py` (flatten `_shared/` paths, drop `post_checks.py` pointers, replace `voice.py` references with "the voice card"). Add a new rule there, with a test, if a new script reference needs the same treatment. `--check` prints a unified diff and exits 1 when a muse file is stale; CI and `scripts/tests/test_sync_muse.py` run it. Files in `muse/knowledge/` with no entry in `SOURCE_MAP` are reported as unmanaged and left alone.

### CI

`.github/workflows/tests.yml` runs `python -m pytest -q scripts/tests` and `python scripts/sync_muse.py --check` on push and pull request (Ubuntu with Python 3.9 and 3.12, Windows with 3.12 for the cp950 handling). Local equivalent: `pip install -r scripts/requirements.txt -r requirements-dev.txt`.

### Skill updates (`scripts/check_skill_update.py`)

Default target is the newest `vX.Y.Z` release tag on the remote, so unreleased pushes are never executed by an auto-update. Cut a release by pushing a semver tag. `--apply --validate` checks the target out into a temporary `git worktree`, runs `scripts/tests` there (pytest, else unittest), and only fast-forwards if they pass; the worktree is always removed. `--branch-head` is an explicit opt-in for unreleased branch commits. A remote with no release tags reports `no_release_tags` and changes nothing. Guarantees unchanged: never stash, reset, rebase or overwrite; clean tree required; fast-forward only.
