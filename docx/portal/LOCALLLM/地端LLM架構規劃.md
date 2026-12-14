# 地端 LLM 平台：BMAD 規劃文件

| 項目 | 內容 |
|---|---|
| 文件版本 | v0.1（2026-12-14 起草） |
| 作者 | Ming-An Chen |
| 狀態 | 草稿，待 PO 檢核（第 5 節）後進入開發 |
| 對應 OMNIS 應用 | TOOL-01 地端 LLM 模型，並承接 SYSTEM-01／02／03／06 的需求 |
| 方法 | BMAD（Breakthrough Method for Agile AI-Driven Development）：Analyst 寫 Project Brief → PM 寫 PRD → Architect 寫 Architecture → SM 切 Epic/Story → PO 檢核。本文把四份文件合在一個檔案，章節對應角色。 |

© 2026 Ming-An Chen. All rights reserved.

---

## 1. Project Brief（Analyst）

### 1.1 問題陳述

實驗室的語音轉錄、筆記蒸餾、RAG 問答、財經報告、產學專案都需要大型語言模型，但：

- 產學資料（COMPEQ、麥味登）不能送到雲端模型。
- 多個應用各自呼叫模型，顯存互搶、沒有排程，也沒人知道誰用了多少 Token。
- 沒有身分分級：教授、碩博生、專題生、產學成員看到的模型與資料應該不同。
- 開發者各自設定 OpenCode、LangChain，連線方式不一致，換模型要改好幾處。

### 1.2 目標

一座放在實驗室主機上的 LLM 平台，所有應用與人都透過同一個入口（OpenAI 相容 API）使用模型：

1. **一個入口**：任何客戶端（OpenCode、LangChain Agent、Portal 對話視窗、各 WebApp）只認一個網址與一把金鑰。
2. **地端為先**：產學專案強制只能走地端模型；一般研究可以選擇性接雲端（預設關閉）。
3. **看得見**：每個請求記錄誰、哪個專案、哪個模型、多少 Token、多久；GPU 負載與顯存即時可看。
4. **排得動**：轉錄、蒸餾、財經分析、互動對話共用同一張（或幾張）顯卡，依優先權排程，互動對話不被批次工作拖慢。
5. **換得掉**：模型、推論引擎可以更換，應用端不用改。

### 1.3 成功指標（上線三個月內）

| 指標 | 目標 |
|---|---|
| 互動對話首字延遲（P95，32B 量化模型） | < 2 秒 |
| 互動對話 Token 產出速度 | ≥ 15 token/s |
| 產學專案請求離開地端的次數 | 0（由稽核日誌證明） |
| 應用接入成本 | 改一個環境變數（API 網址＋金鑰）即可 |
| 可用率（上課與組會時段） | ≥ 99% |
| 每位使用者的用量可查詢 | 100% 請求有歸屬 |

### 1.4 使用者

| 角色 | 需要什麼 | 權限 |
|---|---|---|
| 教授 | 看全局用量、核准產學成員、審稽核 | 全部模型、全部專案、稽核唯讀 |
| 碩博生 | 開發 Agent、RAG、批次任務；OpenCode 日常使用 | 全部研究模型、自己的專案與所屬產學專案 |
| 專題生 | OpenCode、對話、課程相關 RAG | 研究模型、公開專案；無產學 |
| 產學成員 | 在隔離工作區用模型處理企業資料 | 只有該產學專案、只有地端模型 |
| 應用服務帳號 | VoxLink、NoteDistill、STATAI、排程器 | 固定模型清單、固定配額 |

### 1.5 範圍

**包含**：推論服務、API 閘道、金鑰與角色、佇列與排程、用量與 GPU 監控、稽核日誌、RAG 共用元件（向量庫、嵌入模型）、OpenCode 與 LangChain 的標準接法、與 OMNIS Portal 的整合。

**不包含（這一期）**：模型微調訓練、多機分散式推論、對外公開服務、語音與 OCR 本身（它們是客戶端）。

### 1.6 限制與假設

| 假設 | 說明 | 若不成立 |
|---|---|---|
| 一台實體主機，GPU 直通給一個 VM | 和 Portal、VoxLink 等 VM 同一台 | 多 GPU 或多主機見 3.9 |
| 顯卡 24 GB（例如 RTX 4090／3090） | 主力模型跑 32B 的 4-bit 量化 | 48 GB 可跑 32B 8-bit 或 70B 4-bit；見 3.3 的模型表 |
| 內網為主、透過 Portal 存取 | 不開公網 | 外網需求另加 VPN，不改架構 |
| 使用者 ≤ 30 人、同時對話 ≤ 8 人 | 單卡 continuous batching 夠用 | 超過改雙卡或加第二台 |

### 1.7 主要風險

| 風險 | 影響 | 對策 |
|---|---|---|
| 顯存不足同時跑主模型＋嵌入＋Whisper | 互相 OOM | 嵌入與 Whisper 走小模型或 CPU；排程器限制同時載入數（3.8） |
| 產學資料外流 | 合作中止 | 閘道層白名單＋網路層封鎖出口＋稽核（3.7） |
| 單點故障 | 全部應用停擺 | 推論服務無狀態、Compose 自動重啟、模型檔備份；第二期再談高可用 |
| 開源模型授權 | 產學商用受限 | 模型表標註授權（3.3），產學只用允許商用的 |

---

## 2. PRD：產品需求（PM）

### 2.1 功能需求

| 編號 | 需求 | 優先 |
|---|---|---|
| FR1 | 提供 OpenAI 相容 API：`/v1/chat/completions`（含串流）、`/v1/embeddings`、`/v1/models` | 必要 |
| FR2 | 每位使用者與每個應用一把虛擬金鑰，金鑰綁定角色、專案、可用模型清單、配額 | 必要 |
| FR3 | 以 OIDC 登入 Portal 後可自助建立／撤銷自己的金鑰 | 必要 |
| FR4 | 產學專案金鑰只允許標記為「地端」的模型；請求雲端模型直接拒絕並記錄 | 必要 |
| FR5 | 每個請求記錄：時間、使用者、專案、模型、輸入／輸出 Token、延遲、狀態、來源應用 | 必要 |
| FR6 | 用量儀表板：依使用者、專案、模型、日／週／月彙總；GPU 使用率、顯存、溫度即時圖 | 必要 |
| FR7 | 任務佇列：批次工作（轉錄、蒸餾、報告）排隊執行，支援優先權、重試、取消、進度查詢 | 必要 |
| FR8 | 互動對話優先於批次：批次工作在互動高峰自動降速或暫停 | 必要 |
| FR9 | 模型註冊表：列出可用模型、量化、顯存需求、授權、是否地端、現役／備用／停用 | 必要 |
| FR10 | 模型熱切換：管理者可載入／卸載模型，不重啟閘道 | 應該 |
| FR11 | 共用 RAG 元件：嵌入 API、向量庫、每個專案獨立 collection | 必要 |
| FR12 | OpenCode 一鍵設定：提供設定檔範本，填金鑰即可用 | 必要 |
| FR13 | LangChain／LangGraph 範本專案：工具呼叫、MCP 工具掛載、串流輸出 | 應該 |
| FR14 | MCP 工具伺服器註冊：由 SYSTEM-04 市集掛載，Agent 可用 | 可以 |
| FR15 | Portal 對話視窗直接打閘道，依登入身分帶金鑰 | 必要 |
| FR16 | 各服務提供 `/omnis.json` 清單給 Portal（後台網址、版本、健康度） | 應該 |
| FR17 | 稽核查詢：教授可依專案、人、時間查請求紀錄；產學專案的提示內容可選擇「只存雜湊」 | 必要 |
| FR18 | 可選接雲端模型（預設關閉），開啟時僅限非產學專案且需教授核准 | 可以 |

### 2.2 非功能需求

| 編號 | 需求 |
|---|---|
| NFR1 | 互動對話 P95 首字延遲 < 2 秒、≥ 15 token/s（32B 4-bit、單卡 24 GB） |
| NFR2 | 同時 8 個互動對話不降到 8 token/s 以下 |
| NFR3 | 所有服務容器化，一個 `docker compose up -d` 可在新 VM 重建 |
| NFR4 | 設定與密鑰只放環境變數／密鑰檔，不進 git |
| NFR5 | 稽核日誌保存 ≥ 1 年，不可被一般使用者修改 |
| NFR6 | 產學流量在網路層（VM 防火牆）就封鎖對外出口，不只靠應用層 |
| NFR7 | 任一服務當掉自動重啟；主機重開後 5 分鐘內恢復服務 |
| NFR8 | 模型檔、向量庫、稽核庫每日備份到 NAS |
| NFR9 | 所有介面與文件用繁體中文 |
| NFR10 | 監控資料保存 30 天，用量彙總永久 |
| NFR11 | API 與 OpenAI 規格相容，客戶端不需特製 SDK |
| NFR12 | 新模型加入到可被應用使用，不超過 30 分鐘人工操作 |

### 2.3 介面目標

- **OpenCode**：使用者唯一要做的是把範本設定檔放到 `~/.config/opencode/`，填入金鑰。模型清單由 `/v1/models` 自動帶出。
- **Portal 對話視窗**（TOOL-01 應用頁）：選專案 → 對話；專案對應閘道上的「專案標籤」與 system 提示。
- **管理後台**：用閘道自帶的管理介面（金鑰、模型、配額）＋ Grafana（用量與 GPU），不自己做前端。
- **程式介面**：Python 用 `openai` 官方套件直接指到閘道；LangChain 用 `ChatOpenAI(base_url=...)`。

### 2.4 技術假設（PM 給 Architect 的邊界）

- 推論引擎優先 vLLM（吞吐與 continuous batching），llama.cpp／Ollama 作為小模型與開發機備援。
- 閘道用現成的 LiteLLM Proxy，不自寫（它已有虛擬金鑰、配額、模型路由、日誌、OpenAI 相容）。
- 身分用 OIDC 單一來源（Authentik），Portal、閘道、Grafana 都接它。
- 佇列用 Redis；排程器自寫一小段 Python（它要懂顯存，現成工具不懂）。
- 監控 Prometheus＋Grafana＋NVIDIA DCGM exporter。
- 資料庫 PostgreSQL（閘道日誌、稽核、排程狀態）＋ Qdrant（向量）。

### 2.5 Epic 清單

| Epic | 名稱 | 目的 |
|---|---|---|
| E1 | 推論基礎 | 一台 VM 上跑起主模型與嵌入模型，有 OpenAI 相容 API |
| E2 | 閘道與金鑰 | 所有流量經閘道，金鑰、角色、配額、模型白名單 |
| E3 | 身分與角色 | OIDC 登入、四種角色、Portal 自助金鑰 |
| E4 | 觀測 | 請求日誌、用量儀表板、GPU 監控、告警 |
| E5 | 佇列與排程 | 批次任務排隊、優先權、顯存感知 |
| E6 | 產學隔離與稽核 | 網路封鎖、模型白名單、稽核查詢、提示雜湊 |
| E7 | 客戶端標準化 | OpenCode 範本、LangChain 範本、MCP 掛載 |
| E8 | OMNIS 整合 | `/omnis.json`、Portal 對話視窗、健康度 |

### 2.6 Stories（SM）

每個 Story 的驗收條件寫成「可以直接測」的句子。

**E1 推論基礎**

- S1.1 建 `vm-llm`：GPU 直通、驅動、Docker、nvidia-container-toolkit。驗收：`nvidia-smi` 在容器內看得到卡。
- S1.2 vLLM 跑主模型（見 3.3 模型表的 M1），開 `/v1`。驗收：`curl /v1/chat/completions` 串流回覆，首字 < 2 秒。
- S1.3 嵌入模型服務（bge-m3）。驗收：`/v1/embeddings` 回 1024 維向量，100 筆 < 1 秒。
- S1.4 Ollama 備援：同一組 OpenAI 相容 API 跑小模型（7B～14B）。驗收：vLLM 關閉時閘道可切到 Ollama。
- S1.5 模型檔放 NAS 掛載，VM 重建不用重抓。驗收：重建 VM 後 10 分鐘內服務恢復。

**E2 閘道與金鑰**

- S2.1 部署 LiteLLM Proxy，後端接 vLLM、Ollama、嵌入。驗收：`/v1/models` 列出三個以上模型。
- S2.2 模型別名：`lab-chat`（主力）、`lab-chat-small`、`lab-embed`；應用只用別名。驗收：換後端模型，應用不改設定仍可用。
- S2.3 虛擬金鑰：每把金鑰帶 `user`、`team`（專案）、`models`、`max_budget`、`rpm`。驗收：超配額回 429 並記錄。
- S2.4 模型標籤 `local=true/false`；產學專案 team 只允許 `local=true`。驗收：產學金鑰請求雲端別名回 403。
- S2.5 閘道日誌落 PostgreSQL。驗收：每個請求一列，含 Token 與延遲。

**E3 身分與角色**

- S3.1 部署 Authentik（OIDC），建四個群組對應四種角色。驗收：用實驗室帳號登入 Portal。
- S3.2 Portal 登入後顯示「我的金鑰」：建立、撤銷、看用量。驗收：新成員 5 分鐘內拿到可用金鑰。
- S3.3 產學專案成員由教授在 Authentik 核准加入群組。驗收：未核准者看不到產學專案。
- S3.4 Grafana、LiteLLM 後台都用同一 OIDC 登入。驗收：一次登入三處可用。

**E4 觀測**

- S4.1 Prometheus 收 vLLM、LiteLLM、DCGM、node 指標。驗收：Grafana 看得到 token/s、顯存、GPU 溫度。
- S4.2 用量儀表板：依人／專案／模型／日週月。驗收：教授可以回答「上週誰用最多」。
- S4.3 告警：GPU 溫度 > 85°C、顯存 > 95%、閘道 5xx 比例 > 5%、佇列積壓 > 50 → 推播到 SYSTEM-05 通知中樞。驗收：模擬故障 2 分鐘內收到通知。
- S4.4 對應 OMNIS SYSTEM-01 的 `/omnis.json`：提供後台網址與健康度。驗收：Portal SYSTEM-01 頁看到連結。

**E5 佇列與排程**

- S5.1 Redis 佇列 + worker：任務型別（轉錄、蒸餾、報告、嵌入批次），每型別一個佇列。驗收：送 10 個任務依序完成、可查進度。
- S5.2 優先權：互動 > 課程相關批次 > 財經報告 > 其他。驗收：互動請求進來時批次 worker 讓出。
- S5.3 顯存感知：排程器查 DCGM 顯存，低於門檻不啟動需要 GPU 的批次（Whisper、嵌入大批）。驗收：顯存 90% 時批次等待而非 OOM。
- S5.4 任務 API：`POST /jobs`、`GET /jobs/{id}`、`DELETE /jobs/{id}`，失敗自動重試 3 次。驗收：VoxLink 用它送轉錄。
- S5.5 定時觸發交給 SYSTEM-05（排程中樞）呼叫 `/jobs`。驗收：每日財經報告 06:00 自動入列。

**E6 產學隔離與稽核**

- S6.1 `vm-llm` 防火牆：預設拒絕對外連線，只放行 NAS、監控、閘道。驗收：容器內 `curl https://api.openai.com` 失敗。
- S6.2 產學專案各自的向量 collection 與檔案目錄，存取由金鑰 team 決定。驗收：A 專案金鑰查不到 B 專案 collection。
- S6.3 稽核庫：請求紀錄另抄一份到唯讀表，產學專案提示內容只存 SHA-256 與長度。驗收：教授查得到「誰、何時、用什麼模型」，但看不到企業內容。
- S6.4 稽核報表：每月自動產出各產學專案的使用摘要。驗收：PDF／Markdown 寄到教授信箱。

**E7 客戶端標準化**

- S7.1 OpenCode 設定檔範本（放 Portal TOOL-01 下載區）。驗收：新電腦 3 分鐘內可用。
- S7.2 LangChain／LangGraph 範本 repo：串流、工具呼叫、MCP 掛載、追蹤。驗收：`python main.py` 跑通一個查天氣的 Agent（工具為假）。
- S7.3 Python／JS 的最小接入範例寫進 Portal 應用頁。驗收：十行內可呼叫。
- S7.4 MCP 工具伺服器範本與註冊方式（對應 SYSTEM-04）。驗收：一個 MCP 工具可被 OpenCode 與 LangChain 共用。

**E8 OMNIS 整合**

- S8.1 閘道提供 `/omnis.json`：後台、API 文件、版本、現役模型、健康度。驗收：Portal TOOL-01 頁讀到真資料並移除 sample。
- S8.2 Portal 對話視窗帶登入者金鑰、專案標籤。驗收：對話在用量儀表板看得到歸屬。
- S8.3 對帳表 TOOL-01 補上負責人、入口；狀態改「運作中」。驗收：Portal 待補數減少 2。

---

## 3. Architecture（Architect）

### 3.1 總覽

```mermaid
flowchart LR
  subgraph Clients[客戶端]
    OC[OpenCode]
    PT[Portal 對話視窗]
    LC[LangChain / LangGraph Agent]
    APPS[VoxLink · NoteDistill · STATAI · 財經報告]
  end

  subgraph VMLLM[vm-llm（GPU 直通，對外出口封鎖）]
    GW[LiteLLM 閘道<br/>金鑰 · 配額 · 路由 · 日誌]
    VL[vLLM<br/>主模型 M1]
    OL[Ollama<br/>小模型 / 備援]
    EM[嵌入服務<br/>bge-m3]
    SCH[排程器 + Worker<br/>Redis 佇列 · 顯存感知]
    QD[(Qdrant 向量庫)]
    PG[(PostgreSQL<br/>日誌 · 稽核 · 任務)]
    RD[(Redis)]
  end

  subgraph Shared[共用服務（其他 VM）]
    AUTH[Authentik OIDC]
    MON[Prometheus + Grafana + DCGM]
    NAS[(NAS：模型檔 · 備份)]
    NOTI[SYSTEM-05 排程通知中樞]
  end

  OC --> GW
  PT --> GW
  LC --> GW
  APPS --> GW
  APPS --> SCH
  GW --> VL
  GW --> OL
  GW --> EM
  GW --> PG
  SCH --> RD
  SCH --> GW
  SCH --> PG
  LC --> QD
  APPS --> QD
  AUTH -. 登入 .-> PT
  AUTH -. 登入 .-> GW
  MON -. 抓指標 .-> VMLLM
  MON --> NOTI
  NAS --> VL
  NOTI --> SCH
```

一句話：**所有模型流量都經過 LiteLLM 閘道**；批次工作經過排程器；兩者都寫同一個 PostgreSQL，監控從外面看進來。

### 3.2 技術棧與決策

| 層 | 選擇 | 為什麼 | 替代方案 |
|---|---|---|---|
| 推論引擎 | vLLM | continuous batching、PagedAttention，多使用者同時對話吞吐最好；OpenAI 相容 | SGLang（吞吐相近，生態較新）；TGI |
| 小模型／備援 | Ollama | 零設定、GGUF、可 CPU 卸載；開發機也能跑同一套 | llama.cpp server 直接跑 |
| 嵌入 | bge-m3（經 vLLM 或 TEI） | 中英混合表現好、1024 維、開源商用可 | nomic-embed、multilingual-e5 |
| API 閘道 | LiteLLM Proxy | 現成的虛擬金鑰、team／配額、模型別名與路由、日誌落庫、OpenAI 相容、可接 OIDC | Kong + 自寫插件（太重）；自寫 FastAPI（重造輪子） |
| 身分 | Authentik | 自架 OIDC、群組即角色、介面友善 | Keycloak（功能多但設定重） |
| 佇列 | Redis + RQ | 簡單、夠用、可看進度 | Celery（功能多）；Temporal（太重） |
| 排程器 | 自寫 Python 小服務 | 需要讀 DCGM 顯存決定放不放任務，現成工具不懂 GPU | Slurm（研究所常用，但對 Web 應用太重） |
| 向量庫 | Qdrant | 單機快、collection 隔離、payload 過濾、Docker 一行 | pgvector（省一個服務，量大較慢） |
| 關聯庫 | PostgreSQL 16 | LiteLLM 原生支援；稽核與任務狀態共用 | — |
| 監控 | Prometheus + Grafana + DCGM exporter + node exporter | vLLM 與 LiteLLM 都原生吐 Prometheus 指標 | — |
| 容器 | Docker Compose | 一台 VM，Compose 夠；K8s 留給第二期 | K8s（多機時再上） |
| Agent 框架 | LangChain + LangGraph | 使用者已指定；LangGraph 處理多步與狀態 | — |
| 工具協定 | MCP | OpenCode 與 LangChain 都能掛，對應 SYSTEM-04 市集 | — |
| 轉錄 | faster-whisper（由 VoxLink 擁有） | 本平台只負責排程它，不擁有它 | — |

### 3.3 模型註冊表（第一期）

| 代號 | 模型 | 量化 | 顯存 | 用途 | 地端 | 授權 | 狀態 |
|---|---|---|---|---|---|---|---|
| M1 `lab-chat` | Qwen3-32B | AWQ 4-bit | 約 20 GB | 主力對話、Agent、蒸餾 | 是 | Apache-2.0 | 現役 |
| M2 `lab-chat-small` | Qwen3-14B | GGUF Q5 | 約 11 GB | 顯存吃緊、批次摘要 | 是 | Apache-2.0 | 備用 |
| M3 `lab-embed` | bge-m3 | FP16 | 約 2 GB | 嵌入 | 是 | MIT | 現役 |
| M4 `lab-code` | Qwen2.5-Coder-14B | AWQ 4-bit | 約 10 GB | OpenCode 程式補全（可與 M2 擇一載入） | 是 | Apache-2.0 | 評估 |
| M5 `cloud-*` | （外部供應商） | — | 0 | 非產學、教授核准 | 否 | 依供應商 | 預設關閉 |

顯卡 24 GB 時：M1 + M3 常駐（約 22 GB），M2／M4 只在 M1 卸載時載入。顯卡 48 GB 時：M1 可改 8-bit，M3、M4 同時常駐。80 GB：M1 換 70B 4-bit。

### 3.4 元件職責

| 元件 | 職責 | 不負責 |
|---|---|---|
| LiteLLM 閘道 | 驗金鑰、查配額、依別名路由、寫請求日誌、吐指標、攔產學雲端請求 | 推論本身、排程 |
| vLLM／Ollama | 推論 | 身分、記帳 |
| 嵌入服務 | `/v1/embeddings` | 向量儲存 |
| 排程器 | 收任務、排隊、看顯存、派 worker、回報進度、失敗重試 | 任務內容（由各應用的 worker 實作） |
| Worker（各應用） | 實際跑轉錄、蒸餾、報告；呼叫閘道取得模型 | 排程 |
| Qdrant | 向量 collection（每專案一個） | 文件原檔 |
| PostgreSQL | 閘道日誌、稽核唯讀表、任務表、金鑰 | — |
| Authentik | 登入、群組、OIDC token | 金鑰（金鑰在閘道） |
| Prometheus／Grafana | 指標、儀表板、告警規則 | 日誌全文 |

### 3.5 資料模型（核心表）

```
users(id, oidc_sub, name, role[professor|grad|undergrad|industry], created_at)
teams(id, key, name, kind[research|industry|course], local_only bool, approved_by)
team_members(team_id, user_id, joined_at)
api_keys(id, hash, user_id, team_id, models[], max_budget, rpm, expires_at, revoked_at)   -- 由 LiteLLM 管理
request_log(id, ts, key_id, user_id, team_id, model_alias, backend_model, prompt_tokens, completion_tokens, latency_ms, status, source_app)   -- LiteLLM 寫
audit_log(id, ts, user_id, team_id, model_alias, prompt_sha256, prompt_len, status)   -- 觸發器自 request_log 抄入，唯讀
jobs(id, kind, team_id, requested_by, priority, status[queued|running|done|failed|cancelled], payload_json, progress, attempts, created_at, started_at, finished_at, error)
models(alias, backend, name, quant, vram_gb, local bool, license, status[active|standby|retired], loaded bool)
```

### 3.6 API

| 路徑 | 誰提供 | 說明 |
|---|---|---|
| `POST /v1/chat/completions`、`/v1/embeddings`、`GET /v1/models` | 閘道 | OpenAI 相容，所有客戶端用這個 |
| `POST /jobs`、`GET /jobs/{id}`、`DELETE /jobs/{id}`、`GET /jobs?team=` | 排程器 | 批次任務 |
| `GET /omnis.json` | 閘道、排程器、監控各一份 | 給 Portal 的清單：後台、文件、版本、健康度、現役模型 |
| `GET /metrics` | 每個服務 | Prometheus |
| `GET /healthz` | 每個服務 | Compose 健康檢查 |

客戶端接法：

```python
from openai import OpenAI
client = OpenAI(base_url="https://llm.lab.local/v1", api_key="sk-...")
r = client.chat.completions.create(model="lab-chat", messages=[{"role": "user", "content": "你好"}], stream=True)
```

```python
from langchain_openai import ChatOpenAI
llm = ChatOpenAI(base_url="https://llm.lab.local/v1", api_key="sk-...", model="lab-chat", streaming=True)
```

### 3.7 安全與產學隔離（三道鎖）

1. **網路層**：`vm-llm` 防火牆預設拒絕所有對外連線（只放行 NAS、監控、Authentik）。就算應用層出錯，資料也出不去。
2. **閘道層**：產學 team 的金鑰 `models` 只含 `local=true` 的別名；雲端別名請求回 403 並進稽核。
3. **資料層**：每個產學專案獨立 Qdrant collection 與檔案目錄；稽核表對產學專案只存提示的 SHA-256 與長度，不存內容。

其他：金鑰只顯示一次、可設到期；所有服務走內網 HTTPS（內部 CA）；Compose 的 `.env` 與密鑰檔不進 git；稽核表用資料庫觸發器寫入、應用帳號無 UPDATE／DELETE 權限。

### 3.8 排程與顯存策略

- 佇列：`interactive`（閘道直通，不排隊）、`course`（轉錄、蒸餾）、`report`（財經）、`bulk`（大批嵌入）。
- 優先權：interactive > course > report > bulk。Worker 每次取任務前查 DCGM 顯存與閘道近一分鐘互動請求數；互動高峰（> 4 個進行中）時 bulk 暫停、report 降為單 worker。
- 顯存門檻：可用顯存 < 3 GB 不啟動需 GPU 的任務（Whisper 大模型、嵌入大批）。
- 模型載入互斥：M2／M4 要載入時必須先卸載 M1，由排程器協調並在 Portal 顯示「模型切換中」。
- 失敗：重試 3 次（指數退避），仍失敗進 `failed` 並通知提交者。

### 3.9 部署拓樸

```
實體主機
├── vm-portal      OMNIS Portal（靜態）、Authentik、Prometheus、Grafana
├── vm-llm         GPU 直通；LiteLLM、vLLM、Ollama、嵌入、排程器、Redis、Qdrant、PostgreSQL
├── vm-voxlink     faster-whisper worker（向排程器領任務）
└── NAS            模型檔、向量庫快照、PostgreSQL 備份、逐字稿與筆記
```

`vm-llm` 的 `docker-compose.yml` 服務：`litellm`、`vllm`、`ollama`、`embed`、`scheduler`、`worker-distill`、`worker-report`、`redis`、`qdrant`、`postgres`、`dcgm-exporter`、`node-exporter`。所有服務 `restart: unless-stopped`、有 `healthcheck`。

擴充路線：
- 第二張卡：vLLM `--tensor-parallel-size 2` 跑更大模型，或第二個 vLLM 實例專跑批次。
- 第二台主機：閘道加一個後端即可，應用不用改；排程器加「主機」維度。
- 真的需要高可用時再上 K8s，Compose 的服務定義可以直接轉。

### 3.10 監控與告警

| 指標 | 來源 | 告警門檻 |
|---|---|---|
| GPU 使用率、顯存、溫度、功耗 | DCGM exporter | 溫度 > 85°C；顯存 > 95% 持續 5 分鐘 |
| token/s、首字延遲、進行中請求、排隊請求 | vLLM `/metrics` | P95 首字 > 3 秒持續 5 分鐘 |
| 請求數、錯誤率、延遲、每人每專案 Token | LiteLLM `/metrics` + PostgreSQL | 5xx > 5%；單日用量超過配額 80% |
| 佇列長度、任務失敗率、等待時間 | 排程器 `/metrics` | 積壓 > 50；失敗率 > 10% |
| 磁碟、記憶體、CPU | node exporter | 磁碟 > 85% |

告警統一送 SYSTEM-05 通知中樞再推播。

### 3.11 與 OMNIS 的整合

| OMNIS 應用 | 這裡提供 |
|---|---|
| TOOL-01 地端 LLM | `/omnis.json`：後台（LiteLLM UI）、API 文件、現役模型清單（對應 Portal 的「版本」區塊）、OpenCode 設定檔下載、健康度 |
| SYSTEM-01 監控分析 | Grafana 儀表板連結、告警狀態 |
| SYSTEM-02 權限系統 | Authentik 群組即角色；金鑰的 team 即專案 |
| SYSTEM-03 算力排程 | 排程器的後台與佇列狀態 |
| SYSTEM-06 產學隔離與稽核 | 稽核查詢頁、每月報表 |
| TOOL-02 聲鏈、LEARNING-01 蒸餾、WEBAPP-03 財經 | 它們是 worker 與客戶端，透過 `/jobs` 與 `/v1` 使用本平台 |

### 3.12 測試策略

- **合約測試**：對閘道跑 OpenAI 相容測試集（chat、stream、embeddings、models）。
- **權限測試**：四種角色各一把金鑰，矩陣驗證可用模型與專案；產學金鑰打雲端別名必須 403。
- **隔離測試**：在 `vm-llm` 容器內對外 `curl` 必須失敗。
- **負載測試**：8 個併發串流對話 10 分鐘，記錄 P95 首字與 token/s（NFR1、NFR2）。
- **排程測試**：同時送 20 個批次＋4 個互動，互動延遲不得超過基準 1.5 倍。
- **災難演練**：關掉 vLLM 容器 → 閘道切 Ollama；重開主機 → 5 分鐘內全部 `healthy`。

### 3.13 開發順序（Sprint 建議，每個 Sprint 兩週）

| Sprint | 內容 | 可展示的結果 |
|---|---|---|
| 1 | E1 推論基礎、E2 的 S2.1～S2.2 | OpenCode 能連上 `lab-chat` 對話 |
| 2 | E2 其餘、E3 | 每個人有自己的金鑰，產學金鑰被擋雲端 |
| 3 | E4、E8 的 S8.1 | Grafana 看得到誰用多少；Portal TOOL-01 頁讀真資料 |
| 4 | E5 | VoxLink 轉錄排隊跑，互動不卡 |
| 5 | E6、E7 | 稽核查詢、OpenCode／LangChain 範本、MCP 掛載 |
| 6 | 負載與災難演練、文件、E8 收尾 | 對帳表 TOOL-01 轉「運作中」 |

---

## 4. 待決定（Open Questions）

| # | 問題 | 影響 | 建議 |
|---|---|---|---|
| Q1 | 顯卡型號與張數 | 模型表與是否雙卡 | 先確認 `nvidia-smi` 結果，填進 1.6 |
| Q2 | 要不要開雲端模型（FR18） | 閘道設定、稽核 | 第一期關閉，有需求再由教授核准 |
| Q3 | Authentik 帳號來源：自建還是接學校 Google／Microsoft | E3 範圍 | 自建先上，之後可加社群登入 |
| Q4 | 稽核日誌保存年限與誰能看 | NFR5、S6.3 | 1 年、教授與指定管理者 |
| Q5 | 網域與憑證（`llm.lab.local`） | HTTPS | 內部 CA 自簽，Portal 統一發放根憑證 |
| Q6 | NAS 型號與掛載方式（NFS／SMB） | S1.5、備份 | NFS 給 Linux VM |
| Q7 | 財經報告與蒸餾各自每天的批次量 | 排程器門檻、是否要第二張卡 | 先估：每日 10 場轉錄、5 份蒸餾、1 份報告 |

## 5. PO 檢核清單

- [ ] 1.6 的硬體假設已用實際 `nvidia-smi` 更新
- [ ] 每條 FR 都能對到至少一個 Story，每個 Story 都有可測驗收條件
- [ ] NFR1／NFR2 的數字有負載測試腳本對應（3.12）
- [ ] 產學隔離三道鎖（3.7）各有一個測試（3.12）
- [ ] 沒有任何密鑰、帳號、內網 IP 寫進這份文件或 repo
- [ ] 模型授權（3.3）逐一確認可用於產學商用
- [ ] Q1～Q7 至少 Q1、Q2、Q5 有答案才開始 Sprint 1
- [ ] 文件更新後同步 Portal 的 TOOL-01 內容檔（下載、後台、版本）

## 6. 名詞

| 名詞 | 白話 |
|---|---|
| OpenAI 相容 API | 用 OpenAI 的請求格式，但打到自己的伺服器；所有工具都認得 |
| 閘道（Gateway） | 門口的櫃台：驗證你是誰、能用什麼、記帳，再把請求轉給後面的模型 |
| 虛擬金鑰 | 閘道發的通行證，綁人、專案、可用模型與額度 |
| continuous batching | 推論引擎把很多人的請求併在一起算，GPU 不閒著 |
| 量化（4-bit、AWQ、GGUF） | 把模型壓小以塞進顯存，速度換一點準度 |
| DCGM | NVIDIA 的 GPU 監控工具，報顯存、溫度、使用率 |
| OIDC | 單一登入的標準，一組帳號登入所有服務 |
| MCP | 讓模型呼叫工具的通用協定，OpenCode 與 LangChain 都支援 |
| `/omnis.json` | 每個服務給 Portal 的自我介紹：後台在哪、版本、健康度 |
