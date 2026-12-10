# Instagram 演算法速查卡 (IG Algorithm Quick Card)

Version: 0.1.0 (draft)
研究日期：2026-12-10。完整依據與信心度見 `docs/research/instagram-api-and-rules-2026-12.md`。

重要聲明：以下內容是**待用使用者自己的帳號數據校準的假設**，不是保證。官方沒有公布權重、門檻或倍率；
任何「發送是讚的 N 倍」「前 3 秒留存要 X%」都屬第三方推測，不得寫成事實。

來源層級說明：
- 官方：Meta / Instagram 自己的頁面（開發者文件、creators.instagram.com、transparency.meta.com）。
- 官方說法轉述：Mosseri 或官方帳號的話，經媒體轉述，原文我沒有直接打開。
- 第三方觀察：行銷工具或部落格的經驗值。

---

## 一、各版位的排序訊號

### Reels
- 最重要三項：觀看時間、按讚、傳送（sends）；建議看「平均觀看時間、每觸及按讚數、每觸及傳送數」。
  [官方說法轉述] Mosseri，2025-01-22。https://www.socialmediatoday.com/news/instagram-shares-algorithm-2025/738034/
- 對追蹤者（connected）按讚稍重要；對非追蹤者（unconnected）傳送稍重要。「稍微」是原話，沒有倍率。
  [官方說法轉述] 同上。
- 也看：你最近讚/存/轉發/留言過什麼、你和發文者的關係、Reels 的音訊與畫面、發文者資訊。
  [官方說法轉述] Mosseri 說明文，2023-05-31。https://www.socialmediatoday.com/news/instagram-shares-new-explainer-on-how-its-feed-reels-and-stories-algorithm/651705/
- 有浮水印、低解析度、靜音、帶邊框、幾乎全是文字的 Reels 觸及較差。
  [官方說法轉述] 同上（降權清單為轉述者整理）。
- Reels 改以「一串 Reels」排序而非單支。[第三方觀察] 引自 Meta 2026-Q3 財報電話會議的二手整理，未驗證。
- 「跳出率 reels_skip_rate 變成排序訊號」查無官方說法，不採用。[第三方觀察，已被查核為無依據]

### Feed（動態）
- 四大因素：你的行為、貼文資訊、發文者資訊、你與發文者的互動歷史；偏好的格式會加權（愛看照片就給更多照片）。
  [官方說法轉述] Mosseri，2023-05-31（同上連結）。
- 系統預測：是否滑完整個輪播、按讚、略過、停留時間、私訊分享、看完後逛個人檔案、是否開聲音；
  訊號含輪播滑動數、是否有圖上文字、資訊性（教學/評論）、是否為推薦貼文。
  [官方] https://transparency.meta.com/features/explaining-ranking/ig-feed （頁面更新 2026-06-29；Meta 說模型常變）
- 轉貼（reposts）會進入朋友與追蹤者的動態推薦。[官方說法轉述] 2025-08-06，二手整理。

### Explore（探索）
- 目前沒有找到 Mosseri 對 Explore 的直接引述。流行度、過往互動等說法只出現在轉述者的描述。
  [第三方觀察] 當作低信心假設。
- 推薦資格（見下節）是確定的官方門檻：不符合資格就不會被推到非追蹤者。

### 原創性與轉貼
- 只推薦原創；相同內容只推最早的原創版本，副本被標註並連到原作者。
  [官方] 2024-04-30。https://creators.instagram.com/blog/recommendations-and-originality
- 2026-04-30 起，原創規則由 Reels 擴大到照片與輪播：主要發他人內容的帳號失去推薦資格（追蹤者仍看得到）；
  只加邊框、浮水印、字幕、文字註明出處不算原創。恢復資格看近 30 天（滾動）是否多數為原創。
  [官方] https://creators.instagram.com/blog/rewarding-original-creators-on-instagram
  註：「30 天」只見於該頁面副本，媒體報導（TechCrunch）沒提，信心中等。
- 標籤與 AI：未標示的擬真 AI 內容失去推薦資格（2026-12-02）。[官方說法轉述] 二手整理，未開原文。

### 主題標籤
- 每則 Reels 或貼文的 caption 標籤上限降為 5 個，逐步推出（2025-12-18 由 @creators 在 Threads 宣布）。
  [官方說法轉述] https://www.socialmediatoday.com/news/instagram-implements-new-limits-on-hashtag-use/808309/
- 官方立場是「少而精準」，標籤不是觸及的主要槓桿。

---

## 二、發文前紅線（Pre-publish red lines）

編號 IG-R。硬性＝平台會擋或失去推薦資格；風險＝建議警告，由使用者決定。

| 編號 | 檢查 | 類型 | 來源層級 / 連結 |
|---|---|---|---|
| IG-R1 | Caption 超過 2,200 字元 | 硬性 | [官方] https://developers.facebook.com/docs/instagram-api/reference/ig-user/media |
| IG-R2 | 標籤 > 5 個警告；> 30 個必定失敗 | 風險 / 硬性 | [官方說法轉述] 見上方標籤；API 文件仍寫 30 |
| IG-R3 | @提及 > 20 個 | 硬性 | [官方] 同 IG-R1 |
| IG-R4 | Reels 有他 App 浮水印或可見 logo | 失去推薦資格 | [官方] https://creators.instagram.com/blog/instagram-recommendations-eligibility-tips-creators |
| IG-R5 | Reels 不是 9:16、有黑邊、文字蓋住大半畫面、畫質模糊 | 失去推薦資格 | [官方] 同 IG-R4 |
| IG-R6 | Reels 超過 3 分鐘（App 內可錄更長，但超過 3 分鐘不推給新觀眾） | 風險 | [官方說法轉述] 3 分鐘上限見 IG-R4 連結；20 分鐘錄製上限只見二手來源，信心低 |
| IG-R7 | 轉載他人內容、只加邊框/字幕/浮水印 | 失去推薦資格 | [官方] https://creators.instagram.com/blog/rewarding-original-creators-on-instagram |
| IG-R8 | 標題黨、誘導互動（engagement bait） | 失去推薦資格 | [官方] https://creators.instagram.com/blog/recommendations-and-originality |
| IG-R9 | 敏感類：暴力、受管制商品、性暗示、誇大醫療/金融宣稱、政治/社會議題 | 失去推薦資格 | [官方] 同 IG-R8 與 IG-R4 |
| IG-R10 | 擬真 AI 影像/音訊未標示 | 失去推薦資格 | [官方說法轉述] 2026-12-02，二手整理 |
| IG-R11 | 輪播 > 20 張（API）；含影片的輪播中不可放 Reels | 硬性 | [官方] https://developers.facebook.com/documentation/instagram-platform/content-publishing |
| IG-R12 | 圖片比例超出 4:5 ~ 1.91:1（API 發佈時） | 硬性 | [官方] 同 IG-R1 |

提醒：Caption 內連結不可點（只有個人檔案連結、限時動態連結貼紙、廣告可點）。
[第三方觀察] 這次沒查到官方頁面，信心低；外部連結建議放個人檔案或限時動態。

## 三、版面與排版提示（弱訊號，非紅線）

- 動態牆摺疊：約前 125 字元後出現「…更多」，Reels 可能更少。[第三方觀察] 把主命題放在第一句。
- 個人檔案網格改為直式 3:4（Mosseri 2025-01-21 宣布）。[官方說法轉述] https://www.businesstoday.in/technology/news/story/instagram-head-announces-big-changes-3-minute-reels-and-new-look-for-profile-grid-461527-2025-01-21
  重點主體放在中央；4:5 貼文在網格只會被小幅左右裁切。像素值（1013x1350）與 Reels 安全區（中央 1080x1350）為 [第三方觀察]（Planoly）。
- Reels 封面 1080x1920；發佈後可在「調整預覽」改封面。[第三方觀察]
- 前 3 秒抓住注意力。[官方] 建議而非規則（IG-R4 連結）。

---

## 四、使用方式與限制

- 這些都是假設。先用使用者自己的 Insights（views、reach、saved、shares、total_interactions、ig_reels_avg_watch_time）
  做校準，再決定哪些提醒要升級成硬規則。
- 指標名稱以 2026-12 為準：`plays`、`impressions`、`video_views` 已移除，改用 `views`。細節見研究文件。
- 數字不得寫成保證；沒有官方權重時只說「官方列為重要訊號」。
- 重新查證：本卡有些項目取自轉述頁面；若某條要成為自動阻擋規則，請先回到官方頁面核對。

reason: 日常檢查只需要這張清單，不需要整份研究。
strip_when: 研究文件能依段落檢索載入，或使用者累積足夠自己的 IG 數據而不再需要通用假設。
