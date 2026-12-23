/* SKILLS / PLUGIN 包（LEARNING-02）。由 工具/開源skill.py 產生，不要直接改 */
window.OMNIS_CONTENT = window.OMNIS_CONTENT || {};
window.OMNIS_CONTENT["LEARNING-02"] = {
 "sections": [
  {
   "kind": "records",
   "label": "自己寫的",
   "hint": "放在 專案/LOCALLLM/skills，Agent 與 OpenCode 都用得到",
   "items": [
    {
     "title": "omnis-commit",
     "path": [
      "實驗室自己寫的"
     ],
     "status": "使用中",
     "risk": "低",
     "size": "約 0.2K token",
     "tags": [
      "只有文字說明"
     ],
     "summary": "要 commit 或整理改動時使用。依實驗室規則檢查改動、寫繁體中文 commit 訊息。",
     "url": "https://github.com/machencompeq/LabPortal_OMNIS/blob/main/專案/LOCALLLM/skills/omnis-commit/SKILL.md"
    },
    {
     "title": "omnis-gpu",
     "path": [
      "實驗室自己寫的"
     ],
     "status": "使用中",
     "risk": "低",
     "size": "約 0.2K token",
     "tags": [
      "只有文字說明"
     ],
     "summary": "要寫會用到顯卡的程式，或遇到「顯卡忙」、排隊、模型載不進去時使用。",
     "url": "https://github.com/machencompeq/LabPortal_OMNIS/blob/main/專案/LOCALLLM/skills/omnis-gpu/SKILL.md"
    },
    {
     "title": "omnis-new-tool",
     "path": [
      "實驗室自己寫的"
     ],
     "status": "使用中",
     "risk": "低",
     "size": "約 0.3K token",
     "tags": [
      "只有文字說明"
     ],
     "summary": "要替 Agent 新增工具、外掛、MCP 伺服器或 Skill 時使用，說明該選哪一種和怎麼寫。",
     "url": "https://github.com/machencompeq/LabPortal_OMNIS/blob/main/專案/LOCALLLM/skills/omnis-new-tool/SKILL.md"
    },
    {
     "title": "omnis-notes",
     "path": [
      "實驗室自己寫的"
     ],
     "status": "使用中",
     "risk": "低",
     "size": "約 0.2K token",
     "tags": [
      "只有文字說明"
     ],
     "summary": "把逐字稿、會議紀錄或課堂錄音文字整理成筆記時使用。",
     "url": "https://github.com/machencompeq/LabPortal_OMNIS/blob/main/專案/LOCALLLM/skills/omnis-notes/SKILL.md"
    }
   ]
  },
  {
   "kind": "records",
   "label": "開源的",
   "hint": "候選代表還沒有人看過同意，現在用不到。點名稱看原文",
   "items": [
    {
     "title": "doc-coauthoring",
     "path": [
      "低風險：只有文字說明"
     ],
     "status": "候選",
     "source": "anthropics/skills",
     "license": "沒寫",
     "size": "約 4.5K token",
     "tags": [
      "只有文字說明"
     ],
     "summary": "一步步跟人一起把長文件寫完",
     "url": "https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/doc-coauthoring/SKILL.md"
    },
    {
     "title": "frontend-design",
     "path": [
      "低風險：只有文字說明"
     ],
     "status": "候選",
     "source": "anthropics/skills",
     "license": "Apache-2.0",
     "size": "約 2.7K token",
     "tags": [
      "只有文字說明"
     ],
     "summary": "做網頁時的設計方向，避免千篇一律",
     "url": "https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/frontend-design/SKILL.md"
    },
    {
     "title": "frontend-design-review",
     "path": [
      "低風險：只有文字說明"
     ],
     "status": "候選",
     "source": "microsoft/skills",
     "license": "MIT",
     "size": "約 1.8K token",
     "tags": [
      "只有文字說明"
     ],
     "summary": "審查前端介面",
     "url": "https://github.com/microsoft/skills/blob/a50fc3f32c922763fef923d8ce4623fd5badbf73/.github/skills/frontend-design-review/SKILL.md"
    },
    {
     "title": "github-issue-creator",
     "path": [
      "低風險：只有文字說明"
     ],
     "status": "已採用",
     "source": "microsoft/skills",
     "license": "MIT",
     "size": "約 1.0K token",
     "tags": [
      "只有文字說明"
     ],
     "summary": "把錯誤訊息、截圖整理成 GitHub issue",
     "url": "https://github.com/microsoft/skills/blob/a50fc3f32c922763fef923d8ce4623fd5badbf73/.github/skills/github-issue-creator/SKILL.md"
    },
    {
     "title": "internal-comms",
     "path": [
      "低風險：只有文字說明"
     ],
     "status": "已採用",
     "source": "anthropics/skills",
     "license": "Apache-2.0",
     "size": "約 0.4K token",
     "tags": [
      "只有文字說明"
     ],
     "summary": "寫進度報告、公告等內部文件的格式",
     "url": "https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/internal-comms/SKILL.md"
    },
    {
     "title": "theme-factory",
     "path": [
      "低風險：只有文字說明"
     ],
     "status": "已採用",
     "source": "anthropics/skills",
     "license": "Apache-2.0",
     "size": "約 0.9K token",
     "tags": [
      "只有文字說明"
     ],
     "summary": "十組現成配色與字型，套到文件或網頁",
     "url": "https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/theme-factory/SKILL.md"
    },
    {
     "title": "wiki-onboarding",
     "path": [
      "低風險：只有文字說明"
     ],
     "status": "候選",
     "source": "microsoft/skills",
     "license": "MIT",
     "size": "約 3.8K token",
     "tags": [
      "只有文字說明"
     ],
     "summary": "替一個 repo 寫新人上手文件",
     "url": "https://github.com/microsoft/skills/blob/a50fc3f32c922763fef923d8ce4623fd5badbf73/.github/plugins/deep-wiki/skills/wiki-onboarding/SKILL.md"
    },
    {
     "title": "webapp-testing",
     "path": [
      "中風險：會跑指令或附程式"
     ],
     "status": "已採用",
     "source": "anthropics/skills",
     "license": "Apache-2.0",
     "size": "約 1.1K token",
     "tags": [
      "會叫模型跑指令",
      "附 4 個程式檔"
     ],
     "summary": "用瀏覽器自動測網頁",
     "url": "https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/webapp-testing/SKILL.md"
    },
    {
     "title": "docx",
     "path": [
      "高風險：會連外、裝套件或用到金鑰"
     ],
     "status": "候選",
     "source": "anthropics/skills",
     "license": "Apache-2.0",
     "size": "約 2.1K token",
     "tags": [
      "會安裝套件",
      "會刪檔或提高權限",
      "會叫模型跑指令",
      "附 15 個程式檔"
     ],
     "summary": "做、讀、改 Word 檔",
     "url": "https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/docx/SKILL.md"
    },
    {
     "title": "mcp-builder",
     "path": [
      "高風險：會連外、裝套件或用到金鑰"
     ],
     "status": "候選",
     "source": "anthropics/skills",
     "license": "Apache-2.0",
     "size": "約 3.2K token",
     "tags": [
      "會安裝套件",
      "會用到金鑰或帳號",
      "會叫模型跑指令",
      "會刪檔或提高權限",
      "會連外抓東西",
      "附 2 個程式檔"
     ],
     "summary": "寫 MCP 伺服器的步驟",
     "url": "https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/mcp-builder/SKILL.md"
    },
    {
     "title": "pdf",
     "path": [
      "高風險：會連外、裝套件或用到金鑰"
     ],
     "status": "候選",
     "source": "anthropics/skills",
     "license": "Apache-2.0",
     "size": "約 2.3K token",
     "tags": [
      "會叫模型跑指令",
      "會安裝套件",
      "附 8 個程式檔"
     ],
     "summary": "讀、合併、拆 PDF，填表單",
     "url": "https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/pdf/SKILL.md"
    },
    {
     "title": "pptx",
     "path": [
      "高風險：會連外、裝套件或用到金鑰"
     ],
     "status": "候選",
     "source": "anthropics/skills",
     "license": "Apache-2.0",
     "size": "約 8.0K token",
     "tags": [
      "會安裝套件",
      "會刪檔或提高權限",
      "會叫模型跑指令",
      "附 17 個程式檔"
     ],
     "summary": "做、讀、改簡報",
     "url": "https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/pptx/SKILL.md"
    },
    {
     "title": "react-best-practices",
     "path": [
      "高風險：會連外、裝套件或用到金鑰"
     ],
     "status": "候選",
     "source": "vercel-labs/agent-skills",
     "license": "MIT",
     "size": "約 2.1K token",
     "tags": [
      "會安裝套件",
      "會叫模型跑指令"
     ],
     "summary": "React 效能寫法",
     "url": "https://github.com/vercel-labs/agent-skills/blob/18e8440f8e9eebe072fe1617bf19af957e942a97/skills/react-best-practices/SKILL.md"
    },
    {
     "title": "skill-creator",
     "path": [
      "高風險：會連外、裝套件或用到金鑰"
     ],
     "status": "候選",
     "source": "anthropics/skills",
     "license": "Apache-2.0",
     "size": "約 9.4K token",
     "tags": [
      "會叫模型跑指令",
      "會用到金鑰或帳號",
      "附 10 個程式檔"
     ],
     "summary": "寫新 Skill、測試並改進",
     "url": "https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/skill-creator/SKILL.md"
    },
    {
     "title": "web-design-guidelines",
     "path": [
      "高風險：會連外、裝套件或用到金鑰"
     ],
     "status": "候選",
     "source": "vercel-labs/agent-skills",
     "license": "MIT",
     "size": "約 0.6K token",
     "tags": [
      "會連外抓東西"
     ],
     "summary": "檢查網頁介面有沒有照規範",
     "url": "https://github.com/vercel-labs/agent-skills/blob/18e8440f8e9eebe072fe1617bf19af957e942a97/skills/web-design-guidelines/SKILL.md"
    },
    {
     "title": "writing-guidelines",
     "path": [
      "高風險：會連外、裝套件或用到金鑰"
     ],
     "status": "候選",
     "source": "vercel-labs/agent-skills",
     "license": "MIT",
     "size": "約 0.4K token",
     "tags": [
      "會連外抓東西"
     ],
     "summary": "檢查文章用字與結構",
     "url": "https://github.com/vercel-labs/agent-skills/blob/18e8440f8e9eebe072fe1617bf19af957e942a97/skills/writing-guidelines/SKILL.md"
    },
    {
     "title": "xlsx",
     "path": [
      "高風險：會連外、裝套件或用到金鑰"
     ],
     "status": "候選",
     "source": "anthropics/skills",
     "license": "Apache-2.0",
     "size": "約 2.8K token",
     "tags": [
      "會安裝套件",
      "會叫模型跑指令",
      "附 12 個程式檔"
     ],
     "summary": "做、讀、改試算表",
     "url": "https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/xlsx/SKILL.md"
    }
   ]
  },
  {
   "kind": "links",
   "label": "說明",
   "items": [
    {
     "label": "怎麼寫自己的 Skill",
     "url": "https://github.com/machencompeq/LabPortal_OMNIS/blob/main/專案/LOCALLLM/skills/omnis-new-tool/SKILL.md",
     "note": "一個資料夾加一份 SKILL.md，不用寫程式"
    },
    {
     "label": "怎麼採用別人的 Skill",
     "url": "https://github.com/machencompeq/LabPortal_OMNIS/blob/main/專案/SkillsPlugin/README.md",
     "note": "固定版本、分級、負責人看過才進來"
    }
   ]
  }
 ]
};
