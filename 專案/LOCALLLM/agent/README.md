# Agent 服務

地端模型的 Agent：先查專案、再回答；要改檔會先給差異，等人按核准才動手。
專案開放後可以打開「連網」，搜尋並讀公開網頁，答案下面列出讀過哪些網頁。
網頁在 `/agent/`，API 在 `/agent/api/`，MCP 在 `/agent/mcp/`。

## 在自己電腦試跑

```powershell
cd 專案\LOCALLLM\agent
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m pytest -q          # 用假模型跑，不需要金鑰，約一分鐘
copy projects.example.json projects.json   # 改成你要給 Agent 用的專案
```

接真的模型再開服務：

```powershell
$env:OMNIS_LLM_BASE_URL = "https://omnis.140-115-82-165.sslip.io/v1"
$env:OMNIS_LLM_API_KEY  = Read-Host "金鑰"
.venv\Scripts\python -m omnis_agent member <你的代號> "<顯示名稱>" --role admin
.venv\Scripts\python -m omnis_agent key <你的代號>      # 記下來，只顯示一次
.venv\Scripts\python -m omnis_agent serve
```

打開 `http://127.0.0.1:8790/agent/`，用剛剛那把金鑰登入。

## 實驗室串接

照順序做，前一步過了再做下一步。全部在 VM 上，不動主機、不用顯卡。

1. **拉程式並準備資料夾**（容器用 1000 號使用者寫檔，擁有者要對）

   ```bash
   cd <repo>/專案/LOCALLLM/agent
   cp projects.example.json projects.json     # 第一次先只留 OMNIS 這個專案
   mkdir -p data/work && sudo chown -R 1000:1000 data
   ```

   `projects.json` 的路徑是**容器裡**的路徑。只讀的 repo 在 `/repo`，可以改的專案副本放 `data/work`，容器裡是 `/srv/work`。
   所以 OMNIS 的 `path` 填 `/repo`、`level_max` 填 `R0`。

2. **啟動**（第一行只做一次，產生搜尋服務要用的亂碼，存在不進 git 的 `.env`）

   ```bash
   echo "SEARXNG_SECRET=$(openssl rand -hex 32)" >> .env
   docker compose up -d --build
   docker inspect -f '{{.State.Health.Status}}' omnis-agent      # 要看到 healthy
   ```

3. **建第一個管理員與金鑰**

   ```bash
   docker exec omnis-agent python -m omnis_agent member <代號> "<顯示名稱>" --role admin
   docker exec omnis-agent python -m omnis_agent key <代號>
   ```

4. **接上網址**：把 `deploy/vm/agent-location.conf` 第一段貼進 NPM 的 omnis 網域，存檔。
   打開 `https://<omnis 網域>/agent/`，登入後問「這個專案在做什麼？」。

5. **跑基準**，通過 8 題以上才開放給其他人

   ```bash
   docker exec omnis-agent python -m omnis_agent bench --label first
   ```

6. **檢查連網**：六行都要寫「過」。`omnis-search` 沒起來的話，把 `docker-compose.yml` 的 `OMNIS_SEARCH_URL` 那行拿掉也能先用

   ```bash
   docker exec omnis-agent python -m omnis_agent webcheck
   docker exec omnis-agent python -m omnis_agent bench --exam web --label first   # 5 題過 4 題
   ```

   然後在 `projects.json` 要開放的專案加上 `"web": true`。改這個檔不用重啟。

7. **一把金鑰通用**（第 5 步過了、每個人也都拿到新金鑰之後才做）：
   照 `agent-location.conf` 第二段改 `/v1/`。改完舊的共用金鑰立刻失效。
   有問題就把原本的 `/v1/` 設定貼回去。

出錯先看 `docker logs omnis-agent`。

## 金鑰

```
omnis_<成員代號>_<應用>_<用途>_<32 碼亂碼>
omnis_machen_all_login_…          登入時發的，所有應用都能用
omnis_machen_llm_opencode-nb_…    只給筆電上的 OpenCode
```

看名稱就知道是誰、哪個應用、哪裡在用。系統只存雜湊，忘了就撤銷再發一把。

| 角色 | 上限 |
|---|---|
| admin | R4 任意連外的工具 |
| member | R3 執行檢查指令 |
| guest | R0 只讀，不能打開「連網」 |

應用代號：`all`、`llm`、`vox`、`note`、`course`、`ocr`、`eeclass`、`statai`、`market`、`sched`（定義在 `omnis_agent/keys.py`）。

## 權限怎麼算

實際等級取 **Agent、專案、金鑰、這次要求** 四者最小。除了讀取，每個動作都要人按核准。
等核准時檔案被別人改過，核准會失效，要重新產生差異。
產學專案（`"industry": true`）不能用外接 MCP，也不能連網。

## 連網

要同時符合四件事：專案設了 `"web": true`、不是產學專案、不是訪客、使用者這次打開「連網」。

| 工具 | 做什麼 | 要不要核准 |
|---|---|---|
| `web_search` | 搜尋，回標題、網址、摘要 | 不用 |
| `web_fetch` | 讀一個網頁的文字 | 網址是使用者貼的、搜尋結果給的、讀過的頁面上列出的，不用；模型自己拼的，要 |

- 搜尋的關鍵字會送到外面。看起來像金鑰的、超過 120 個字的不會送。
- 內網、校內網段（`140.115.0.0/16`）都連不到，轉址過去也不行。要開放某個校內網站，填 `OMNIS_WEB_ALLOW`。
- 一次執行最多連網 10 次。只讀網頁與文字，PDF、要登入的、靠程式產生內容的網頁讀不到。
- 沒有設定 `OMNIS_SEARCH_URL` 時只查維基百科（繁中）與論文索引（Crossref），查不到新聞。
- 伺服器要能直接連外。程式不走代理伺服器，因為走代理就不能檢查實際連到哪裡。

## 擴充

| 想加 | 放哪 | 範例 |
|---|---|---|
| 一套做事方法 | `../skills/<名稱>/SKILL.md` | `omnis-notes` |
| 現成的外部工具 | `mcp.json` | `omnis` |
| 自己寫的工具，或在存檔前後做事 | `plugins/<名稱>/` | `zh-tw` |
| 新的 Agent | `agents/<名稱>.md` | `ask`、`build`、`ops` |
| 自動選模型規則 | `../models.json` | 看圖、深思、一般 |

改完要重啟服務。`skills`、`mcp.json`、`plugins`、`agents` 和 `models.json` 都包在映像檔裡，VM 上要 `docker compose up -d --build`。

## 還沒驗證的

- 真的模型：測試用的是假模型，流程對，答題品質要看第 5、6 步的基準。
- 搜尋服務（SearXNG）：設定寫好了，還沒跑過。維基百科、論文索引與讀網頁用真的網站試過。
- Docker 映像檔與 NPM 設定：寫好了，還沒在 VM 上跑過。
