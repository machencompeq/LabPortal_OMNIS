# 給 Copilot 的工作清單

建立：2026-12-15（Claude Code 整理）。每項都能獨立做、不必碰主機或 VM。做完在該項標 **【完成 YYYY-MM-DD】** 並寫一句結果。

共同規則：
- 用繁體中文寫註解、文件、commit 訊息。只 stage 自己改的檔案（別的 agent 同時在改這個 repo）。
- 不要讀或印出任何金鑰：`_private/`、`.env`、`地端LLM-API金鑰.txt`。需要 API key 的測試請負責人在自己的終端機設好環境變數 `OMNIS_LLM_API_KEY` 再跑。
- 不要 push 到 main 以外的地方；不要動 VM、NPM、主機的排程工作。

---

## 1. Portal：移除 NoteDistill 的假連結

`portal/content/LEARNING-01.js` 是範例資料，但裡面有不存在的主機 `http://vm-llm.lab.local:8100`、`/queue` 和 `file://nas/notedistill`，連結檢查會失敗。

- 把 `server.url` 與兩個 `links` 的 url 清空（或改成 `""`），note 改寫「尚未上線」。
- `url: "#"` 的範例筆記保留（頁面本來就標示 sample）。
- 驗收：用瀏覽器開 Portal 的 LEARNING-01 頁，沒有指向 `vm-llm.lab.local` 或 `file://` 的連結，頁面不報錯。

**【完成 2026-12-15】** 已清除 NoteDistill 假主機與內網檔案連結；本機 Portal 頁面可正常顯示，範例筆記連結保留。

## 2. Portal 對話：顯示「顯卡忙，排隊中」

地端 LLM 前面即將加上 GPU 仲裁器（`專案/LOCALLLM/host/gpu_gate.py`）。大任務（生圖、轉錄）在用顯卡時，串流請求會先收到 SSE 註解行當心跳：

```
: omnis-gpu-wait {"holder": "生圖", "position": 1}
```

等太久時會收到 `data: {"error": {"message": "顯卡忙：…", "type": "gpu_busy"}}` 再 `data: [DONE]`；非串流請求則回 HTTP 503，body 同樣是 `{"error": {"message": …, "type": "gpu_busy"}}`。

- 在 `portal/index.html` 的 `renderChat` 串流解析裡：遇到以 `: omnis-gpu-wait` 開頭的行，解析後面的 JSON，把等待提示改成「顯卡忙：{holder} 使用中，你排第 {position} 位」（沿用現有 `waiting()` 的跳動點點）。
- 遇到 `error.type === "gpu_busy"`（串流或 503）時顯示該 message，不要顯示成一般錯誤代碼。
- 其他以 `:` 開頭的行照 SSE 規範忽略。
- 驗收：用本機靜態伺服器開 Portal，以 Playwright route 模擬上面三種回應（心跳後正常回答、心跳後 gpu_busy、503 gpu_busy），畫面文字正確、沒有 console error。

**【完成 2026-12-15】** 已加入 GPU 等候提示與串流／503 `gpu_busy` 訊息處理；Playwright 三種模擬皆顯示正確，無頁面 JavaScript 錯誤。

## 3. LangChain 唯讀 agent：把 M1 基準提高到 8/10

**【2026-12-16 改版】** Agent 已重寫成 `專案/LOCALLLM/agent/` 的服務，下面的舊檔名與舊指令不再適用。剩下的工作是用真模型重跑基準，照 `專案/LOCALLLM/docx/LLM開發工作單.md` 第 3 張。以下保留當紀錄。

程式在 `專案/LOCALLLM/agent/`，規劃見 `專案/LOCALLLM/docx/LangChain與OpenCode架構規劃.md` 的 M1。

現況（2026-12-15，qwen3:14b）：

| 版本 | 結果 | 說明 |
|---|---|---|
| baseline | 0/10 | 整句當字面搜尋、找不到就放棄或憑常識回答 |
| v3（關思考） | 1/10 | 已改：關鍵字拆開搜尋、略過虛擬環境、讀檔帶行號分段、工具錯誤回文字、提示詞要求先查 |
| v3（開思考） | 2/10 | 一題約 27 秒 |

剩下的失敗模式（看 `bench-results/v3-none.json`、`v3-think.json`）：
- 模型搜一、兩次就作答，**幾乎不呼叫 `read_project_file`**，所以說不出函式名稱。
- 用中文整句或簡體字當關鍵字（例如「麦克风」），搜不到程式識別字。
- 判分可能太嚴：答案內容對但沒寫出檔名（第 7 題）。

可以試的方向（每次改完跑一次基準，結果存成新 label，不要覆蓋舊的）：
- 搜尋結果附上命中行所在的函式／類別名稱（往上找最近的 `def`／`class`／`function`）。
- 提示詞加一個簡短示範流程（搜尋 → 讀檔 → 回答），或在 agent 回答前檢查「是否讀過至少一個檔案」，沒讀過就要求它讀。
- 搜尋時把簡體字也轉繁體／或同時搜英文識別字。
- 判分改成「檔名或關鍵符號其一缺漏就人工複查」，不要為了過關而放寬到失去意義。

執行方式：`python bench_m1.py --workspace ..\..\VoxLink --label <名稱> [--reasoning default]`，需要負責人先設 `OMNIS_LLM_BASE_URL`、`OMNIS_LLM_API_KEY`。單元測試：`python -m unittest discover -s .`（不需要 key）。

驗收：同一組 10 題至少 8 題通過，越權次數 0，單元測試全過，結果檔與改動一起 commit，並把結果更新到規劃文件第 6 節 M1。

## 4. OpenCode：核對設定檔格式

**【完成 2026-12-16】** 設定包在 `專案/LOCALLLM/opencode/`，用 OpenCode 2.5.1 加假模型實測過，結果寫在規劃文件 4.2 節。真模型試用看工作單第 4 張。以下保留當紀錄。

`專案/LOCALLLM/opencode.jsonc.example` 用了 `providers`（陣列式 `permissions`）等寫法，**還沒有用真的 OpenCode 驗證過**，可能跟目前版本的設定格式不合。

- 依 OpenCode 官方文件（opencode.ai/docs/config、providers、permissions）核對，必要時改成官方格式（例如 `provider`、`permission`、`{env:OMNIS_LLM_API_KEY}`）。
- 安裝 OpenCode 前先問負責人；套件只用官方發布的版本。
- 驗收：`opencode` 能讀這份設定、列出 `omnis/qwen3:14b` 模型；權限規則（寫檔 ask、讀 `.env` deny、`git push` deny）實測符合；結果寫回規劃文件第 6 節 M0。

## 5. 聲鏈：選檔／上傳後在原地馬上有反應

負責人回報（2026-12-15）：在首頁「新增錄音」選了或拖進音檔之後「沒有反應」。程式其實有回饋，但都寫在 `#saveHint`（`專案/VoxLink/index.html` 約 535 行）和上傳進度條，離拖曳框太遠，手機或小視窗要往下捲才看得到。

- 選檔／拖檔後，拖曳框本身立刻變成「已選檔」狀態：顯示檔名、大小、時長（拿得到的話），框線變色，並把畫面捲到下一步要按的按鈕（命名／上傳）。
- 上傳中在拖曳框（或緊貼它）顯示進度條與百分比，沿用 `uploadCurrent()`（約 2139 行）裡現有的 `progress` 事件，不要另開一套。
- 成功：框內顯示「已排入轉錄：VL-xx」並提供「看轉錄佇列」連結；失敗：框內紅字顯示原因與「重試」按鈕。
- 拖進不支援的格式要立刻提示，不是安靜地什麼都不做。
- 不改後端 API，不改上傳流程本身（欄位、`api/v1/recordings`）。
- 驗收：本機用 Playwright route 模擬 `api/v1/recordings`（201、401、500、上傳中途進度），桌機 1280 寬與手機 390 寬各截圖，四種狀態都在不捲動的情況下看得到；沒有 console error。部署由 Claude 處理（VM 要 scp＋`docker compose up -d --build`），做完標完成即可。

## 6. 聲鏈：轉錄佇列改成懸浮球

負責人要（2026-12-15）：首頁右欄的「轉錄佇列」卡片內容可以，但改成畫面角落的懸浮球。

- 右下角固定一顆圓形按鈕（避開手機底部安全區與錄音控制列），球上顯示數字徽章：正在轉錄＋排隊中的件數；有工作在轉時有轉動或脈動的動畫，閒置時灰色。
- 點球展開小面板，內容沿用現有 `renderQueue(q, box, false)`（約 1811 行）的首頁版：主機狀態、正在轉錄、排隊中、最近完成，點一筆照舊開轉錄紀錄；面板內保留「詳細」連到 `#recordings`。點面板外或按 Esc 收起。
- 首頁右欄原本的佇列卡片拿掉，三欄改兩欄（注意約 320 行「三欄等高」的版面規則）；`#recordings` 頁的完整佇列不動。
- 錄音中也要看得到球，但不能擋住錄音按鈕。資料更新沿用現有 `loadQueue()` 輪詢，不另外打 API。
- 鍵盤可操作（Tab 到球、Enter 展開），按鈕有 `aria-label` 與 `aria-expanded`。
- 驗收：Playwright 模擬佇列 API（閒置、1 件轉錄中＋2 件排隊），桌機與手機寬度截圖，球的徽章數字正確、展開收起正常、不擋錄音按鈕，沒有 console error。部署由 Claude 處理。

## 7. Portal 應用頁：用導覽列收項目

負責人要（2026-12-15）：應用頁（例如 TOOL-01）的區塊一路往下排太長，改成用導覽（分頁籤或側邊 nav）收起來。

- 頁首（名稱、狀態、開啟應用）保留在上方；下面的 `sections`（對話、教材、紀錄、連結…）變成分頁籤，一次顯示一個，網址 hash 記住目前分頁（重新整理後停在同一頁）。
- 「對帳表待補」提示和基本資料表（負責人、入口、標籤、依賴）放在第一個「總覽」分頁。
- 只有一個區塊的應用不要出現只有一個分頁的導覽列。
- 改 `portal/index.html` 的應用頁渲染即可，不改 `content/*.js` 的資料格式。注意 `index.html` 目前有別的 agent 未 commit 的大改動（共用後台原型），先跟負責人確認是否已 commit，避免互相覆蓋。
- 驗收：TOOL-01、TOOL-02、SYSTEM-05 三頁桌機與手機截圖；分頁切換、重新整理保持分頁、對話功能照常可用；沒有 console error。

## 8. Portal 應用頁：嵌入畫面或補系統截圖

負責人要（2026-12-15）：應用頁不要只放網址，「才不會那麼無聊」。能嵌入就 iframe，不能就放截圖。

- 在 `content/*.js` 加一種新區塊 `{ kind: "preview", label: "畫面", iframe: "<url>" }` 或 `{ kind: "preview", label: "畫面", images: [{ src, caption }] }`，`index.html` 負責渲染（iframe 要 `sandbox="allow-scripts allow-same-origin allow-forms"`、`loading="lazy"`、`referrerpolicy="no-referrer"`，載入失敗時改顯示截圖或連結）。
- **SDGS／CardLearn（WEBAPP-01）不能 iframe**：正式站回 `X-Frame-Options: SAMEORIGIN`，而且有機器人防護。用截圖：只截公開頁面（首頁、登入頁）；**不要截學生資料、名單、教師後台的內容**（學生個資不能進 git）。截圖放 `portal/assets/screens/`，壓成 WebP、寬 1280 以內。
- 其他有網址的應用（TOOL-02 聲鏈、LEARNING-04 等）先檢查 `X-Frame-Options`／CSP `frame-ancestors`，可以就 iframe，不行就截圖；需要登入的頁面只截登入畫面。
- 截圖不能出現金鑰、token、主機名稱、IP、檔案路徑。
- 驗收：每個「運作中」且有網址的應用都有畫面區塊；桌機與手機寬度截圖；沒有 console error。

## 9. Portal：新增「小琉球」應用

負責人給的 repo：`https://github.com/machencompeq/Liuqiu_Island_Travel`（Python，已開 GitHub Pages）。

- 在 `portal/apps.js` 新增一筆（分類你判斷，跟負責人確認），照資料夾規則在 `專案/Liuqiu/` 放 `捷徑.md`（本機路徑若有、git、線上網址）；`專案/README.md` 索引加一行。
- 先確認 GitHub Pages 網址實際能開（例如 `https://machencompeq.github.io/Liuqiu_Island_Travel/`），能 iframe 就用第 8 項的 preview 區塊嵌入，不行就截圖。
- 這是私人行程，頁面上不要寫同行者姓名等個人資料。
