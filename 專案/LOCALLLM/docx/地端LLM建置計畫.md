# HCSI Lab 地端 LLM 建置計畫（給實驗室電腦上的 Claude Code 執行）

> 讀者：實驗室主機上的 Claude Code，以及負責維運的同學。
> 照「階段 0 → 7」依序執行；每階段做完先跑「驗收」，全部通過才進下一階段。
> 標 ⚠️ 的步驟會改系統或對外開放，**先停下來問負責人**，得到同意才做。

---

## 1. 目標

在實驗室一台裝 RTX 5060 Ti 16GB 的電腦上，架一套只在實驗室內部使用的地端 LLM 服務：

| 使用方式 | 給誰 | 走哪裡 |
|---|---|---|
| 網頁聊天（Open WebUI） | 實驗室成員 | `https://llm.hcsi.lab`（內網） |
| OpenCode Desktop／OpenCode CLI 寫程式、跑 agent | 實驗室成員 | OpenAI 相容 API `https://llm.hcsi.lab/v1`（要 API key） |
| （選用）實驗室網站的問答小工具 | 網站訪客 | 經反向代理，有限流與白名單；**要老師同意才開** |

設計原則：
1. **模型服務不直接碰網路。** Ollama 只在 Docker 內部網路上，對外的入口只有 Caddy 一個。
2. **每個服務一個容器，版本固定。** 壞了可以單獨重啟或換回上一版，不影響其他服務。
3. **資料放在具名 volume，每天備份。** 重灌、換機都能還原。
4. **預設拒絕。** 防火牆只開內網 443；API 一律要 key；Open WebUI 新帳號要管理員核准。

---

## 2. 硬體與前提

| 項目 | 規格 | 備註 |
|---|---|---|
| GPU | RTX 5060 Ti **16GB**（Blackwell） | 驅動要 ≥ 570 版（支援 CUDA 12.8 以上） |
| 系統記憶體 | 目前約 12GB | **建議升到 32GB**。12GB 時模型一定要整個放進 GPU，溢到 RAM 會非常慢 |
| 硬碟 | SSD，模型＋資料至少留 150GB | 模型 10～15GB 一個 |
| 網路 | 實驗室內網固定 IP | 由負責人提供，填進下方「參數」 |

### 參數（開工前由負責人填好）

```
HOST_IP        = 192.168.x.x          # 主機內網 IP
LAN_CIDR       = 192.168.x.0/24       # 可連進來的內網網段
DOMAIN         = llm.hcsi.lab         # 內網名稱（寫進各人 hosts 或實驗室 DNS）
ADMIN_EMAIL    = （Open WebUI 第一個管理員）
BACKUP_DIR     = /srv/backup/llm      # 或 NAS 掛載點
```

---

## 3. 架構

```
 實驗室成員的電腦                          實驗室主機（Ubuntu 24.04 + Docker）
┌──────────────────┐   HTTPS 443   ┌──────────────────────────────────────────────┐
│ 瀏覽器            │──────────────▶│ caddy（唯一對外入口，TLS、API key、限流）    │
│ OpenCode Desktop │               │   │  docker network: llm_internal（internal） │
│ OpenCode CLI     │               │   ├─▶ open-webui:8080（聊天介面、帳號、RAG）  │
└──────────────────┘               │   └─▶ ollama:11434（模型，GPU）─┐            │
                                   │                                  ▼            │
                                   │                         NVIDIA 5060 Ti 16GB   │
                                   │ volumes: ollama_models / openwebui_data / caddy│
                                   └──────────────────────────────────────────────┘
```

### 為什麼選「Ubuntu 實機＋Docker」，不用 VM

| 方案 | 優點 | 缺點 | 結論 |
|---|---|---|---|
| **A. Ubuntu 24.04 實機＋Docker＋NVIDIA Container Toolkit** | GPU 效能完整、設定最少、容器隔離夠用 | 主機本身要顧好 | **採用** |
| B. Proxmox VM＋GPU 直通 | 可以整台快照、和其他服務完全隔離 | 消費級顯卡直通常卡 IOMMU／reset bug，除錯成本高 | 主機要同時跑其他服務時再考慮 |
| C. Windows＋WSL2＋Docker Desktop | 不用重灌 | 效能和穩定度較差，開機自動啟動麻煩 | 只當臨時方案 |

韌性靠：容器 `restart: unless-stopped`、健康檢查、版本固定、volume 每日備份、`docker compose` 一鍵重建。

---

## 4. 階段 0：盤點（不改任何東西）

```bash
lsb_release -a; uname -r
nvidia-smi                                # 確認型號、16GB、驅動版本
free -h; df -h /
docker --version 2>/dev/null; docker compose version 2>/dev/null
ss -tlnp                                  # 目前開了哪些 port
```

**驗收**：把上面的輸出整理成表格回報負責人；`nvidia-smi` 出現「GPU is lost」時，**先停下來**請人重開機，並檢查電源與供電線。

---

## 5. 階段 1：系統與驅動 ⚠️

```bash
sudo apt update && sudo apt -y upgrade
sudo ubuntu-drivers list                  # 看建議的驅動
sudo apt -y install nvidia-driver-570     # 或清單中 ≥570 的版本
sudo reboot
```

開機後：

```bash
nvidia-smi                                # 要看到 RTX 5060 Ti、16xxxMiB
sudo apt -y install unattended-upgrades fail2ban
sudo dpkg-reconfigure -plow unattended-upgrades   # 只自動裝安全更新
sudo apt-mark hold nvidia-driver-570      # 驅動不自動升級，避免突然壞掉
```

**驗收**：`nvidia-smi` 正常；`apt-mark showhold` 有驅動。

---

## 6. 階段 2：Docker 與 GPU 容器 ⚠️

```bash
# Docker（官方 repo）
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER             # 重新登入後生效

# NVIDIA Container Toolkit
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
  | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
  | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list
sudo apt update && sudo apt -y install nvidia-container-toolkit
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
```

Docker 日誌限制大小（避免塞爆硬碟），寫入 `/etc/docker/daemon.json` 後重啟 docker：

```json
{ "log-driver": "json-file", "log-opts": { "max-size": "20m", "max-file": "5" },
  "runtimes": { "nvidia": { "path": "nvidia-container-runtime", "args": [] } } }
```

**驗收**：`docker run --rm --gpus all nvidia/cuda:12.8.0-base-ubuntu24.04 nvidia-smi` 印出顯示卡。

---

## 7. 階段 3：服務（docker compose）

建立 `/srv/llm/`，放以下三個檔案。

### `/srv/llm/.env`（權限 600，**不得進 git**）

```bash
OLLAMA_TAG=0.x.x            # 部署當天查 https://github.com/ollama/ollama/releases 填最新穩定版，固定不用 latest
OPENWEBUI_TAG=v0.x.x        # 查 https://github.com/open-webui/open-webui/releases
CADDY_TAG=2.x-alpine
DOMAIN=llm.hcsi.lab
LAN_CIDR=192.168.x.0/24
LLM_API_KEY=                 # openssl rand -hex 32 產生
WEBUI_SECRET_KEY=            # openssl rand -hex 32 產生
```

```bash
sudo mkdir -p /srv/llm && cd /srv/llm
sudo chmod 600 .env
```

### `/srv/llm/docker-compose.yml`

```yaml
name: hcsi-llm

networks:
  llm_internal:            # 模型與 UI 的內部網路，不能直接上網、不對外
    internal: true
  edge:                    # 只有 caddy 在這裡對外

volumes:
  ollama_models:
  openwebui_data:
  caddy_data:
  caddy_config:

services:
  ollama:
    image: ollama/ollama:${OLLAMA_TAG}
    restart: unless-stopped
    networks: [llm_internal]          # 不開任何 port 到主機
    volumes: [ollama_models:/root/.ollama]
    environment:
      OLLAMA_KEEP_ALIVE: 30m
      OLLAMA_NUM_PARALLEL: "2"        # 16GB 卡同時 2 個請求，避免爆記憶體
      OLLAMA_MAX_LOADED_MODELS: "1"   # 一次只載一個模型
      OLLAMA_CONTEXT_LENGTH: "16384"
    deploy:
      resources:
        reservations:
          devices: [{ driver: nvidia, count: all, capabilities: [gpu] }]
    healthcheck:
      test: ["CMD", "ollama", "list"]
      interval: 30s
      timeout: 10s
      retries: 5

  open-webui:
    image: ghcr.io/open-webui/open-webui:${OPENWEBUI_TAG}
    restart: unless-stopped
    networks: [llm_internal]
    depends_on:
      ollama: { condition: service_healthy }
    volumes: [openwebui_data:/app/backend/data]
    environment:
      OLLAMA_BASE_URL: http://ollama:11434
      WEBUI_SECRET_KEY: ${WEBUI_SECRET_KEY}
      ENABLE_SIGNUP: "true"
      DEFAULT_USER_ROLE: pending       # 新帳號要管理員核准
      ENABLE_COMMUNITY_SHARING: "false"
      ANONYMIZED_TELEMETRY: "false"
    healthcheck:
      test: ["CMD", "curl", "-fsS", "http://localhost:8080/health"]
      interval: 30s
      timeout: 10s
      retries: 5

  caddy:
    image: caddy:${CADDY_TAG}
    restart: unless-stopped
    networks: [llm_internal, edge]
    ports: ["443:443"]                 # 唯一對外的 port
    env_file: .env
    volumes:
      - ./Caddyfile:/etc/caddy/Caddyfile:ro
      - caddy_data:/data
      - caddy_config:/config
    depends_on: [open-webui]
```

> 注意：`llm_internal` 設成 internal，Ollama 容器沒辦法自己上網下載模型。下載模型時暫時用 `docker compose exec` 以外的方式處理，見階段 4。

### `/srv/llm/Caddyfile`

```caddyfile
{$DOMAIN} {
    tls internal                                   # 內網自簽憑證；有實驗室正式憑證再換

    @not_lan not remote_ip {$LAN_CIDR}
    respond @not_lan "Forbidden" 403               # 只允許實驗室內網

    # OpenAI 相容 API：給 OpenCode Desktop／CLI 用，必須帶 API key
    handle /v1/* {
        @no_key not header Authorization "Bearer {$LLM_API_KEY}"
        respond @no_key "Unauthorized" 401
        reverse_proxy ollama:11434
    }

    # 聊天網頁
    handle {
        reverse_proxy open-webui:8080
    }

    header -Server
    log { output file /data/access.log { roll_size 20mb roll_keep 5 } }
}
```

啟動：

```bash
cd /srv/llm && docker compose up -d && docker compose ps
```

**驗收**：
- 三個服務都是 `healthy`／`running`。
- 主機上 `ss -tlnp` 只多出 443，**沒有 11434**。
- 從實驗室另一台電腦：`curl -k https://llm.hcsi.lab/v1/models` 回 401；加上 `-H "Authorization: Bearer <key>"` 回模型清單。

---

## 8. 階段 4：下載模型

因為 Ollama 在 internal 網路上不能上網，下載時先停掉正式的 ollama，臨時起一個能上網的同版本容器，寫進同一個 volume，下載完刪掉：

```bash
cd /srv/llm
TAG=$(grep OLLAMA_TAG .env | cut -d= -f2)
docker compose stop ollama open-webui
docker run -d --name ollama-dl -v hcsi-llm_ollama_models:/root/.ollama ollama/ollama:$TAG
sleep 5
for m in gpt-oss:20b qwen3:14b gemma4:12b nomic-embed-text; do
  docker exec ollama-dl ollama pull "$m" || echo "FAIL $m"
done
docker rm -f ollama-dl
docker compose up -d
docker compose exec ollama ollama list
```

> 以後要加新模型也用同一段（只換模型名稱）。
> 模型名稱以部署當天 https://ollama.com/library 為準（例如 gemma4 的實際 tag）；不存在的就跳過並回報。

| 模型 | 用途 | 16GB 卡上 |
|---|---|---|
| `gpt-oss:20b` | 預設：推理、英文、agent | 全在 GPU，實測約每秒 90 個 token 以上 |
| `qwen3:14b` | 中文、寫程式、工具呼叫 | 全在 GPU，留 6～7GB 給上下文 |
| `gemma4:12b` | 看圖 | 全在 GPU |
| `nomic-embed-text`（或 `bge-m3`） | Open WebUI 知識庫（RAG）向量 | 很小 |

**驗收**：`docker compose exec ollama ollama ps` 跑一次問答時 PROCESSOR 顯示 `100% GPU`；系統記憶體 12GB 時，**不要放 27B 以上的模型**。

---

## 9. 階段 5：防火牆與主機加固 ⚠️

```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow from <LAN_CIDR> to any port 22 proto tcp
sudo ufw allow from <LAN_CIDR> to any port 443 proto tcp
sudo ufw enable
```

> Docker 會繞過 ufw 直接開 port。Caddy 的 Caddyfile 已經擋掉非內網 IP，雙重保險。若要完全由防火牆控制，在 `/etc/ufw/after.rules` 加 `DOCKER-USER` 規則（做之前先問負責人）。

SSH：
```bash
# /etc/ssh/sshd_config：PasswordAuthentication no、PermitRootLogin no（先確認負責人已放好公鑰再改）
sudo systemctl restart ssh
```

**驗收**：從內網連 443 正常；從非內網（例如手機熱點）連不到；`sudo ufw status` 只有 22、443 限內網。

---

## 10. 階段 6：用戶端（OpenCode Desktop／CLI）

每位成員：
1. 在 `hosts` 檔加 `HOST_IP  llm.hcsi.lab`（或實驗室 DNS 已設定就跳過）。
2. 安裝 OpenCode Desktop（https://opencode.ai/download）；要用終端機也可裝 OpenCode CLI，兩者讀同一份設定。
3. 把負責人發的 API key 存成環境變數 `HCSI_LLM_KEY`（不要寫進設定檔、不要進 git）。
4. 建立 `~/.config/opencode/opencode.json`：

```json
{
  "$schema": "https://opencode.ai/config.json",
  "provider": {
    "hcsi": {
      "npm": "@ai-sdk/openai-compatible",
      "name": "HCSI Lab 地端 LLM",
      "options": {
        "baseURL": "https://llm.hcsi.lab/v1",
        "apiKey": "{env:HCSI_LLM_KEY}"
      },
      "models": {
        "gpt-oss:20b": { "name": "gpt-oss 20B" },
        "qwen3:14b":   { "name": "Qwen3 14B" }
      }
    }
  },
  "model": "hcsi/gpt-oss:20b",
  "mcp": {
    "playwright": {
      "type": "local",
      "command": ["npx", "@playwright/mcp@latest"],
      "enabled": false
    }
  }
}
```

- 自簽憑證：第一次連線若 OpenCode 報憑證錯誤，把 Caddy 的根憑證（`docker compose exec caddy cat /data/caddy/pki/authorities/local/root.crt`）匯入各人電腦的「受信任的根憑證」。
- Playwright MCP 預設關閉；要做網頁自動化或測試時再把 `enabled` 改成 `true`。地端模型做多步驟瀏覽器操作容易出錯，任務要切小。

**驗收**：OpenCode Desktop 選「HCSI Lab 地端 LLM / gpt-oss 20B」，問一句能回答；Open WebUI 能登入（新帳號經管理員核准後）。

---

## 11. 階段 7：備份、監控、更新

### 每日備份（cron，02:30）

`/srv/llm/backup.sh`：

```bash
#!/usr/bin/env bash
set -euo pipefail
D=/srv/backup/llm/$(date +%F); mkdir -p "$D"
for v in hcsi-llm_openwebui_data hcsi-llm_caddy_data; do
  docker run --rm -v "$v":/v:ro -v "$D":/b alpine tar czf "/b/$v.tgz" -C /v .
done
cp /srv/llm/docker-compose.yml /srv/llm/Caddyfile "$D"/
find /srv/backup/llm -maxdepth 1 -type d -mtime +14 -exec rm -rf {} +   # 留 14 天
```

```bash
chmod +x /srv/llm/backup.sh
( crontab -l 2>/dev/null; echo "30 2 * * * /srv/llm/backup.sh >> /var/log/llm-backup.log 2>&1" ) | crontab -
```

> 模型 volume 不備份（可重新下載）；`.env` 另外交給負責人保管，不放進備份資料夾。

### 監控

```bash
docker compose ps                         # 健康狀態
docker compose logs --since 1h caddy      # 誰在用、有沒有 401／403 暴增
nvidia-smi --query-gpu=temperature.gpu,memory.used,utilization.gpu --format=csv
```

GPU 溫度長時間 > 85°C、或 `GPU is lost` 再出現：通知負責人檢查散熱與電源。

### 更新（每月一次，人工確認）

1. 先跑 `backup.sh`。
2. `.env` 改新的 `OLLAMA_TAG`／`OPENWEBUI_TAG`。
3. `docker compose pull && docker compose up -d`。
4. 跑階段 3、6 的驗收；不正常就把 tag 改回舊版再 `up -d`（回滾）。

### 還原演練（建置完成後做一次）

```bash
docker compose down
docker volume rm hcsi-llm_openwebui_data
docker volume create hcsi-llm_openwebui_data
docker run --rm -v hcsi-llm_openwebui_data:/v -v /srv/backup/llm/<日期>:/b alpine tar xzf /b/hcsi-llm_openwebui_data.tgz -C /v
docker compose up -d
```

**驗收**：還原後帳號與對話紀錄都在。⚠️ 這一步會刪 volume，**做之前確認當天備份存在並問負責人**。

---

## 12. （選用）實驗室網站問答小工具 ⚠️ 需老師同意

對外開放代表網站訪客可以用到實驗室 GPU。要做的話：
- 不直接開放 `/v1`；另開一個只有單一路徑的小後端（例如 `/api/ask`），固定模型、固定系統提示、限制回答長度。
- Caddy 加限流（每 IP 每分鐘數次）、只允許實驗室網站網域的 CORS。
- 網站和模型主機之間走實驗室內網或 Cloudflare Tunnel，主機不開對外 port。
- 回答內容要加「AI 產生，僅供參考」，並記錄 log 以便稽核。

這一段先不實作，等老師確認需求再開工。

---

## 13. Claude Code 執行守則

- 依階段順序做；每階段結束回報「做了什麼、驗收結果」，有失敗就停下來，不要自己跳過。
- ⚠️ 步驟（驅動、Docker 安裝、防火牆、SSH、刪 volume、對外開放）先問負責人。
- `.env`、API key、WEBUI_SECRET_KEY **不得**印到對話、寫進 log、commit 進 git。
- 所有映像檔都用固定版本 tag，不用 `latest`（Playwright MCP 的 `@latest` 例外，因為它在使用者電腦上跑）。
- 改動 compose 或 Caddyfile 之前先備份舊檔（`cp x x.bak.$(date +%F)`）。
- 做完後在 `/srv/llm/README.md` 寫：服務清單、版本、管理員、還原步驟、最後更新日期。
