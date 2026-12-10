# IG pre-publish rubrics

Used by `/ig` mode check, after `scripts/ig_checks.py` ran. Rules and their source tiers: `knowledge/ig/algorithm-card.md` (IG-R1 to IG-R12). Everything here is a hypothesis to calibrate with the user's own Insights, not a guarantee.

## Order of the verdict

1. 紅線 (script `checks[]` with `severity` red, plus anything you saw in the images; `verdict.level` is red, yellow or green): direct, first, with the IG-R meaning in words. Hard rules (platform blocks) and lost recommendation eligibility are labelled differently from risks.
2. 判定: 可發 / 修了再發 / 不建議發.
3. At most three pointed fixes: where (second 0:00 to 0:03, slide 2, the phrase "..."), issue, concrete alternative, reason. No manufactured problems: if solid, say "No pointed changes required."
4. Low-confidence items last, each marked with its source tier. Anything that rests on the Help Center, a third party or a stale API page is low confidence.

## 影音貼文 (Reels / video)

Open every `path` in `frames_for_visual_review` with Read; each entry has `at` (timestamp) and `judge[]` (what to look at). Say which timestamp you judged. If `video.tools_missing` or entries in `skipped` show ffmpeg/ffprobe checks did not run, say those checks did not run.

| Check | Look for |
|---|---|
| First 3 seconds | A reason to stay is on screen or audible within 1 to 3 seconds: a result, a question, motion, a face. Slow logo or intro cards are the common failure. Official tip, not a rule |
| Watch-time drivers | One idea per video, no dead air, cuts or captions that carry the viewer to the end. Watch time is the first signal in the card |
| Loopability | The last second connects to the first (same line, same visual, open question). Replays raise views; mark as hypothesis |
| Sends-worthy payoff | Is there a moment someone would DM to a friend: a useful step, a "this is you" line, a surprise? If the honest answer is no, say the post likely earns views but few sends |
| On-screen text and safe zones | Key text inside the central area, away from the bottom caption and button area and the top edge; text not covering most of the frame. Safe-zone numbers are third-party (Planoly), low confidence |
| Foreign-app watermark or logo | Any visible TikTok / CapCut / other-app mark or corner logo: red line IG-R4 (not eligible for recommendation) |
| Frame quality | 9:16, no black borders, sharp, sound on. Muted, bordered, mostly-text Reels are down-ranked per the card (relayed) |
| Length | 3 minutes or less for recommendation to new viewers (relayed official); the script reports duration |
| Speech | Judge from the user's transcript only. If a claim is health, finance or political, apply IG-R9 with care and say it is a judgement |
| Originality | Re-uploads, borders or subtitles on others' content: IG-R7. Ask if unsure; do not accuse |

## 圖文貼文 (single image / carousel)

Open each `path` in `frames_for_visual_review` (the script lists the images or a contact sheet with `judge[]` hints).

| Check | Look for |
|---|---|
| First slide hook | Does slide 1 alone say who it is for and what they get? It is also what profile-grid and feed show first |
| Swipe-through | Each slide ends with a reason to swipe: unfinished thought, numbered step, visual continuity. Predicted swipe-through is a listed feed signal (official) |
| Save-worthiness | Checklist, template, number, comparison, steps: something a person keeps. Mark as hypothesis |
| Text density | Readable at phone size; one point per slide; text overlay is a feed signal (informativeness), not a penalty |
| Crop and grid | Ratio between 4:5 and 1.91:1 for API publishing; key subject inside the central region because the grid crops to 3:4. Pixel values are third party, low confidence |
| Last slide | A clear next step that is not engagement bait (IG-R8): no "comment YES", no "share to 3 friends" |
| Caption preview | First line carries the claim (the feed folds after roughly 125 characters, third-party heuristic); under 2,200 characters (IG-R1); at most 5 hashtags (warn above 5, hard fail above 30); at most 20 mentions; links in captions are not clickable |
| Alt text | Optional; images up to 1,000 characters |

## Caption (both formats)

- Script result first (`caption.*` checks: length, hashtags, mentions, fold line, links, engagement bait). Each check carries `source_confidence` H, M or L; repeat it for L items.
- Voice: `python scripts/voice.py check --draft-file caption.txt --json` when a voice profile exists; observation-only, never a rewrite. IG captions can differ from Threads posts, so treat a single drift flag as weak.
- AI tone: report only clear patterns; check the voice whitelist in `knowledge/cards/ai-tone-card.md` before flagging.
- Realistic AI image, video or audio must be labelled (IG-R10, relayed, low-medium confidence).

## Output template

```
紅線
- ...（無則寫「未觸發」）
判定：可發 / 修了再發 / 不建議發
重點修正（最多 3 項）
1. 位置｜問題｜具體替代｜原因
已看過的畫面：<frame/slide list>
信心與限制：<what the script could not check, low-confidence rules used>
```

Keep it short. The user has the final say except on hard rules.
