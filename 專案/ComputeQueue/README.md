# 算力排程與任務佇列（SYSTEM-03）

統一調度各應用的 GPU 顯存資源。

本應用直接在 LabPortal_OMNIS 內開發，程式、文件、設計都放在這個資料夾。
之後若改到獨立專案資料夾，把這份 README 換成 `捷徑.md`，並寫明新位置。

## 文件
- `docx/GPU使用規則.md`：所有專案用 GPU、LLM、下載模型都要照的規則（現行）

## 狀態
- 對帳表：`portal/apps.js` 的 `SYSTEM-03`
- 目前：開發中，顯卡仲裁器在 `專案/LOCALLLM/host/`
