# 地端 LLM 模型（TOOL-01）

自架大型語言模型，帶 OpenAI 相容 API 與 Agent 功能，介面用 OpenCode 與自己的 `/agent/` 網頁。

本應用直接在 LabPortal_OMNIS 內開發，程式、設定、文件都放在這個資料夾。

## 從哪裡開始
- 要接手開發或上線：`docx/LLM開發工作單.md`，一張一張照做。
- 要在自己電腦用：`opencode/README.md`。
- 要把 Agent 放上 VM：`agent/README.md` 的「實驗室串接」。

## 程式
- `agent/`：Agent 服務（網頁、API、MCP、金鑰）。
- `opencode/`：OpenCode 設定包與安裝腳本。
- `skills/`：Agent 與 OpenCode 共用的 Skills。
- `models.json`：自動選模型的規則。
- `host/`：主機上的仲裁器。`deploy/vm/`：VM 的設定副本。

## 文件（docx/）
- `LangChain與OpenCode架構規劃.md`：Agent 層規劃（OpenCode 設定與規範、LangGraph Agent 骨架、工具合約、權限分級 R0–R4、里程碑 M0–M6、成長路徑 A→D、介面合約）。
- `Pulse介面實作說明.md`：原 Pulse 前台的說明；2026-12-17 已併入 Portal 的 OMNIS 對話（`portal/chat.js`）。
- `部署架構.md`：**現行方案**（2026-12-14）。模型跑在主機的 Windows Ollama，入口走 VM 的 NPM。

## 狀態
- 對帳表：`portal/apps.js` 的 `TOOL-01`
- 目前：模型與 `/v1` 運作中；Agent 服務與 OpenCode 設定包程式完成，等上 VM
