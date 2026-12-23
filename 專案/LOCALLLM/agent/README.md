# Agent 服務

地端模型的 Agent：先查專案、再回答；要改檔會先給差異，等人按核准才動手。
專案開放後可以打開「連網」，搜尋並讀公開網頁，答案下面列出讀過哪些網頁。
平常從 Portal 的對話頁（`#/chat`）用：輸入框下面選一個實驗室專案就好。`/agent/` 那一頁管工具箱、金鑰和用量。
API 在 `/agent/api/`，MCP 在 `/agent/mcp/`，網站對話查資料在 `/tools/`。

想先看畫面，不裝模型也不用金鑰：在 repo 最外層跑 `python 工具/本機試看.py chat`。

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

2. **啟動**（前三行只做一次，存在不進 git 的 `.env`。第二行會問你對話頁正在用的那把 `/v1/` 金鑰，貼上時畫面不會顯示）

   ```bash
   echo "SEARXNG_SECRET=$(openssl rand -hex 32)" >> .env
   read -rsp "對話頁的金鑰：" K && echo "OMNIS_TOOLS_KEY=$K" >> .env; unset K
   chmod 600 .env
   docker compose up -d --build
   docker inspect -f '{{.State.Health.Status}}' omnis-agent      # 要看到 healthy
   ```

3. **建第一個管理員與金鑰**

   ```bash
   docker exec omnis-agent python -m omnis_agent member <代號> "<顯示名稱>" --role admin
   docker exec omnis-agent python -m omnis_agent key <代號>
   ```

4. **接上網址**：把 `deploy/vm/agent-location.conf` 第一段（`/agent/` 和 `/tools/` 兩塊）貼進 NPM 的 omnis 網域，存檔。
   打開 Portal 的對話頁，重新整理。輸入框下面會多一個「一般對話」按鈕，按它登入、選專案，問「這個專案在做什麼？」。
   再開一個一般對話問「今天有什麼新聞？」，答案下面要列出讀過的網頁。

5. **檢查模型並跑基準**。`toolcheck` 看會不會好好叫工具（幾分鐘），過了再跑基準；通過 8 題以上才開放給其他人

   ```bash
   docker exec omnis-agent python -m omnis_agent toolcheck
   docker exec omnis-agent python -m omnis_agent bench --label first
   ```

6. **檢查連網**：六行都要寫「過」。`omnis-search` 沒起來的話，把 `docker-compose.yml` 的 `OMNIS_SEARCH_URL` 那行拿掉也能先用

   ```bash
   docker exec omnis-agent python -m omnis_agent webcheck
   docker exec omnis-agent python -m omnis_agent bench --exam web --label first   # 5 題過 4 題
   ```

   然後在 `projects.json` 要開放的專案加上 `"web": true`。改這個檔不用重啟。

7. **一把金鑰通用**（第 5 步過了、每個人也都拿到新金鑰之後才做）：
   照 `agent-location.conf` 第二段改 `/v1/`。改完舊的共用金鑰立刻失效，`.env` 的 `OMNIS_TOOLS_KEY` 也要清空並重啟。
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

實際等級取 **Agent、專案、金鑰、這次要求** 四者最小。模式只決定要不要停下來問人，不會讓等級變高。

| 模式 | 搜尋、讀網頁 | 改檔 | 跑登記過的檢查 | 外掛、MCP、模型自己拼的網址 |
|---|---|---|---|---|
| 手動（選專案時的預設） | 問 | 問 | 問 | 問 |
| 接受修改 | 不問 | 不問 | 問 | 問 |
| 規劃 | 不問 | 不能做 | 不能做 | 拼的網址要問，其他不能做 |
| 自動 | 不問 | 不問 | 不問 | 問 |

一般對話（沒選專案）不會碰檔案，預設是自動，也沒有「接受修改」。

思考程度 0 到 3，一次最多查 4、12、16、24 輪。2 以上會打開模型的思考模式，只有 `../models.json` 標了 `"think": true` 的模型有用。

等核准時檔案被別人改過，核准會失效，要重新產生差異。
產學專案（`"industry": true`）不能用外接 MCP，也不能連網。

## 連網

要同時符合四件事：專案設了 `"web": true`、不是產學專案、不是訪客、使用者這次打開「連網」。

| 工具 | 做什麼 | 要不要核准 |
|---|---|---|
| `web_search` | 搜尋，回標題、網址、摘要 | 手動模式才要 |
| `web_fetch` | 讀一個網頁的文字 | 網址是使用者貼的、搜尋結果給的、讀過的頁面上列出的，手動模式才要；模型自己拼的，什麼模式都要 |

- 搜尋的關鍵字會送到外面。看起來像金鑰的、超過 120 個字的不會送。
- 校內網站可以讀（負責人 2026-12-17 決定）。私人位址（10、172.16、192.168 開頭等）連不到，轉址過去也不行。想多擋某個網段就填 `OMNIS_WEB_BLOCK`，裡面的例外填 `OMNIS_WEB_ALLOW`。
- 讀網頁的 User-Agent 是 `omnis-agent/1.0`。維基百科等網站會擋沒寫聯絡方式的爬蟲（回 403）。要附什麼由負責人決定，填在 `.env` 的 `OMNIS_WEB_CONTACT`（網址或信箱），重啟後生效。
- 一次執行最多連網 10 次。只讀網頁與文字，PDF、要登入的、靠程式產生內容的網頁讀不到。
- 沒有設定 `OMNIS_SEARCH_URL` 時只查維基百科（繁中）與論文索引（Crossref），新聞查 Google 新聞的標題。
- 網站對話用 `/tools/search` 和 `/tools/fetch`，收 `OMNIS_TOOLS_KEY` 或個人金鑰，全部的人合起來一分鐘 40 次（`OMNIS_TOOLS_PER_MIN`）。
- 伺服器要能直接連外。程式不走代理伺服器，因為走代理就不能檢查實際連到哪裡。

## 擴充

| 想加 | 放哪 | 範例 |
|---|---|---|
| 一套做事方法 | `../skills/<名稱>/SKILL.md` | `omnis-notes` |
| 別人寫的 Skill | `../skills-open/`，用 `python 工具/開源skill.py` 採用，分風險等級 | 見 `專案/SkillsPlugin/README.md` |
| 現成的外部工具 | `mcp.json` | `omnis` |
| 自己寫的工具，或在存檔前後做事 | `plugins/<名稱>/` | `zh-tw` |
| 新的 Agent | `agents/<名稱>.md` | `ask`、`build`、`ops` |
| 自動選模型規則 | `../models.json` | 看圖、深思、一般 |

改完要重啟服務。`skills`、`skills-open`、`mcp.json`、`plugins`、`agents` 和 `models.json` 都包在映像檔裡，VM 上要 `docker compose up -d --build`。

## 模型

自動選模型的預設是 `huihui_ai/gpt-oss-abliterated:20b`，看圖換 `gemma4:12b`。規則在 `../models.json`，OpenCode 共用。

- gpt-oss 關不掉思考，只收 `low`、`medium`、`high`。對話頁的思考程度：快與一般是 `low`，深入是 `medium`，最深是 `high`。
- 它偶爾把工具參數寫壞，Ollama 會直接回 500（ollama#17638）。Agent 會請它重寫，最多兩次。
- 換模型前先比較：`python -m omnis_agent toolcheck --model A --model B`，每題要對八成以上。
- 一個模型在主機上另外設了比較大的上下文時，在 `models.json` 那一筆加 `"context"`，並改 `../opencode/opencode.jsonc` 的 `limit`。測試會檢查兩邊一致。

## 還沒驗證的


- 真的模型：測試用的是假模型，流程對，答題品質要看第 5、6 步的基準。
- 搜尋服務（SearXNG）：設定寫好了，還沒跑過。維基百科、論文索引與讀網頁用真的網站試過。
- Docker 映像檔與 NPM 設定：寫好了，還沒在 VM 上跑過。
