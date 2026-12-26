# GPU 與模型使用規則（所有專案都要照做）

更新：2026-12-15（大任務優先、GPU 仲裁器、生圖）

實驗室只有一張 GPU：主機 DESKTOP-UM87FMH 的 RTX 5060 Ti 16 GB。這張卡同時接螢幕，閒置時就用掉約 1.3 GB。主機另有 i7-14700F（28 執行緒）與 32 GB RAM，其中 VMware 的正式站 VM（CardLearn、EEClass、OMNIS）約佔 12 GB。

任何專案要用 GPU、要呼叫 LLM、或要加定時工作，先讀這份，再到 `../../Scheduler/docx/排程總表.md` 登記時段。

## 1. 優先順序

2026-12-15 負責人決定：**大任務一開跑，LLM 就退讓**，讓大任務用整張卡、跑出最好效能。取代舊的「LLM 永遠優先」。

| 等級 | 誰 | 用什麼 | 規則 |
|---|---|---|---|
| 大任務 | 生圖（Z-Image-Turbo）、VoxLink 定稿轉錄（Qwen3-ASR-1.7B） | 自己載模型到 GPU | 向 GPU 仲裁器申請租約；拿到後 LLM 排隊等，做完立刻歸還（見第 3 節） |
| 互動 LLM | Portal 對話窗、OpenCode、NoteDistill 互動問答 | Ollama（GPU） | 沒有大任務時隨時可用；有大任務時排隊，Portal 顯示「顯卡忙，排第幾位」 |
| LLM 批次 | NoteDistill 批次蒸餾、MarketReport、STATAI | Ollama（GPU） | 一次只送 1 個請求；用預設模型，不要來回換模型；大量工作排在 00:00–07:00 |
| 大量 | 知識庫向量（bge-m3）、OCR 批次 | CPU | 不上 GPU |
| 即時 CPU | VoxLink 即時預覽（Whisper small） | CPU 4 執行緒 | 永遠不碰 GPU |

**GPU 仲裁器**（`../../LOCALLLM/host/gpu_gate.py`，由「Ollama 地端 LLM」排程的守門迴圈看顧）：
- 代理 `127.0.0.1:11436` → Ollama `11434`；對外通道接 11436。控制埠 `127.0.0.1:11437` 只給本機。
- 大任務 `POST /acquire {job, need_mib, wait_s}`：仲裁器暫停放行新的 LLM 生成請求 → 等正在生成的做完 → 卸載 Ollama 模型 → 確認剩餘顯存 ≥ need_mib → 發租約。同時只有一張租約，先來後到。
- 租約每 20 秒續約（`/heartbeat`），做完 `/release`。90 秒沒心跳或用超過 1 小時自動收回，LLM 不會被當掉的任務卡死。
- LLM 請求最多排 540 秒（NPM 讀取逾時是 600 秒），超過回 `gpu_busy`。串流請求排隊時每 10 秒收到 `: omnis-gpu-wait {...}` 心跳。
- Python 用 `../gpu_lease.py` 的 `with gpu_lease(job, need_mib) as lease:`；`GET /status` 看目前誰在用。

## 2. LLM 一律走 Ollama

- 各專案不得自己把 LLM 載到 GPU。要用 LLM 就呼叫主機的 Ollama（OpenAI 相容 `/v1`）。
- Ollama 設定在 `../../LOCALLLM/host/start-ollama.ps1`：顯卡上同時只放 1 個模型（`OLLAMA_MAX_LOADED_MODELS=1`），同一模型同時 2 個請求，上下文 16K，KV cache 用 q8_0，預留 1 GiB 給桌面，閒置 5 分鐘卸載。
- 換模型要等幾秒卸載與載入。批次工作固定用一個模型，避免和互動使用者搶著換。

## 3. 自己載模型到 GPU 的工作（大任務：生圖、VoxLink 定稿轉錄）

每個這類工作都要做到下面 5 點：

1. **申報顯存**：程式裡寫明需要多少 MiB（實測值，不是估的）。
2. **先拿租約**：用 `gpu_lease` 向仲裁器申請，拿到才上 GPU。仲裁器沒開（`gpu_lease` 回 None）時退回舊規則：Ollama `/api/ps` 沒有載入模型、剩餘顯存 ≥ 需要量 + 1 GiB 才可上 GPU。
3. **全主機一次一個**：仲裁器同時只發一張租約；另外照舊取得檔案鎖 `%LOCALAPPDATA%\ComputeQueue\gpu-batch.lock`，讓沒經過仲裁器的工作也不會撞在一起。
4. **分段做**：每段最多 3 分鐘音檔或 1 張圖，段與段之間續約；拿不到續約（租約被收回）就卸載模型停手。
5. **做完立刻釋放**：卸載模型、清空 CUDA 快取，再歸還租約，LLM 立刻恢復。

不能分段的工作不准上 GPU，只能用 CPU。

## 4. 模型來源（資安）

- 只從官方來源下載：Ollama 官方 library；Hugging Face 只用原作者組織（例如 `Qwen/`、`openai/`、`google/`），不用第三方轉存。
- 權重只收 `safetensors`、GGUF、CTranslate2 的 `model.bin`（純權重格式）。不收 PyTorch 的 `pytorch_model.bin`、`.pt`、`.pkl` 這類 pickle 格式，它們載入時可以執行程式。
- **例外：先洗乾淨再用**（負責人 2026-12-26 核准，以品質為主）。品質最好的模型只有 `.pth`、`.pt`、`.pkl`、`.task` 時，照下面做才能用：
  1. 只從官方來源下載，固定版本，記下每個檔案的 sha256。
  2. 在隔離的環境（另一個 venv、不連網、不碰正式資料）讀一次，只讀數字：`.pth`、`.pt` 用 `torch.load(..., weights_only=True)`；人體模型的 `.pkl` 只取出陣列，不載入它要的類別。讀不出來（一定要執行檔案裡的程式）就不用。
  3. 轉成 `safetensors` 或 `npz`，正式流程只載入轉好的檔案。原檔不放進正式流程的資料夾。
  4. 在第 5 節寫下模型名稱、來源、版本、原檔和轉好的檔案的 sha256、授權。
  - 研究用的程式（GitHub 上論文附的程式）同樣固定 commit、先讀過再跑、裝在自己的 venv，執行時離線。
- 只限非商用研究的授權：負責人已同意 Sapiens2、Qwen-Image-2.1-Turbo，以及 2026-12-26 同意的 FLAME、SMPL-X、MANO。用在這個實驗室的研究與教學，不拿去賣、不給外部商用。
- 不開 `trust_remote_code`。模型 repo 裡如果有 `.py` 檔就不用。
- 固定版本：Hugging Face 用 commit 編號，Ollama 用明確 tag。換版要重新檢查。
- 執行時離線：設 `HF_HUB_OFFLINE=1`，Ollama 只聽 `127.0.0.1`。模型執行時不得連網。
- Python 套件裝最少：例如 qwen-asr 用 `--no-deps` 安裝，不裝它示範用的 gradio、flask。

## 5. 目前已核准的模型

| 模型 | 用途 | 來源與版本 | 顯存 |
|---|---|---|---|
| `gpt-oss:20b` | LLM 預設：推理、英文、agent | Ollama library | 13–14 GB |
| `qwen3:14b` | LLM 中文 | Ollama library | 約 9.3 GB＋上下文 |
| `gemma4:12b` | LLM 看圖 | Ollama library | 約 7.6 GB＋上下文 |
| `bge-m3` | 知識庫向量 | Open WebUI 內建，CPU | 不用 GPU |
| Qwen3-ASR-1.7B | VoxLink 定稿轉錄 | `Qwen/Qwen3-ASR-1.7B` @ `7278e1e70fe206f11671096ffdd38061171dd6e5` | 和對齊器合計峰值 7.7 GB（60 秒段、2 段一批）；申報 9000 MiB |
| Qwen3-ForcedAligner-0.6B | VoxLink 時間戳 | `Qwen/Qwen3-ForcedAligner-0.6B` @ `c7cbfc2048c462b0d63a45797104fc9db3ad62b7` | 含在上一列 |
| Whisper large-v3-turbo | VoxLink 備援（LLM 佔用 GPU 時用 CPU 跑） | `mobiuslabsgmbh/faster-whisper-large-v3-turbo` | CPU |
| Z-Image-Turbo | 生圖（文字生圖，中英文字都能畫） | `Tongyi-MAI/Z-Image-Turbo` @ `f332072aa78be7aecdf3ee76d5c247082da564a6`，Apache-2.0，diffusers，只收 safetensors | 實測峰值 14409 MiB（1024×1024，text encoder 7877 MiB 先載先卸）；申報 14500 MiB。一張約 24 秒 |
| RealVisXL V5.0 ＋ skin texture LoRA | 生圖第二模型（寫實人像，Portal 生圖選項選「RealVisXL」） | `SG161222/RealVisXL_V5.0` @ `ac93e0dda1f6d448cae19bbfab8c5e720a5e48bc`（第三方微調，openrail++）；LoRA `MarkBW/detailed-skin-xl` @ `3607d12a452704be904d43d6d751f3848d2f5f7a`。**2026-12-17 負責人核准例外**：第三方權重，只收 safetensors、固定 commit、離線載入、載入前檢查無 pickle／.py | 實測峰值：文字生圖 11569 MiB、圖生圖 11150 MiB（896×1152，VAE 分塊）；申報 12000 MiB，程式以 `set_per_process_memory_fraction` 設硬上限，超過直接 OOM，不溢出到系統記憶體。文字生圖約 17 秒、圖生圖約 9–13 秒（30 步 × 重繪幅度） |
| Grounding DINO tiny＋SAM 2.1 tiny＋ViTMatte small | 3D 建模的去背（找人、粗的範圍、細到頭髮的透明度） | `IDEA-Research/grounding-dino-tiny` @ `a2bb814dd30d776dcf7e30523b00659f4f141c71`、`facebook/sam2.1-hiera-tiny` @ `de431c4043854a71d8101e17995dfe596bf101a5`、`hustvl/vitmatte-small-composition-1k` @ `6a58ad7646403c1df626fbd746900aec7361ea1d`，都是 Apache-2.0，只收 safetensors，transformers 內建、不帶程式碼 | 實測峰值 5,730 MiB（三個一起載）；申報 6,000 MiB。50 張約 60 到 80 秒 |
| Whisper small | VoxLink 即時預覽 | `Systran/faster-whisper-small` | CPU |

新增模型要先照第 4 節檢查，再加進這張表。
