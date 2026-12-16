# Pulse 介面實作說明（2026-12-16）

設計來源：`designs/pulse-llm-ui/`（規格 .md 與可點擊原型）。網頁在 `portal/pulse/`，跟 Portal 一樣是靜態檔，不用編譯。

- 正式畫面：`/pulse/`
- 示範模式：`/pulse/?demo=1`，內容照設計稿，全部是假資料，不連線、不存檔，給設計對照用

| 檔案 | 內容 |
|---|---|
| `index.html`、`pulse.css` | 頁面骨架、規格第 7 節的色彩與尺寸 |
| `lib.js` | 純函式：Markdown、長度估計、串流解析、把各服務的 API 整理成規格第 5 節的欄位 |
| `app.js` | 頁面、路由、對話串流、通知 |
| `demo.js` | 示範模式的資料 |

## 資料從哪裡來

原則：有真資料才顯示數字；看不到的寫「—」或「尚未接上」，不補 0、不寫正常。

| 畫面 | 來源 |
|---|---|
| 對話、排隊位置 | `/v1/chat/completions` 串流；排隊位置來自 GPU 仲裁器的 `: omnis-gpu-wait` 註解 |
| 模型清單 | `/v1/models`；「剛用過」是這個分頁自己記的，不是主機回報 |
| 生圖佇列 | `/v1/images/status` |
| 轉錄佇列、逐字稿 | `/voxlink/api/v1/`（health、queue、recordings），要先登入 VoxLink |
| 沒有健康檢查的 App | `portal/apps.js` 的登錄狀態，只標「未監測」或「規劃中」 |
| 對話紀錄 | 瀏覽器 IndexedDB `pulse`；API 金鑰跟 Portal 對話共用 `omnis.chat.TOOL-01.key` |

## 還缺的後端

網頁開啟時會先問 `/api/status/summary`，有回 JSON 就整個改用彙整 API，不用改前端。四個端點的外層格式是這次定的，欄位照規格第 5 節：

| 端點 | 回傳 |
|---|---|
| `GET /api/status/summary` | `{ "services": [Service], "headline": { "tone": "ok\|slow\|down", "short", "title", "sub" } }`，`headline` 可省略 |
| `GET /api/queues` | `{ "lanes": [Lane] }`，每條 Lane 多一個 `jobs: [Job]` |
| `GET /api/schedule` | `{ "events": [ScheduleEvent] }`，時間用 ISO 8601 |
| `GET /api/me/jobs` | `{ "jobs": [Job] }`，不含對話（對話由瀏覽器自己記）；完成時間放 `at` |

其他還沒接：課程筆記、Google Drive、GitHub、Notion、網路搜尋、外掛開關、MCP 伺服器、存到知識庫、PDF／PPT 解析、Open Code 網頁執行（目前給可以貼上的指令，還沒跟地端模型完整實測）、跨 App 推播（目前每 20 秒查一次，只在 Pulse 裡跳通知）。

## 跟設計稿不同的地方

- 「排隊中」卡片改叫「進行中」，因為數字包含正在處理的。
- 正式畫面多了：API 金鑰、全部對話、改名、刪除、生圖佇列。
- 開著的分頁關掉，正在等的對話會中斷，所以排隊卡會提醒不要關。
- 模型一次約讀 1.6 萬字詞，過長的逐字稿只帶前面一段，並標出帶了幾成。

## 測試

`node --test 專案/LOCALLLM/pulse-tests/`
