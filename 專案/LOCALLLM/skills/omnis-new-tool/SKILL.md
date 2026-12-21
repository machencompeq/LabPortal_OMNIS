---
name: omnis-new-tool
description: 要替 Agent 新增工具、外掛、MCP 伺服器或 Skill 時使用，說明該選哪一種和怎麼寫。
---
先選種類：
- 只是「教模型怎麼做」：寫 Skill。一個資料夾加一份 `SKILL.md`，不用寫程式。
- 要給 Agent 服務多一個動作，程式在我們手上：寫外掛（`agent/plugins/<名稱>/`）。
- 工具要同時給 OpenCode 和 Agent 服務用，或是別人寫好的：用 MCP。

每個工具都要標 `effect`：
- `read` 只讀。
- `write` 會改東西，每次都要人核准。
- `exec` 跑指令，要人核准，而且只能跑白名單。
- `web` 只讀公開網頁。使用者打開「連網」才看得到，手動模式要核准。
- `network` 其他連外，只有管理者能用，產學專案用不到。

寫完一定要附測試：正常情況、路徑跑出工作區、缺參數。
範例看 `references/plugin-example.md`。
