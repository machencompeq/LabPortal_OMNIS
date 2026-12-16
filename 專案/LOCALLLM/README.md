# 地端 LLM 模型（TOOL-01）

自架大型語言模型，帶 OpenAI 相容 API 與 Agent 功能，介面用 OpenCode／Open WebUI。

本應用直接在 LabPortal_OMNIS 內開發，程式、設定、文件都放在這個資料夾。

## 文件（docx/）
- `Pulse介面實作說明.md`：使用者前台 `portal/pulse/` 的位置、資料來源、還缺哪些後端與測試方式。
- `部署架構.md`：**現行方案**（2026-12-14）。模型跑在主機的 Windows Ollama，入口走 VM 的 NPM。
- `地端LLM建置計畫.md`：較早的 Ubuntu 實機方案，分階段的步驟與驗收可參考。
- `地端LLM架構規劃.md`：BMAD 規劃（需求、PRD、Epics）。

## 狀態
- 對帳表：`portal/apps.js` 的 `TOOL-01`
- 目前：規劃中
