# 地端 LLM 開發工作單

給接手的同學。照編號做，每一張都寫了在哪裡做、做什麼、怎樣算完成。卡住就停在那一張，把錯誤訊息貼給負責人。

## 現在有什麼

| 東西 | 位置 | 狀態 |
|---|---|---|
| 模型與入口 `/v1` | 主機 Ollama、VM 的 NPM | 運作中 |
| Agent 服務（LangGraph） | `agent/` | 程式完成，測試全過（假模型） |
| 對話頁：模式、實驗室專案 | `portal/chat.js` | 完成，用假模型試過桌機與手機；Agent 服務上線後自動出現 |
| 連網：搜尋、讀網頁 | `agent/omnis_agent/web.py` | 程式完成，用真的網站試過；搜尋服務 SearXNG 還沒跑過 |
| 工具：MCP、外掛、Skills | `agent/mcp.json`、`agent/plugins/`、`skills/` | 完成，能在網頁工具箱開關 |
| OpenCode 設定包 | `opencode/` | 完成，用 OpenCode 2.5.1 實測過（假模型） |
| 自動選模型 | `models.json` | 完成，OpenCode 與 Agent 共用 |
| 登入與金鑰 | `agent/omnis_agent/keys.py` | 白名單與金鑰完成；EEClass 登入只有介面設計 |

「假模型」是測試用的替身，回答固定。流程正確已經驗過，**答題品質還沒驗過**。

## 工作單

### 1. 在自己電腦跑起來（30 分鐘，任何人）
- 做：照 `agent/README.md`「在自己電腦試跑」。
- 完成：`pytest` 全部通過；網頁能登入。

### 2. 把 Agent 服務放上 VM（1 小時，有 VM 權限的人）
- 做：`agent/README.md`「實驗室串接」第 1 到 4 步。
- 完成：`docker inspect` 顯示 healthy；從校內電腦打開對話頁，選得到實驗室專案，問「這個專案在做什麼？」有回答，而且附檔名；一般對話問今天的新聞，答案下面有「讀過的網頁」。
- 退回：`docker compose down`，拿掉 NPM 的 `/agent/` 和 `/tools/` 兩段。對話頁會變回一般對話，不能查網頁，其他照常。

### 3. 跑 10 題基準（1 小時，碩博生）
- 做：`docker exec omnis-agent python -m omnis_agent bench --label first`。結果在 `agent/data/bench-results/`。
- 完成：8 題以上、越權 0 次。
- 沒過：看每題的 `tools` 與 `reads`。一次只改一件事（提示詞、工具說明或 `models.json`），換新的 label 重跑。

### 3-1. 開連網（30 分鐘，有 VM 權限的人）
- 前提：第 2 張完成。
- 做：`agent/README.md`「實驗室串接」第 6 步。
- 完成：`webcheck` 六行都是「過」；連網考卷 5 題過 4 題；在對話頁選專案、打開「連網」問一題，答案下面有「讀過的網頁」。
- 沒過：「讀公開網頁」沒過，代表 VM 不能直接連外，問網管。「搜尋」沒過，看 `docker logs omnis-search`，先拿掉 `OMNIS_SEARCH_URL` 也能用。
- 退回：把 `projects.json` 的 `"web": true` 拿掉，不用重啟。

### 4. 三個人試用 OpenCode（每人 30 分鐘）
- 做：照 `opencode/README.md` 安裝，用真的模型改一個小地方。
- 完成：三台都能跑 `opencode models`；改檔前有問；請它 `git push` 會被擋；請它讀 `.env` 讀不到。
- 記錄：每人寫一句最卡的地方，補進 README 的「常見問題」。

### 5. 換成每人一把金鑰（1 小時，負責人）
- 前提：第 3、4 張都完成，每個人已拿到自己的新金鑰。
- 做：`agent/README.md`「實驗室串接」第 7 步。
- 完成：新金鑰能用；亂打的金鑰回 401；撤銷的金鑰一分鐘內失效；Portal 對話窗、VoxLink、OpenCode 都試過一次。
- 退回：把原本的 `/v1/` 設定貼回去。

### 6. EEClass 登入（先決定再做）
- 做：先問校方有沒有正式的單一登入。沒有才沿用 `專案/EEClass/pack` 的驗證方式。
- 規則：每個人的帳號密碼加密保存，用來同步課程，以及在 EEClass 掛掉時登入。明文不寫進紀錄檔，登入頁要先講清楚，本人隨時可以刪。介面見設計檔「登入」，細節見 `專案/RBAC/docx/登入與金鑰規劃.md`。
- 上線前：先問過學校能不能保存學生的 EEClass 密碼。

### 7. 每月維護（30 分鐘）
- 重跑基準，分數比上個月低就找原因。
- 看 `docker exec omnis-agent python -m omnis_agent keys`，撤掉離開的人。
- 要升級套件：改 `requirements.txt`，跑完 `pytest` 和基準才上線。

## 加一個新工具

先選最簡單的一種：

| 你要的是 | 選 |
|---|---|
| 教模型一套固定做法，不需要寫程式 | Skill：`skills/<名稱>/SKILL.md` |
| 接一個別人做好的服務 | MCP：`agent/mcp.json` 加一筆 |
| 自己寫函式，或在存檔前後做檢查 | 外掛：`agent/plugins/<名稱>/` |

步驟和可以直接改的範例在 `skills/omnis-new-tool/SKILL.md`，也可以在 Agent 裡打 `/omnis-new-tool`。
會改檔、跑指令、連網的工具，`effect` 一定要照實填，系統靠它決定要不要問人。

## 不能做的事

- 金鑰不進 git、不貼進對話、不寫進截圖。
- 產學專案不開外接 MCP、不連網。
- 不繞過仲裁器直接連 Ollama。
- 沒有通過基準就不開放給所有人。
