# OpenCode 設定包

在自己的電腦用實驗室的地端模型寫程式。對應 OpenCode **2.5.1**（套件 `@opencode/cli`）。
舊的 `opencode-ai` 1.x 讀不懂這份設定，不要裝那個。

## 安裝

```powershell
npm install -g @opencode/cli@2.5.1
cd 專案\LOCALLLM\opencode
.\install.ps1 -SetKey
```

金鑰存在你自己帳號的環境變數 `OMNIS_LLM_API_KEY`，不寫進檔案。關掉終端機重開，再到專案資料夾：

```powershell
opencode models      # 要看到 omnis/auto 和 huihui_ai/gpt-oss-abliterated:20b
opencode             # 開始用
```

原本就有 OpenCode 設定的話，腳本會停下來。加 `-Force` 會先備份再換；`-Uninstall` 會還原。

## 裡面有什麼

| 東西 | 做什麼 |
|---|---|
| `omnis/auto` | 看你的問題自動選模型：平常用 gpt-oss 20B abliterated，要推理就想久一點，有圖換 Gemma。也可以手動選 |
| `omnis-guard` 外掛 | 執行自動選模型；擋掉用指令讀金鑰檔；貼上的金鑰會先遮掉 |
| 權限 | 讀檔可以，改檔和指令先問你；`git push` 一律擋；`.env`、`_private`、金鑰檔讀不到 |
| `ask`、`review` | 只讀的 Agent，沒有改檔工具 |
| `/問`、`/交接` | 常用指令 |
| Skills | `omnis-commit`、`omnis-notes`、`omnis-gpu`、`omnis-new-tool`，加上採用過的開源 Skill（中、高風險每次先問） |
| `templates/` | 產學專案用的設定，複製到專案根目錄 |

## 接上實驗室工具（MCP）

Agent 服務上線、而且 `/v1` 也改用新金鑰之後，打開 `~/.config/opencode/opencode.jsonc`，
把 `mcp.servers.omnis` 的 `"disabled": true` 改成 `false`。會多出 `omnis_list_apps`、`omnis_search_docs` 等五個只讀工具。

## 常見問題

| 狀況 | 處理 |
|---|---|
| `opencode mcp list` 顯示 needs authentication | 背景服務還拿著舊金鑰。執行 `opencode service stop`，再開一次 |
| 第一次 `mcp list` 說沒有設定 | 背景服務剛啟動，等幾秒再打一次 |
| port 28894 被佔用 | `opencode service set port 28931` |
| 顯示 `retrying: error parsing tool call` | gpt-oss 把工具參數寫壞了，OpenCode 會自己重試。一直失敗就換 `gpt-oss:20b` 或 `qwen3:14b`，並告訴負責人 |
| 第一次問要等一陣子 | 對話頁預設是另一個模型，顯卡一次只放一個，要等它換 |
| 顯示顯卡忙 | 有人在轉錄或生圖，會自動排隊 |
| V2 permissions are not supported | 裝到 1.x 了，改裝 `@opencode/cli` |
| 回答突然忘記前面 | 上下文只有 16K。開新對話，或先打 `/compact` 壓縮 |

## 已驗證

2026-12-16 用 OpenCode 2.5.1 加假模型實測：自動選模型三種情況、`.env` 與 `_private` 讀不到、`git push` 被擋、改檔會先問、
Skill 載入、MCP 呼叫、安裝／備份／還原。
2026-12-21 加測：預設改成 gpt-oss（思考等級 `low`、深思 `medium`）、工具參數寫壞時自動重試、改檔用的是「原文字換新文字」、開源 Skill 依風險先問。
**還沒接過真的模型。**
