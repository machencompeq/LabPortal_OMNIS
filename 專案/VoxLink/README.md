# VoxLink（聲鏈）（TOOL-02）

錄音轉成逐字稿。

本應用直接在 LabPortal_OMNIS 內開發，程式、文件、設計都放在這個資料夾。
之後若改到獨立專案資料夾，把這份 README 換成 `捷徑.md`，並寫明新位置。

## 狀態
- 對帳表：`portal/apps.js` 的 `TOOL-02`
- 目前：離線轉錄 MVP 已實作、本機測過，**尚未部署**。

## 組成

| 部分 | 跑在哪 | 檔案 |
|---|---|---|
| 網頁 | 由 API 提供（`/`） | `index.html`。直接用瀏覽器開檔案時是離線模式：只命名、下載，不轉錄 |
| API | VM `140.115.82.165`（容器） | `voxlink/api.py`、`Dockerfile`、`requirements-server.txt` |
| ASR Worker | GPU 主機 `DESKTOP-UM87FMH`（Windows 原生） | `voxlink/worker.py`、`voxlink/asr.py`、`voxlink/gpu.py`、`requirements-worker.txt` |
| 顯存量測 | GPU 主機 | `tools/measure_asr.py` |

流程：網頁上傳音檔 → API 存檔、比對課表、排隊 → Worker 主動來領工作（主機連 VM，VM 不必連進主機）→ 轉錄、轉繁體 → 回傳逐字稿 → 課程已確認就交給 NoteDistill。

## 已做

- 上傳音檔（大小上限 `VOXLINK_MAX_UPLOAD_MB`，預設 1024 MB）、轉錄佇列、失敗重試（最多 3 次）、Worker 斷線後租約到期自動放回佇列。
- 匯入 `.ics` 課表（存在伺服器，每人一份快照），依錄音時間比對課程與週次；多堂重疊或沒命中時，網頁要求確認課程。
- 檔名：`2026-12-14_115-1_機器學習_第14週_注意力機制.wav`；沒課程時 `2026-12-14_未匹配課程_錄音.wav`。
- 逐字稿下載 MD、SRT、VTT、TXT；修訂逐字稿會產生新版本（API：`PUT /api/v1/recordings/{id}/transcript`，網頁上還沒有編輯器）。
- 交給 NoteDistill：「送去蒸餾」預設開；由 NoteDistill 拉 `GET /api/v1/handoff/notedistill?since=`。規則見 [docx/架構規劃.md](docx/架構規劃.md#交給-notedistilllearning-01的輸出)。
- 三把金鑰分開：管理者（網頁，登入後用 HttpOnly cookie）、Worker、NoteDistill（只讀）。
- GPU 與地端 LLM 共用：預設 `llm-first`，LLM 載入中 ASR 就走 CPU，用完 GPU 立刻釋放。算法見 [docx/顯存估算.md](docx/顯存估算.md)。

## 還沒做

- 即時串流轉錄（WebSocket、partial 文字）。這會讓 ASR 在上課時一直佔著 GPU，與「部署最好的 LLM」衝突，見顯存估算。
- 可續傳上傳、EEClass 授權匯入（現在只吃 `.ics`）、訪客模式、多使用者、網頁上的逐字稿編輯器。
- 資料庫目前是 SQLite（`data/voxlink.db`）；要換 PostgreSQL 設 `VOXLINK_DB_URL`。
- 部署到 VM、NPM 路由、Worker 開機自動啟動：都會動到正式環境，要負責人同意後再做。

## 本機開發

```bash
py -3.12 -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt -r requirements-worker.txt
.venv/Scripts/python -m pytest

# 本機跑 API（金鑰隨便取，只在本機用）
set VOXLINK_ADMIN_TOKEN=local-admin
set VOXLINK_WORKER_TOKEN=local-worker
set VOXLINK_NOTEDISTILL_TOKEN=local-nd
set VOXLINK_SECURE_COOKIE=0
.venv/Scripts/python -m uvicorn voxlink.api:create_app --factory --port 8765

# 另一個視窗跑 Worker
set VOXLINK_API=http://127.0.0.1:8765
set VOXLINK_WORKER_TOKEN=local-worker
.venv/Scripts/python -m voxlink.worker
```

正式環境的金鑰只放 VM 的 `.env`（mode 600）與主機的使用者環境變數，不得進 git、log 或對話。
