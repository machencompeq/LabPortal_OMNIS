# GPU 與模型使用規則（所有專案都要照做）

更新：2026-12-14

實驗室只有一張 GPU：主機 DESKTOP-UM87FMH 的 RTX 5060 Ti 16 GB。這張卡同時接螢幕，閒置時就用掉約 1.3 GB。主機另有 i7-14700F（28 執行緒）與 32 GB RAM，其中 VMware 的正式站 VM（CardLearn、EEClass、OMNIS）約佔 12 GB。

任何專案要用 GPU、要呼叫 LLM、或要加定時工作，先讀這份，再到 `../../Scheduler/docx/排程總表.md` 登記時段。

## 1. 優先順序

| 等級 | 誰 | 用什麼 | 規則 |
|---|---|---|---|
| P0 互動 | Portal 對話窗、OpenCode、NoteDistill 互動問答 | Ollama（GPU） | 隨時可用。其他人都要讓它 |
| P1 課程批次 | VoxLink 定稿轉錄（Qwen3-ASR-1.7B） | 自己載模型到 GPU | 只在 GPU 空著時用；LLM 一來就讓出（見第 3 節） |
| P2 LLM 批次 | NoteDistill 批次蒸餾、MarketReport、STATAI | Ollama（GPU） | 一次只送 1 個請求；用預設模型，不要來回換模型；大量工作排在 00:00–07:00 |
| P3 大量 | 知識庫向量（bge-m3）、OCR 批次 | CPU | 不上 GPU |
| 即時 CPU | VoxLink 即時預覽（Whisper small） | CPU 4 執行緒 | 永遠不碰 GPU |

## 2. LLM 一律走 Ollama

- 各專案不得自己把 LLM 載到 GPU。要用 LLM 就呼叫主機的 Ollama（OpenAI 相容 `/v1`）。
- Ollama 設定在 `../../LOCALLLM/host/start-ollama.ps1`：顯卡上同時只放 1 個模型（`OLLAMA_MAX_LOADED_MODELS=1`），同一模型同時 2 個請求，上下文 16K，KV cache 用 q8_0，預留 1 GiB 給桌面，閒置 30 分鐘卸載。
- 換模型要等幾秒卸載與載入。批次工作固定用一個模型，避免和互動使用者搶著換。

## 3. 自己載模型到 GPU 的工作（目前只有 VoxLink 定稿轉錄）

每個這類工作都要做到下面 5 點：

1. **申報顯存**：程式裡寫明需要多少 MiB（實測值，不是估的）。
2. **開工前檢查**：Ollama `/api/ps` 沒有載入任何模型，而且整張卡剩餘顯存 ≥ 需要量 + 1 GiB。不符合就改用 CPU 或排隊等。
3. **全主機一次一個**：開工前取得檔案鎖 `%LOCALAPPDATA%\ComputeQueue\gpu-batch.lock`，做完才放。拿不到鎖就等或改 CPU。
4. **分段做、段與段之間再檢查**：每段最多 3 分鐘音檔（或同等工作量）。段落之間若發現 Ollama 載入了模型，就卸載自己的模型，剩下的改用 CPU 或暫停，不得硬撐。
5. **做完立刻釋放**：卸載模型、清空 CUDA 快取，顯存還給 LLM。

不能分段的工作不准上 GPU，只能用 CPU。

## 4. 模型來源（資安）

- 只從官方來源下載：Ollama 官方 library；Hugging Face 只用原作者組織（例如 `Qwen/`、`openai/`、`google/`），不用第三方轉存。
- 權重只收 `safetensors`、GGUF、CTranslate2 的 `model.bin`（純權重格式）。不收 PyTorch 的 `pytorch_model.bin`、`.pt`、`.pkl` 這類 pickle 格式，它們載入時可以執行程式。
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
| Whisper small | VoxLink 即時預覽 | `Systran/faster-whisper-small` | CPU |

新增模型要先照第 4 節檢查，再加進這張表。
