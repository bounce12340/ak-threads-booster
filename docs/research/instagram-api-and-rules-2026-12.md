# Instagram API and platform rules (research, 2026-12-10)

Purpose: input for adding Instagram support to ak-threads-booster (branch feature/instagram).
Method: WebFetch/WebSearch on 2026-12-10. The fetch tool returned stored copies of pages; where the tool gave a
`retrieved_at` stamp it is shown as "src-date". "Checked" = date I read it (always 2026-12-10).
Confidence: H = official Meta/Instagram page read directly, consistent; M = official page but extracted via summary / minor
internal inconsistency, or reliable secondary quoting official text; L = third party only or conflicting.

Not reachable in this session (approval prompt unanswered, not retried): help.instagram.com pages and any creators.instagram.com URL
that I had not seen in a prior result. Anything that depends on those is marked as secondary.

---------------------------------------------------------------------------
## A. API for a creator's OWN account data

### A1. Which API
| Item | Finding | Source | src-date | Conf |
|---|---|---|---|---|
| Two configs | Instagram API with Instagram Login: host graph.instagram.com, login with Instagram credentials, Instagram User token, no Facebook Page required. Facebook Login: host graph.facebook.com, needs IG account linked to a Facebook Page, FB User/Page token. | https://developers.facebook.com/docs/instagram-platform/overview | unknown | H |
| Launch of IG-Login API | 2024-07-23: Page no longer required, host graph.instagram.com, new permissions | https://developers.facebook.com/docs/instagram-platform/changelog | unknown | H |
| Account types | Professional only (Business or Creator). Personal accounts not supported. Basic Display API was shut down 2024-12-04 (all requests error). | overview + changelog (same URLs) | unknown | H |
| Insights on IG-Login API | Available since 2025-01-21 (before that, insights needed Facebook Login). | changelog | unknown | H |
| Recommendation for solo creator | Instagram Login (graph.instagram.com): simplest (no Page). Limits vs Facebook Login: no insights webhooks, no ordered_comments, no total_* metrics, some media fields marked FB-only (see A2). Use Facebook Login only if user already has Page-linked IG and needs those. | derived | - | M |
| Access level / app review | Standard Access is default and "sufficient if the app only serves your own or managed accounts" (accounts added to the app dashboard with a role). Advanced Access (App Review + Business Verification) only to serve accounts you do not own/manage. => Own-account tool needs NO app review. Caveat: "Under Standard Access some features may not work properly" (unspecified). | overview | unknown | H |
| Scopes (IG Login) | instagram_business_basic, instagram_business_content_publish, instagram_business_manage_comments, instagram_business_manage_messages. Old business_basic etc. were deprecated 2025-01-27 (changed from 2024-12-17). Read-only tool needs: instagram_business_basic (media, insights) + instagram_business_manage_comments (comments). | changelog; https://developers.facebook.com/docs/instagram-platform/instagram-api-with-instagram-login | unknown | H |
| Scopes (FB Login) | instagram_basic, instagram_manage_insights, instagram_manage_comments, pages_show_list / pages_read_engagement (permission list for /media reading page: instagram_basic + pages_read_engagement or pages_show_list). instagram_manage_insights not re-verified this session. | https://developers.facebook.com/docs/instagram-api/reference/ig-user/media | unknown | M |
| Graph API version | Latest = v26.0 (introduced 2026-07-29). v25.0 introduced 2026-02-18; v24.0 2025-10-08; v23.0 2025-05-29; v22.0 2025-01-21. Media-insights doc still says "latest v25.0" (stale). Unversioned calls use the app-creation-time version. Recommend a configurable constant, default `v25.0` (known-good in docs), allow v26.0. | https://developers.facebook.com/docs/graph-api/changelog | 2026-10-27 | H (versions) / M (IG endpoints verified on v26) |

### A2. Token flow (Instagram Login)
Source for all rows: https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login/business-login.md (src-date 2026-10-27) and https://developers.facebook.com/documentation/instagram-platform/reference/access_token ; conf H unless noted.

1. Authorize: `https://www.instagram.com/oauth/authorize?client_id=<IG_APP_ID>&redirect_uri=<URI>&response_type=code&scope=instagram_business_basic,...` (optional `state`, `force_reauth`; `enable_fb_login` was deprecated 2025-06-14 then re-listed as added 2026-02-06 - conflicting changelog, ignore the param).
2. Code -> short-lived token: `POST https://api.instagram.com/oauth/access_token` form fields client_id, client_secret, grant_type=authorization_code, redirect_uri, code. Code valid 1 hour, single use. Short-lived token ~1 hour (overview page).
3. Short -> long-lived: `GET https://graph.instagram.com/access_token?grant_type=ig_exchange_token&client_secret=<SECRET>&access_token=<SHORT>` returns {access_token, token_type: "bearer", expires_in: 5184000}. 60 days. Server-side only (secret).
4. Refresh: `GET https://graph.instagram.com/refresh_access_token?grant_type=ig_refresh_token&access_token=<LONG>`. Requires token >= 24h old, not yet expired, and instagram_business_basic granted. A token not refreshed within 60 days expires and cannot be refreshed (user must re-auth). The page for refresh_access_token itself returned 404 in the tool; conditions taken from the business-login page.
5. Solo-creator shortcut: App Dashboard > "API setup with Instagram login" > "Generate token" for an added tester account produces a token without building the OAuth redirect (Standard Access). Mentioned in Meta's get-started flow; the get-started page returned an error in this session -> conf L. Treat as optional.

### A3. List own media
| Item | Finding | Source | src-date | Conf |
|---|---|---|---|---|
| Endpoint | `GET https://graph.instagram.com/{version}/me/media?fields=...` (or `/{ig-user-id}/media`). Returns max 10,000 most recent media. Stories are NOT returned (use `/{ig-user-id}/stories`). | https://developers.facebook.com/docs/instagram-api/reference/ig-user/media | unknown | H (limit, stories) / M (`me` alias with IG Login, widely used, not re-read) |
| Pagination | Time-based `since` / `until` (unix timestamp or strtotime). Standard Graph cursor paging (`paging.cursors.after`, `paging.next`) and `limit` are standard Graph behaviour but the per-edge max `limit` was not stated on the page. | same | unknown | M / L for limit max |
| Fields (IG Media node) | id, caption, media_type (IMAGE, VIDEO, CAROUSEL_ALBUM), media_product_type (FEED, REELS, STORY, AD), timestamp (ISO 8601 UTC), permalink, like_count, comments_count, thumbnail_url (VIDEO only), media_url (omitted for copyrighted/flagged media), shortcode, is_comment_enabled, is_shared_to_feed (Reels), alt_text, owner, username, children (edge; carousel children), view_count (Business Discovery only), copyright_check_information. New FB-Login-only: shares_count, saved_count, reposts_count, total_like_count, total_comments_count, total_views_count. | https://developers.facebook.com/docs/instagram-platform/reference/instagram-media | unknown | M |
| IG-Login gotcha | The reference summary marked `media_product_type`, `caption` and the *_count fields as "Facebook Login only". `caption` certainly works with IG Login in practice, so this marking is probably an extraction artefact. Engineering: request the full field list; on a (#100)-style field error retry with a reduced list; do not hard-fail. | same | - | L |
| like_count / comments_count | Exclude promoted/ad activity and carousel children; comments_count includes replies; like_count omitted if owner hid like counts. | same | - | H |
| Carousel | `children{id,media_type,media_url,thumbnail_url}` via field expansion. Children do not support permalink, saved/shares counts, insights. | same | - | M |
| Hidden metrics | If owner hides likes/comments/views/reposts/shares, those fields are simply absent. Code must treat every metric as optional. | same | - | H |

### A4. Media insights
`GET https://graph.instagram.com/{version}/{media-id}/insights?metric=a,b,c` ; reference: https://developers.facebook.com/docs/instagram-platform/reference/instagram-media/insights (src-date 2026-10-26 for .md copy). Response period is always `lifetime` (the `period` parameter lists more values but response is lifetime). Data may lag up to 48h; stored up to 2 years. Create/update/delete unsupported.

Metrics currently valid (conf H unless noted; "~" = estimated/in development per Meta):
| Metric | FEED (IMAGE, CAROUSEL parent) | REELS | STORY | Notes |
|---|---|---|---|---|
| views | yes | yes | yes | Introduced 2025-01-21 as replacement of plays/impressions. "in development" |
| reach | yes | yes | yes | unique accounts; estimated |
| saved | yes | yes | no | |
| shares | yes | yes | yes | |
| total_interactions | yes | yes | yes | likes+saves+comments+shares minus unlikes/unsaves/deleted comments |
| likes | yes | yes | no | |
| comments | yes | yes | no | |
| reposts | yes | yes | yes | added 2025-12-03 |
| follows | yes | no | yes | |
| profile_visits | yes | no | yes | |
| profile_activity (breakdown action_type) | yes | no | yes | breakdown values BIO_LINK_CLICKED, CALL, DIRECTION, EMAIL, OTHER, TEXT |
| ig_reels_avg_watch_time | no | yes | no | ms |
| ig_reels_video_view_total_time | no | yes | no | ~ in development; includes replays |
| reels_skip_rate | no | yes | no | added 2025-12-03; share of views skipped within first 3s; ~ |
| crossposted_views, facebook_views | yes | yes | yes (table) | throw an error if media not shared to Facebook; added 2025-12-03 |
| replies, navigation (breakdown story_navigation_action_type) | no | no | yes | replies returns 0 for users in Europe/Japan; story metrics < 5 viewers -> error code 10 "Not enough viewers for the media to show insights" |
| total_likes, total_comments, total_views | yes | yes | total_views only | Facebook Login only (include promoted) |

Deprecated / removed:
| Metric | Change | Effective | Source | Conf |
|---|---|---|---|---|
| plays, clips_replays_count, ig_reels_aggregated_all_plays_count | removed; use `views` | v22.0+ and all versions 2025-04-21 (announced 2025-01-21) | changelog | H |
| impressions (media) | removed for media created on/after 2024-07-02; older media still return it on older flows (boundary wording inconsistent: "on or before Jul 1" vs "before Jul 2"); requests for newer media error after 2025-04-21. Use `views`. | 2025-04-21 | changelog + insights ref | H |
| video_views (media) | removed | v21.0+, all versions 2025-01-08 (announced 2024-10-02) | changelog | H |
| User-level time series (email_contacts, get_direction_clicks, profile_views, text_message_clicks, website_clicks, phone_call_clicks) | removed | 2025-01-08 | changelog | H |
| carousel_album_* metrics (carousel_album_reach etc.) | not listed in the current reference; removal date NOT confirmed | ? | - | L |
| Instagram v1.0 endpoints (~30) | deprecated | v22.0+, all versions 2025-05-20 | changelog | H |

Rules and errors:
- Carousel: the media-insights reference says insights are unavailable for media inside an album (children). Whether the parent CAROUSEL_ALBUM works as FEED was ambiguous in my two extractions (one table lists only Feed/Reels/Story columns; one note says "album media has no insights"). Practical: treat parent as FEED, call with the FEED list, catch error and mark `insights_unavailable`. Conf L - verify with a live call.
- Breakdown on a metric that does not support it -> "An unknown error has occurred." Do not batch breakdown metrics with others.
- Unavailable data returns an empty `data` array, not 0. Never write 0.
- Unsupported metric/media combination: the exact error text is NOT documented in the pages I could read (community threads exist: developers.secure.facebook.com/community/threads/506589748706709 - not opened). Plan: request metrics per media product type from the table above, and on failure retry metric-by-metric. Conf L for message format.
- Story insights vanish after 24h unless story in highlight; insights webhooks (`story_insights`) are not supported on Instagram Login -> a tool must poll within 24h.

### A5. Comments on own media
| Item | Finding | Source | Conf |
|---|---|---|---|
| Endpoint | `GET /{media-id}/comments` ; fields id, text, timestamp (also username, like_count, replies via fields expansion - not all re-verified). Default newest first, max 50 per query, cannot filter by timestamp, top-level only unless `replies` expanded. | https://developers.facebook.com/docs/instagram-api/reference/ig-media/comments (src-date unknown) | H (limits) / M (fields) |
| Permissions | IG Login: instagram_business_basic + instagram_business_manage_comments. FB Login: instagram_basic + instagram_manage_comments. | same | H |
| ordered_comments | Not available with Instagram Login. | same | H |
| Pagination for /comments | not described on the page; standard cursor paging assumed | - | L |

### A6. Rate limits
| Item | Finding | Source | Conf |
|---|---|---|---|
| Formula | Business Use Case rate limit: calls per rolling 24h = 4800 x number of impressions of the account's content in last 24h, per app + app-user pair. Messaging excluded. Low-traffic accounts therefore get few calls (impressions 0 => very low budget). | https://developers.facebook.com/docs/instagram-platform/overview#rate-limiting (src-date unknown) | H |
| Insights-specific limits, error codes (e.g. 4, 17, 32, 613), headers (x-app-usage / x-business-use-case-usage) | NOT in the page. Implement generic backoff on HTTP 429 and Graph error codes 4/17/32/613; conf L for code list (general Graph knowledge). | - | L |
| Content publishing (if ever used) | 100 API-published posts / 24h moving window (carousel = 1); a carousel paragraph in same doc says 50 (doc conflict); 400 containers / 24h; check via GET /{ig-id}/content_publishing_limit. Read-only tool does not need this. | https://developers.facebook.com/documentation/instagram-platform/content-publishing | M |
| Webhooks | Recommended by Meta to cut polling; insights webhooks not supported on IG Login. | overview | H |

---------------------------------------------------------------------------
## B. Platform rules for a pre-publish check

| Rule | Value | Source | Date | Conf |
|---|---|---|---|---|
| Caption max length | 2,200 characters (API container docs; also third-party) | https://developers.facebook.com/docs/instagram-api/reference/ig-user/media | unknown | H |
| Chars before "...more" in feed | ~125 characters (third-party, not tied to an official doc; varies with line breaks and device; Reels overlay shows less). Treat as heuristic. | https://growthscribe.com/instagram-caption-character-limit/ | page dated 2026-07-02 | L |
| Hashtag limit | IN-APP: capped at 5 per caption for reels and posts. Announced 2025-12-18 on Instagram's official Threads account @creators ("Instagram will gradually update the number of hashtags that you can include in a caption for a reel or post to five"), rolled out gradually; replaced a earlier test of 3. Earlier limit was 30. Whether it also limits comments is not stated. The API container page still says "30 hashtags" (stale or enforcement differs) -> pre-publish check: warn > 5, hard-fail > 30. | https://www.socialmediatoday.com/news/instagram-implements-new-limits-on-hashtag-use/808309/ (src-date 2026-12-09) ; keywordseverywhere.com/news/instagram-algorithm-updates/ (2026-12-10) | 2025-12-18 | M (secondary quoting official post; I could not open the Threads post) |
| Hashtag discovery value | Instagram says fewer, targeted hashtags; Mosseri has repeatedly said hashtags do not boost reach (no link/date retrieved) | same | - | L |
| @mentions | max 20 @tags per caption (API doc) | ig-user/media reference | unknown | M |
| Links in caption | NOT clickable on Instagram (only bio, Stories link sticker, ads). I did not retrieve an official page this session; widely documented. Amazon affiliate links launched 2026-11-16 (secondary list only). | - | - | L |
| Carousel items | API: up to 20 images/videos mixed; reels cannot be in carousels; images cropped to first image's aspect ratio (default 1:1). In-app limit was raised from 10 to 20 in 2024 (not verified officially). | https://developers.facebook.com/documentation/instagram-platform/content-publishing | unknown | M |
| Reels duration - API | 3 s to 15 min, <= 300 MB, 23-60 fps | ig-user/media reference | unknown | M |
| Reels duration - in-app | Conflicting. Max was 90 s until 2025-01 -> 3 min announced by Mosseri 2025-01-21 (Business Today 2025-01-21). A later source reports Instagram Help Center now allows up to 20 min recording/editing, but "Reels over 3 minutes won't be recommended to new audiences"; an Instagram Reels guide dated 2026-09-28 still says 3 s - 3 min. Rule: for reach, keep <= 3 min (this limit is also on creators.instagram.com recommendations page: "3 minutes or less"). Also: Instagram "Features" tests horizontal videos up to 90 min (2026-10-26, test). | https://creatorflow.so/blog/how-long-can-instagram-reels-be/ (src-date 2026-12-10); https://creators.instagram.com/blog/instagram-recommendations-eligibility-tips-creators | 2025-01-21 / 2026-09-28 | M (3 min recommend) / L (20 min) |
| Reels shape | Vertical 9:16, high resolution, no borders; text must not cover most of screen. Reels aspect from API: not documented on the page I read. Reels feed preview 4:5; cover 1080x1920 (grid shows 3:4 crop, 1013x1350). | creators.instagram.com recommendations page; Planoly | 2022-08-30 (updated 2023-04-25) ; Planoly updated 2025-10-31 | M (9:16 official) / L (px values: third party) |
| Feed image (API) | JPEG only, <= 8 MB, aspect ratio between 4:5 and 1.91:1, width 320-1440 px. | ig-user/media reference | unknown | H |
| Feed in-app uploads | 1:1, 4:5, 1.91:1, and portrait up to 4:5. Whether uploads are accepted at 3:4 is NOT confirmed (Planoly suggests uploading 3:4 to avoid grid crop; unofficial). | - | - | L |
| Profile grid | Mosseri announced rectangular grid 2025-01-21 (Business Today); grid tile ratio 3:4 (1013x1350 per Planoly, unofficial). Any post is center-cropped to 3:4 in grid; "Adjust Preview" lets user choose Fit/Fill. => keep the key subject inside the center region; a 4:5 post (0.80) is slightly wider than 3:4 (0.75), so only a small left/right crop (my arithmetic). | Business Today 2025-01-21; planoly.com/blog/guide-to-instagrams-new-vertical-grid.md | 2025-01-21 | M (change) / L (px) |
| Story | video 3-60 s, <= 100 MB; image JPEG <= 8 MB, 9:16 recommended (API). | ig-user/media reference | unknown | M |
| Alt text | image posts, up to 1,000 chars (API, added 2025-03-24) | changelog | 2025-03-24 | H |
| Collaborators | up to 3 | API | unknown | M |
| Reels safe zone | Keep text/logos within the central 4:5 area (1080x1350 of 1080x1920) and away from bottom caption/button area. Third-party (Planoly) only. | Planoly | 2025-10-31 | L |

### Recommendation eligibility (official, Instagram creators blog)
Source A: https://creators.instagram.com/blog/instagram-recommendations-eligibility-tips-creators (published 2022-08-30; Account Status update 2023-04-25; stored copy).
- Reels: <= 3 min; vertical 9:16, high resolution, no borders; text must not cover most of the screen; "Reels with watermarks are not eligible"; blurry/low-quality not eligible; original only (re-uploading others' reels or aggregated content ineligible); capture interest in first 3 s (tip). Conf M-H.
- Public accounts only (Business/Creator are public). Repeated guideline-breaking content or non-compliant profile photo/bio can make the whole account ineligible. Check Account Status. Conf H.
- Sensitive content ineligible for Explore/Feed recommendations (violence, regulated products, sexually suggestive), still shown to followers. Conf H.
Source B: https://creators.instagram.com/blog/recommendations-and-originality (2024-04-30): original content only; visible watermarks ineligible; duplicates -> only the original is recommended and copies get a label; aggregators lose eligibility; also ineligible: health/finance low quality or exaggerated claims, political/social topic content, clickbait/engagement bait, repurposed low-value content, misleading content. Conf M-H.
Source C: https://creators.instagram.com/blog/rewarding-original-creators-on-instagram (stored copy; page text describes an announcement dated 2026-04-30): originality extended from reels to photos and carousels; accounts that primarily post unoriginal content become ineligible for recommendation surfaces (followers still see them); credit-only tweaks (border, watermark, subtitles, caption credit) do not count; eligibility regained when most of recent photos/carousels/reels are original over a rolling 30 days; check Account Status. Corroborated by TechCrunch 2026-04-30 (https://techcrunch.com/2026/04/30/instagram-restricts-reach-of-content-aggregators-in-new-crackdown/) which gives no numeric thresholds and does NOT mention the 30-day window. Conf: M (30-day figure only on the Instagram page copy).
Also (secondary list, keywordseverywhere 2026-12-10, citing Instagram Creators blog): 2026-08-31 unlabeled AI-generated *profiles* lose recommendation eligibility; 2026-12-02 unlabeled realistic AI content loses eligibility, repeats can affect whole profile. Conf L-M (I did not open the Instagram posts). Relevant for a pre-publish "AI label" red line.

---------------------------------------------------------------------------
## C. Ranking signals (official vs not)

| Statement | Surface | Who / where | Date | Conf | Official? |
|---|---|---|---|---|---|
| "The top three signals that matter most for ranking are watch time, likes and sends." Check average watch time, likes per reach, sends per reach. "Likes are slightly more important for connected content, and sends slightly more important for unconnected content." | General (Reels guidance, applies to feed/recs) | Mosseri video, Instagram; reported by Social Media Today https://www.socialmediatoday.com/news/instagram-shares-algorithm-2025/738034/ | 2025-01-22 | H (report quotes him) | Official (relayed) |
| "I would look at sends per reach." Shares per impression is, on average, the most important factor for reach (his words per article); hypothesis that DM sharing is healthier than broadcast resharing. | General/unconnected | Mosseri on Colin & Samir interview; https://www.socialmediatoday.com/news/instagram-chief-shares-insights-into-its-algorithms-creator-monetization/718540/ | 2024-06-10 | M | Official (relayed) |
| Feed ranking: four factors (your activity, info about the post, info about the poster, your history with that person); format preference ("if we notice you prefer photos, we'll show you more photos"); predicted actions incl. time spent, comments, likes, shares, profile visits. "Instagram doesn't have a singular algorithm." | Feed | Mosseri/Instagram explainer reported by https://www.socialmediatoday.com/news/instagram-shares-new-explainer-on-how-its-feed-reels-and-stories-algorithm/651705/ | 2023-05-31 | M | Official (relayed) |
| Feed system card: ~700 candidate posts shortlisted, ~500 scored; predictions include P(swipe through whole carousel), P(like), P(skip), time on post, P(share via DM), P(profile visit time), P(turn on sound); signals include likes, comments, reshares, time spent, carousel swipes/cards viewed, media type, text overlay, informativeness, recommended-or-not, share-sheet sends. Meta says models/signals change frequently. | Feed | https://transparency.meta.com/features/explaining-ranking/ig-feed | update date shown 2026-06-29 | H | Official |
| Reels ranking factors: your activity (liked, saved, reshared, commented, engaged recently), history with poster, info about the reel (audio, visuals), info about poster (follower count, engagement). Watermarked/low-resolution Reels get less reach; muted, bordered, mostly-text Reels are downranked; political Reels reduced. | Reels | Mosseri explainer via SMT (2023-05-31) | 2023-05-31 | M | Official (relayed; downranking list is paraphrase) |
| Explore: only author paraphrase (popularity, past interactions with similar posts, engagement with creator). No direct Mosseri quote retrieved. | Explore | SMT 2023 | 2023-05-31 | L | NOT confirmed official |
| Originality / reposts: only original is recommended; duplicates replaced; aggregators ineligible; extended to photos/carousels 2026-04-30; 75% of US recommendations from original posts (Instagram stat, per page copy). | Recommendations | creators.instagram.com (see B) | 2024-04-30; 2026-04-30 | M-H | Official |
| Reels now rank sequences rather than single reels | Reels | Meta Q3 2026 earnings call (CFO), per keywordseverywhere | 2026-10-21 | L | Official but unverified by me |
| Reposts feed into recommendations (launched) | Feed/Recs | Meta Newsroom per keywordseverywhere | 2025-08-06 | L-M | Official |
| "Your Algorithm" user controls on Reels (2025-12-10) and main Feed (2026-06-10) | Reels/Feed | per keywordseverywhere | - | L-M | Official |

Debunked / unsupported items (per keywordseverywhere, which says it checked): sends worth 3-5x likes (Mosseri only said "slightly more important"); "reels skip rate became a ranking signal in July 2026"; originality = +40-60% distribution; watch-time thresholds (e.g. "3 s hook", "retention %") unsourced; shadowban "updates" (only recommendation-eligibility via Account Status is official); hashtags boost reach (contradicted). Treat as third-party speculation unless a primary link appears.

---------------------------------------------------------------------------
## Open questions / unconfirmed
1. Exact Instagram-Login behavior for `media_product_type`, `caption`, `shares_count`, `saved_count` fields (reference marks several "Facebook Login only"). Needs a live call.
2. Whether CAROUSEL_ALBUM parent supports /insights (and with which metrics); exact error text for unsupported metric x media_product_type.
3. Max `limit` per page and exact paging params for /me/media and /comments on Instagram Login.
4. Rate-limit headers/error codes for Instagram Login; low-impression accounts' effective budget.
5. Whether graph.instagram.com v26.0 is stable for all endpoints above (docs still say v25.0 latest in places).
6. In-app Reels max length (3 vs 20 min) and any official statement on caption "more" truncation (125 chars), clickable-links policy: help.instagram.com was not reachable here.
7. Hashtag cap: whether enforced on comments, whether 5 applies to Stories, and rollout completeness; API doc still says 30.
8. Feed 3:4 upload support and official safe-zone px values.
9. 30-day rolling window for originality: only on the Instagram page copy, not in press coverage.
10. 2026-08-31 / 2026-12-02 AI-label eligibility rules: secondary source only.
11. The Social Media Today / Business Today / TechCrunch pieces are relayed; originals (Threads/Instagram posts) not opened.
12. Page "src-date unknown" entries: the fetch tool served stored copies without a timestamp; re-check before shipping if a field or limit becomes load-bearing.
