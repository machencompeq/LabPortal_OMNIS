# OMNIS 整合後台（OmnisAdmin）

管理者專用的後台，網址 `https://omnis.140-115-82-165.sslip.io/admin/`。

Portal（`portal/`）是校內公開的靜態網站，基礎設施、營運資訊與 SYSTEM 監控不能放在那裡。前端隱藏不算授權，所以這些內容改由本服務提供：伺服器端登入，每個 API 請求都重新驗證。

第一版只讀狀態，不提供任何變更操作（重試、取消、重啟、切模型）。

## 模組

| 模組 | 狀態 | 資料來源 |
|---|---|---|
| 總覽 | 已接線 | 下面所有即時項目＋設定狀態 |
| 專案與服務 | 已接線 | `services.json` 健康探針；`apps.js` 應用登錄表（登錄狀態，非即時） |
| 算力與佇列 | 已接線 | GPU 仲裁器 `GET /gate/status`、生圖 `GET /v1/images/status`、VoxLink 佇列 |
| VoxLink 作業 | 已接線（唯讀） | VoxLink `/api/v1/health`、`/api/v1/status`、`/api/v1/queue` |
| 主機與營運 | 已接線 | 掛載的私有 Markdown（`OMNIS_ADMIN_NOTES`） |
| 權限與稽核 | 部分 | 目前身份、稽核紀錄；RBAC／SSO 尚未接線 |
| 排程與通知、Skill / MCP、容器與系統 | 尚未接線 | 畫面只寫「尚未接線」，不放假數字 |

接線順序：
1. 唯讀狀態 API（本版）。
2. 校內 SSO、逐人 RBAC（改 `security.current_admin` 這一個接縫）。
3. 排程、容器的唯讀來源（經最小權限 Agent，不把 docker.sock 掛進本服務）。
4. 依風險逐項開放變更操作：影響範圍、原因欄、雙重確認，並回報 request ID。

## 狀態 API 形狀

每一項都回：

```json
{"schema_version": 1, "id": "gpu-gate", "name": "GPU 仲裁器", "status": "ok|warn|down|unknown",
 "checked_at": "2026-12-17T09:00:00+08:00", "source": "gate:/gate/status", "error_code": null, "data": {}}
```

- 每個上游請求逾時 3 秒，各項並行，結果快取 15 秒。一個來源掛掉只會讓它自己那一項變成 `down`。
- `source` 只寫邏輯來源，不寫主機和埠。
- 回傳的欄位走白名單。上游網址、token、租約 ID、主機本機路徑與通道參數都不會送到瀏覽器。錯誤訊息裡像路徑的片段會被遮成 `‹路徑›`。
- 常見 `error_code`：`timeout`、`connect_error`、`http_503`、`not_configured`、`unauthorized`、`no_worker`、`stale_job`、`gate_status_missing`（仲裁器還沒部署 `/gate/status`）、`ollama_unreachable`。

## 安全設計

- **登入**：單一管理者。密碼只存 scrypt 雜湊（`scrypt$n$r$p$salt_b64$hash_b64`），比對用 constant-time。沒有設定雜湊時，任何密碼都登入失敗。
- **Session**：伺服器端，存在 `/data/sessions.db`，資料庫只存 session ID 的 SHA-256。閒置 8 小時或建立滿 24 小時就失效。cookie 設 `HttpOnly`、`Secure`、`SameSite=Strict`、`Path=/admin`。每次登入都換新的 session。
- **CSRF**：每個 session 有自己的 token，所有非 GET 都要帶 `X-CSRF-Token`。登入表單用 double-submit cookie。帶了 `Origin` 標頭卻不同源時，一律拒絕。
- **限流**：同一 IP 15 分鐘內失敗 5 次就鎖住，期間連正確密碼也擋。只有 `OMNIS_ADMIN_TRUST_PROXY=1` 時才看 `X-Forwarded-For`，而且只取最右邊那個（NPM 加的；左邊可以被造假）。限流記在記憶體，所以只跑一個 worker。
- **稽核**：寫到 `/data/audit.jsonl`，只往後加。欄位是 `ts, request_id, ip, actor, action, target, result`。登入成功與失敗、登出、每個非 GET 都會記，GET 不記。不記密碼、token、cookie、請求內容或查詢字串。
- **標頭**：CSP 只允許同源（沒有行內腳本或樣式）、`X-Frame-Options: DENY`、所有回應 `Cache-Control: no-store`、`noindex`。不提供 OpenAPI 與 `/docs`。
- **前端**：`app.js` 和 `apps.js` 要登入後才拿得到。畫面文字一律用 `textContent`。營運筆記由伺服器用 markdown-it 轉成 HTML（`html=False`，只允許 http、https、mailto 與錨點連結）。
- **422 錯誤**：不用 FastAPI 預設格式，因為那個格式會把送來的值（可能是密碼）原樣回傳。

## 環境變數

| 變數 | 預設 | 說明 |
|---|---|---|
| `OMNIS_ADMIN_PASSWORD_HASH` | 空 | **機密**。`python -m omnis_admin.hashpw` 產生 |
| `OMNIS_ADMIN_USER` | `admin` | 稽核紀錄裡的操作者名稱 |
| `OMNIS_ADMIN_DATA_DIR` | `/data` | session 資料庫與稽核紀錄 |
| `OMNIS_ADMIN_PREFIX` | `/admin` | 路徑前綴（NPM 不去掉前綴） |
| `OMNIS_ADMIN_SECURE_COOKIE` | `1` | 只在本機測試時設 `0` |
| `OMNIS_ADMIN_TRUST_PROXY` | `0` | 在 NPM 後面設 `1` |
| `OMNIS_ADMIN_SESSION_IDLE_S` / `_MAX_S` | `28800` / `86400` | session 閒置與最長秒數 |
| `OMNIS_ADMIN_SERVICES` | `/config/services.json` | 探針清單，格式見 `services.example.json` |
| `OMNIS_ADMIN_NOTES` | 空 | 營運筆記 Markdown 的容器內路徑 |
| `OMNIS_APPS_JS` | 空 | 選填。掛載最新的 `portal/apps.js`；沒設就用映像內的副本 |
| `OMNIS_VOXLINK_URL` | 空 | 例如 `http://voxlink:8000` |
| `OMNIS_VOXLINK_TOKEN` | 空 | **機密**，選填。讀 `/api/v1/status`、`/api/v1/queue` 用 |
| `OMNIS_GATE_URL` | 空 | VM 到主機仲裁器代理埠（11436）的通道網址 |
| `OMNIS_IMAGEGEN_URL` | 空 | 選填。空白時經仲裁器的 `/v1/images/status` |
| `OMNIS_ADMIN_PROBE_TIMEOUT_S` / `_CACHE_TTL_S` | `3` / `15` | 探針逾時與快取秒數 |

注意：`OMNIS_VOXLINK_TOKEN` 若填 VoxLink 的管理金鑰，本服務就有 VoxLink 的完整管理權。VoxLink 有唯讀金鑰之後，請改用唯讀金鑰。

## 本機開發與測試

```powershell
cd 專案\OmnisAdmin
python -m venv .venv; .venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

`portal/apps.js` 更新後，把它複製到 `omnis_admin/static/apps.js` 再建映像；或在部署時用 `OMNIS_APPS_JS` 直接掛載最新檔。

每個月檢查一次套件漏洞：`uvx pip-audit -r requirements.txt`。

## 部署（VM）

1. 在任何一台有 Python 的機器上產生密碼雜湊（會要求輸入兩次密碼，不會顯示在畫面上）：
   ```bash
   python -m omnis_admin.hashpw
   ```
2. 在 VM 上建立 `~/omnis-admin/`。把本資料夾放到 `~/omnis-admin/app/`，再複製 `deploy/docker-compose.yml` 到 `~/omnis-admin/`，填入 `OMNIS_GATE_URL` 和營運筆記的掛載路徑。
3. 建立 `~/omnis-admin/.env`，權限設 600，內容放 `OMNIS_ADMIN_PASSWORD_HASH='scrypt$...'`，需要時再加 `OMNIS_VOXLINK_TOKEN=...`。Compose v2 會展開 env_file 裡的 `$`，雜湊一定要用單引號包起來（2026-12-17 實測：不包會被截短而登入失敗）。
4. 把 `services.example.json` 複製成 `~/omnis-admin/services.json`，改成內部網址。不要放金鑰。
5. 設定資料夾權限：`mkdir -p ~/omnis-admin/data && sudo chown 10001:10001 ~/omnis-admin/data`
6. 啟動：`cd ~/omnis-admin && docker compose up -d --build`
7. 把 `deploy/npm-location.conf` 加進 NPM 的 omnis 443 server 區塊，放在 `location /` 前面，然後重新載入 NPM。
8. 驗收：
   - 未登入時，`/admin/api/v1/me` 回 401。
   - 登入後看「設定」面板，每一項都是「已設定」。
   - 看稽核紀錄有沒有登入那一筆。
   - GPU 仲裁器若顯示 `gate_status_missing`，代表主機上的仲裁器還沒更新到有 `/gate/status` 的版本。

容器以 uid 10001 執行，根檔案系統唯讀（`/tmp` 用 tmpfs），只寫 `/data`。容器不開 port，只接 `proxy` 網路，讓 NPM 轉發。
