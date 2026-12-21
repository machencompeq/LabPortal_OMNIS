# SKILLS / PLUGIN 包（LEARNING-02）

Skill 是一份教模型怎麼做事的說明，外掛是多給它一個動作。Agent 服務和 OpenCode 用同一套。

| 分類 | 放哪裡 | 誰寫的 |
|---|---|---|
| 自己寫的 | [LOCALLLM/skills](../LOCALLLM/skills/)，名稱用 `omnis-` 開頭 | 實驗室 |
| 開源的 | [LOCALLLM/skills-open](../LOCALLLM/skills-open/)，清單在 `清單.json` | 別人，固定在某一個版本 |

網頁在 Portal 的 `#/LEARNING-02`，由 `python 工具/開源skill.py` 產生，不要手改 `portal/content/LEARNING-02.js`。

## 風險等級

看它**能做到什麼**，不看內容在講什麼。程式在 `LOCALLLM/agent/omnis_agent/skill_risk.py`。

| 等級 | 意思 | 採用後 Agent 服務 | 採用後 OpenCode |
|---|---|---|---|
| 低 | 只有文字說明 | 直接能用 | 直接能用 |
| 中 | 附程式，或會叫模型跑指令 | 預設關，管理者打開 | 每次先問 |
| 高 | 會連外、裝套件、部署，或碰到金鑰與帳號 | 預設關，管理者打開 | 每次先問 |

等級只決定要不要多問一次。Skill 叫模型做的事，照樣要過 Agent 自己的權限與核准。
這是用文字比對的初步分級，抓不到刻意藏的東西，所以採用前一定要有人讀過。

## 採用一個開源的

1. `python 工具/開源skill.py 看 <代號>`，把 `SKILL.md` 讀過一次。
2. 負責人同意後，`python 工具/開源skill.py 採用 <代號>`。
3. commit，重建 Agent 服務；OpenCode 重跑 `install.ps1`。
4. 不要了就 `退回 <代號>`。

清單上沒有的，先在 `清單.json` 加一筆（`id`、`repo`、`path`、完整 `commit`、`授權`、`用途`、`狀態` 填「候選」），再跑 `檢查`。
只能複製 MIT 與 Apache-2.0 的，而且要附授權全文（工具會自動帶）；沒寫授權的不能放進這個公開 repo。
「大小」是載入後吃掉的上下文。地端模型只有 16K，超過 4K 的先不要用。

## 寫一個自己的

1. 開資料夾 `專案/LOCALLLM/skills/omnis-<名稱>/`，名稱用小寫英數與連字號。
2. 寫 `SKILL.md`。`description` 寫「什麼時候要用」，模型靠這句決定要不要載入：

   ```markdown
   ---
   name: omnis-weekly-report
   description: 要寫每週進度報告時使用。
   ---
   1. 先問這週是哪幾天。
   2. 讀專案的 git log，只列做完的事。
   3. 每件事寫：做了什麼、怎麼確認、下一步。
   ```

3. 內文控制在一頁內，長的資料放 `references/`，需要時才讀。
4. `python 工具/開源skill.py 頁面` 更新網頁，再跑 `python 工具/test_all.py`。

這個 repo 是公開的。跟公司、個人或產學資料有關的 Skill 不要放進來，留在自己電腦的 `~/.claude/skills`。
