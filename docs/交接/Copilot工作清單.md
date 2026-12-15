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

## 3. LangChain 唯讀 agent：把 M1 基準提高到 8/10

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

`專案/LOCALLLM/opencode.jsonc.example` 用了 `providers`（陣列式 `permissions`）等寫法，**還沒有用真的 OpenCode 驗證過**，可能跟目前版本的設定格式不合。

- 依 OpenCode 官方文件（opencode.ai/docs/config、providers、permissions）核對，必要時改成官方格式（例如 `provider`、`permission`、`{env:OMNIS_LLM_API_KEY}`）。
- 安裝 OpenCode 前先問負責人；套件只用官方發布的版本。
- 驗收：`opencode` 能讀這份設定、列出 `omnis/qwen3:14b` 模型；權限規則（寫檔 ask、讀 `.env` deny、`git push` deny）實測符合；結果寫回規劃文件第 6 節 M0。
