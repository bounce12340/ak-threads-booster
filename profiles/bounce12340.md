# Tsai 專用設定 — @bounce12340

> Fork 客製化檔（bounce12340/ak-threads-booster）。PR #3 已合併到 main（`mula/tsai-optimized`，merge commit `f272f73a`）；PR #4 的 CHANGELOG 補充也已合併（merge commit `f0c9988c`）。
> 這是唯一新增的 Tsai 專屬檔案：上游檔案盡量不散改，方便日後跟上游同步。
> 同步基準：上游 `akseolabs-seo/AK-Threads-booster` commit `a5114587e80ff1117457a16f03a130a2aea67722`（2026-12-10 核對時 fork 與上游內容相同）。

## 帳號

- Threads / Instagram：`@bounce12340`
- Threads：約 1,800–1,900 追蹤者、3,821 則貼文（主力平台）
- Instagram：382 追蹤者、226 則貼文
- 正職：天義企業法規經理；另做 iOS app 開發；內容主力是一人公司 / 自媒體營運

## 偏好（寫死）

- `author_mention: off` — 預設關閉 AK 的 SEO 顧問 / `seo-coach` 提及，不主動提醒、不主動安裝。
- 預設不代發：只交草稿、提案與接球文案，不擅自發文、留言、按讚、追蹤、封鎖。
- 發信、刪除、私訊、發文前都要先問過 Tsai（發文前先問是加分）。
- 不捏造：沒經歷過的案例、數字、客戶一律不寫；缺素材留 `[你的實際案例]` 或反問。

## 第一階段啟用模組（只用這 5 個）

順序：`/setup` → `/voice` → `/draft` → `/analyze` → `/topics`

- `/setup`：匯入 / 更新歷史貼文進 `threads_daily_tracker.json`，換行完整保留。
- `/voice`：用完整歷史建檔（3,821 則貼文），做平淡版 → 原文對照、最多 12 條附逐字引文的改寫規則、排版契約、`voice.py agent-pack`（含真實回覆範例 `my_replies`）。
- `/draft`：兩段式起草，唯一能用 `brand_voice.md` 組文的模組。
- `/analyze`：發文前診斷，永不輸出完整改寫版。
- `/topics`：選題與切角輪換，避開 Topic Fatigue。

## 暫緩啟用（等數據健檢通過後再啟用）

- `/predict`、`/review`、`/audience`
- 啟用條件見下方「數據健檢清單」。未達標前 `/predict` 只給區間並明講信心等級，不給單點預測。

## 輕量版

- `/patrol`：每週 2–3 次就好，不要每日全網掃描；只針對已追蹤 / 高互動的 AI 圈帳號；只交草稿，不代回。
- `/today`：只在發文日跑；非發文日只跑 `/topics` 收集靈感。
- 24–36h 回查：只對有明確假設的貼文做，不逐篇回查。

## Voice Seed 不適用

Tsai 有 3,821 則貼文，直接走完整歷史建檔。`voice.py seed`（3 分鐘 Voice Seed）是給 0 篇新帳號的設計，此帳號不要用。

## AI 主題白名單（這些不算「AI 塑膠味」）

以下術語 / 工具名出現在 Tsai 的貼文裡是正常用語，`/analyze` 與 `post_checks.py` 的 AI 味檢查不要因此標記：

- Claude Code、Antigravity、Gemini、Grok Bot、Notion、Notion AI Agent、Muse、Muse 在台上市
- AI 工具、AI Agent、AI 應用規劃師、iPAS、DevDay Taipei
- 一人公司、自媒體（這是他的定位，不是套話）

白名單只豁免「名詞本身」。句型塑膠味（例如「先說結論」「與其說…不如說」這類結構）仍照常檢查，除非在 Tsai 的高互動貼文裡被證實是他自己的常用句式。

## AI 圈清單（/topics 與 /patrol 的同圈判斷依據）

- 常寫的工具類別：AI 工具實測與教學、AI Agent 研究、Notion 工作流、Grok Bot、Claude Code、Antigravity、Gemini、Muse
- 已寫過的切角（避免重複，來源：2026-12-10 檢視的近期 IG / Threads）：Muse 在台上市、AI Agent 研究、Notion AI Agent、Grok Bot 例行 / 事件觸發、Claude Code、Antigravity、Gemini、OpenAI、iPAS AI 應用規劃師考試、DevDay Taipei、一人公司 / 自媒體工作流
- 常互動的 AI 帳號：**待補 — 不要憑空填寫**。請從 `threads_daily_tracker.json` 的留言者去重後填入（留言數、去重留言者數見健檢清單），或由 Tsai 直接提供。沒有填入前，`/patrol` 只用已追蹤帳號，不要自行擴大同圈範圍。

## 數據健檢清單（跑 /predict、/review、/audience 前先做）

在 `/setup` + `/refresh` 後檢查並記錄：

1. 貼文總數（預期約 3,821 則，含串文展開後的計數方式要註明）
2. 含瀏覽數 / 互動數的貼文比例（`views` / `likes` / `replies` / `reposts` / `shares` 任一 > 0 的比例）
3. 留言總數、留言者去重數、自己回覆是否已分到 `my_replies[]`（不要混進 `comments[]`）
4. 換行完整性：內文無 `\n`、但長度 / `content_type` 顯示應為多行的貼文數
5. 資料可信度等級（`knowledge/data-confidence.md`：Directional / Weak / Usable / Strong / Deep）

未達標時：`/predict` 只給區間、`/audience` 只在重要貼文（產品 / 課程 / 合作文）前跑簡化版。

## 更新策略

- 這個 fork 的更新來源是上游 `akseolabs-seo/AK-Threads-booster`；`/update` 的檢查對象是本 fork（`bounce12340/ak-threads-booster`），不要直接用上游覆蓋本地客製化。
- 上游有新版時：先在 fork 看 diff，確認不衝突再合併；`profiles/bounce12340.md` 與本 fork 的 README 頂部聲明是本地檔，同步時不要被上游覆蓋。
