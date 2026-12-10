# IG review output

Used by `/ig` mode review. Metric meanings and tiers: `references/metrics.md`.

## Template (decision-first, omit empty sections)

```
判定：<高於 / 持平 / 低於 / 無法判定> 你的同格式基準（<Reels|圖文|輪播>），信心 <高|中|低|無>，比較基準 <24h|72h|7d 快照 / 最新數值>
最強訊號：<metric>（每觸及 <value>，基準中位數 <median>，百分位 <p>；原始數字）
最弱訊號：<metric>（每觸及 <value>，基準中位數 <median>，百分位 <p>；原始數字）
下一步可試：<exactly one concrete test, one variable, what to compare next time>
```

Then, only if they add something:

- Table: metric, value, baseline median, percentile, baseline posts n (all from the script's `metrics`). Reels add average watch time and skip rate.
- Reach line: reach versus baseline reach, described as distribution, not quality.
- Comment read: what real commenters said (quoted as data with the comment id), or "comments not collected".
- Caveats: lag (under 48h or under 72h bucket), thin baseline, missing metrics (name them), hidden counts.

## Rules

- One post never overturns a stable pattern. A single strong or weak post is one observation.
- A "below baseline" verdict is not a failure and is not blamed on the user. Name the weakest signal and one change.
- The next test changes one thing (first 3 seconds, slide-1 text, caption first line, post length) and says what result would count as support.
- Reels: tie hypotheses to watch time, likes per reach, sends per reach (official signals). Image or carousel: tie them to swipe-through, saves, shares, follows.
- Source tier in plain words when you state a platform claim (官方 / 官方說法轉述 / 第三方觀察). Never write "the algorithm will".
- No predictions of future reach from one post. If asked, give directional language and the confidence tier.
- If the script reports tier `none` or verdict `unknown`, show what exists, state what is missing (`missing`, `missing_reasons`), and stop short of a verdict. `next_steps` from the script is a starting point, not the answer: pick one test.
- Skill-level misses (the skill gave wrong advice): only on explicit user confirmation, via `skills/review/references/skill-learning-capture.md`.
