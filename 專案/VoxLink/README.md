# VoxLink（聲鏈）（TOOL-02）

錄音轉成逐字稿。

本應用直接在 LabPortal_OMNIS 內開發，程式、文件、設計都放在這個資料夾。
之後若改到獨立專案資料夾，把這份 README 換成 `捷徑.md`，並寫明新位置。

## 狀態
- 對帳表：`portal/apps.js` 的 `TOOL-02`
- 目前：**2026-12-14 上線**：https://omnis.140-115-82-165.sslip.io/voxlink/ （只限校內 IP）。網頁不用登入（VM `.env` 設 `VOXLINK_OPEN_ACCESS=1`，負責人 2026-12-14 決定）：校內網路的任何人都能看、下載、刪除錄音。worker 與 NoteDistill 金鑰仍在主機 `Datacenter\_private\VoxLink-登入金鑰.txt`。
- 部署：VM `~/voxlink`（`deploy/vm/docker-compose.yml`，容器 `voxlink`，資料 `~/voxlink/data`，金鑰 `~/voxlink/.env`），NPM 在 omnis 網域加 `/voxlink/`（`deploy/vm/npm-location.conf`，改前備份在 `~/backup/npm-http.conf.*-before-voxlink`）。更新程式：把 `Dockerfile requirements-server.txt index.html voxlink-live.js library.html voxlink/` 複製到 `~/voxlink/app` 後 `docker compose up -d --build`。
- 轉錄：主機工作排程器「VoxLink 轉錄」登入後跑 `host/start-worker.ps1`，log 在 `%LOCALAPPDATA%\VoxLink\worker.log`。定稿 Qwen3-ASR-1.7B（`.venv-qwen`），模型不在 VM。

## 組成

| 部分 | 跑在哪 | 檔案 |
|---|---|---|
| 網頁 | 由 API 提供（`/`） | `index.html`、`voxlink-live.js`（即時錄音）。直接用瀏覽器開檔案時是離線模式：只命名、下載，不轉錄 |
| API | VM `140.115.82.165`（容器） | `voxlink/api.py`、`voxlink/live.py`（即時錄音）、`voxlink/schedule_sync.py`（EEClass 匯入）、`Dockerfile`、`requirements-server.txt` |
| 學習資料庫 | 同一個 API 容器，網頁 `/learn/` | `library.html`、`voxlink/library.py`（`/api/v1/library/*`）。筆記、教材、考古題依學期／課程／週次整理，見 [docx/學習資料庫規劃.md](docx/學習資料庫規劃.md) |
| EEClass 整理 | API 內，也可單獨執行 | `voxlink/eeclass.py`：把 eeclass-app 的 `app_data.json` 整理成每一堂課（只用標準函式庫） |
| ASR Worker | GPU 主機 `DESKTOP-UM87FMH`（Windows 原生） | `voxlink/worker.py`、`voxlink/asr.py`、`voxlink/gpu.py`、`requirements-worker.txt` |
| 顯存量測 | GPU 主機 | `tools/measure_asr.py` |

流程：網頁上傳音檔或即時錄音 → API 存檔、比對課表、排隊 → Worker 主動來領工作（主機連 VM，VM 不必連進主機）→ 轉錄、轉繁體 → 回傳逐字稿 → 課程已確認就交給 NoteDistill。

## 已做

- 上傳音檔（大小上限 `VOXLINK_MAX_UPLOAD_MB`，預設 1024 MB）、轉錄佇列、失敗重試（最多 3 次）、Worker 斷線後租約到期自動放回佇列。
- **即時轉錄**：從實驗室網址開啟時，錄音預設「邊錄邊轉逐字稿」。網頁每 0.5 秒送一段 16 kHz PCM、每 0.5 秒取一次文字，斷線時暫存、恢復後補傳。Worker 用 CPU（不佔 GPU）：還沒切段的部分用 `base` 模型反覆重轉成灰色暫定文字，每約 12 秒在安靜處切段、用 `small` 轉成正式預覽。2026-12-15 正式站實測延遲（說話到文字出現）中位數 1.6 秒、p90 約 3.3 秒（原本約 15 秒）。按停止後整段用 Qwen3-ASR 定稿。網頁關掉 10 分鐘沒有新音訊，API 自動結束這段錄音。
- **EEClass 自動同步**：讀 VM 上 eeclass-app 的爬取結果（`VOXLINK_EECLASS_FILE`，每 10 分鐘檢查），套用停課、補課、改時間、改教室公告與校曆停課。停課那堂不會自動對上錄音。課表更新後，還沒手動確認的錄音會重新比對。
- 依錄音時間比對課程與週次；多堂重疊或沒命中時，網頁要求確認課程。
- **修正錄音資料**：每筆錄音可改日期時間、課程（當天的課、其他課、「非課程」或自行輸入）、週次、學期、主題、是否送去蒸餾；會列出當天的 EEClass 公告。選「依時間自動比對」可取消手動設定。
- 檔名：`2026-12-14_115-1_機器學習_第3堂_第14週_注意力機制.wav`。**堂次**＝同一學期、同一門課的錄音依錄音時間排的序號（同一天錄兩段也各算一堂，檔名不會重複；刪掉或改課程會重排）。沒課程時 `2026-12-14_未匹配課程_錄音.wav`，同一天第 2 段起加 `_第2段`。
- 逐字稿下載 MD、SRT、VTT、TXT；修訂逐字稿會產生新版本（API：`PUT /api/v1/recordings/{id}/transcript`，網頁上還沒有編輯器）。
- 錄音紀錄依 **學期 → 課程 → 堂次** 收合（學期照台灣學年度：8 月～隔年 1 月上學期 `115-1`，2～7 月下學期 `115-2`）；新學期在上，課程照名稱排、未匹配／非課程放最後，同一門課由新到舊。沒動過時最新學期展開、課程收合；有篩選條件時全部展開。收合狀態存在瀏覽器。
- 勾選：表頭全選、學期／課程整組勾選（三態），每筆可分別勾錄音與逐字稿。勾選只留在目前篩選看得到的錄音上；「下載所選」一個檔直接下載，多個打包成 ZIP，只含勾選的檔案（ZIP 內以錄音檔名建立資料夾）。「打包全部逐字稿」已移除（錄音會一直累積）。
- **轉錄佇列**（工作台與錄音紀錄頁）：每個工作有 task ID（`VL-錄音編號`），看得到轉錄主機是否在線、正在轉哪一個（第幾次、GPU／CPU、進度）、排隊順序與最近完成。API：`GET /api/v1/queue`。只含聲鏈自己的工作；同主機其他系統（地端 LLM 等）的排程不在範圍內。
- **逐檔轉錄紀錄**：每筆錄音的「紀錄」列出上傳、排隊、開始（第幾次、哪台、GPU／CPU）、進度（Worker 每 15 秒回報）、完成（模型、花幾秒）、失敗原因、重試、手動修訂。資料表 `job_events`（2026-12-15 新增；之前的錄音沒有逐步紀錄）。API：`GET /api/v1/recordings/{id}/events`。
- 上傳狀態：上傳中顯示百分比與 MB，成功後顯示 task ID、排隊位置，接著轉錄進度與完成／失敗。
- 交給 NoteDistill：「送去蒸餾」預設開；由 NoteDistill 拉 `GET /api/v1/handoff/notedistill?since=`。規則見 [docx/架構規劃.md](docx/架構規劃.md#交給-notedistilllearning-01的輸出)。
- 三把金鑰分開：管理者（網頁，登入後用 HttpOnly cookie）、Worker、NoteDistill（只讀）。
- GPU 與地端 LLM 共用：預設 `llm-first`，LLM 載入中 ASR 就走 CPU，用完 GPU 立刻釋放。算法見 [docx/顯存估算.md](docx/顯存估算.md)。

## 兩台裝置錄同一堂課

手機放講桌附近、筆電在座位，各錄各的，下課後合成一份再上傳：

```powershell
.venv\Scripts\python.exe tools\merge_tracks.py 筆電.m4a 手機.m4a -o 合併.wav
```

- 自動對齊開始時間和兩台時鐘的快慢，不用拍手。每 5 秒挑比較清楚的那一軌，不把兩軌相加。其中一台晚開或早停也可以。
- 對不起來（不是同一堂課）會停下來，不輸出檔案。
- 2026-12-19 用三段真實課堂錄音模擬測試（老師每 45 秒走到另一邊，加殘響、底噪、時鐘差 50 ppm）：挑軌 99% 以上正確。Qwen3-ASR 的結果和原錄音定稿相比，單軌差 53～70%，合併後差 16～32%。**還沒用真的兩台裝置錄過。**

## 還沒做

- 可續傳上傳（大檔上傳中斷要重傳）、訪客模式、多使用者、網頁上的逐字稿編輯器。
- 手機長時間即時錄音（iPhone 鎖屏、切 App）還沒實測。課堂上建議改用語音備忘錄加捷徑上傳，見 `docx/iPhone錄音與上傳.md`；這條路也還沒用真的 iPhone 走過一次。
- 資料庫目前是 SQLite（`data/voxlink.db`）；要換 PostgreSQL 設 `VOXLINK_DB_URL`。
- 部署到 VM、NPM 路由、Worker 開機自動啟動：都會動到正式環境，要負責人同意後再做。部署時把 `~/eeclass/data/eeclass/_系統資料/app_data.json` 唯讀掛進容器，設 `VOXLINK_EECLASS_FILE`。

## 已知問題

- 即時錄音中，頁面跳出對話框（例如「確定要離開？」、刪除確認）的期間，實測會漏掉那段音訊。所以「音檔」連結改成直接下載，不會跳離開提示；錄音中請不要刪除錄音或關閉分頁。
- 本機（`127.0.0.1`）測試時，Norton 360 開著，256 KB 以上的 HTTP 回應偶爾在約 19 秒後被重置（連 `python -m http.server` 也會）。Worker 取音訊設 8 秒逾時並重試 3 次。正式環境走 HTTPS 到 VM，預期不受影響，部署後要再確認。

## 其他應用要用 EEClass 資料

讀 `Datacenter\_private\EEClass\課表.json`（每天 07:40、17:40 從 VM 同步），格式見該資料夾的 README。不要各自登入 EEClass。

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
