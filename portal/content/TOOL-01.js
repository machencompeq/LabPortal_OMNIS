/* 地端 LLM 模型的應用內容（範例資料，換成真的後把 sample 刪掉） */
window.OMNIS_CONTENT = window.OMNIS_CONTENT || {};
window.OMNIS_CONTENT["TOOL-01"] = {
  sample: true,
  server: { host: "VM-llm（GPU 直通）", role: "推論 API（OpenAI 相容）", url: "http://vm-llm.lab.local:8080/v1", notes: "顯存由 SYSTEM-03 排程；產學專案強制走這台" },
  sections: [
    { kind: "links", label: "後台與入口", items: [
      { label: "模型管理", url: "http://vm-llm.lab.local:8080/admin", note: "載入、卸載、切換量化版本" },
      { label: "API 文件", url: "http://vm-llm.lab.local:8080/docs", note: "chat/completions、embeddings" },
      { label: "用量監控", url: "http://vm-llm.lab.local:3000", note: "Token、延遲、GPU 負載（SYSTEM-01）" },
    ] },
    { kind: "downloads", label: "下載", items: [
      { label: "OpenCode 桌面端", version: "1.4.2", platform: "Windows", size: "96 MB", date: "2026-12-08", url: "#", notes: "已預設連到實驗室 API" },
      { label: "OpenCode 桌面端", version: "1.4.2", platform: "macOS", size: "104 MB", date: "2026-12-08", url: "#" },
      { label: "OpenCode 設定檔範本", version: "2026-12", platform: "通用", size: "2 KB", date: "2026-12-08", url: "#", notes: "放到 ~/.config/opencode/" },
      { label: "OpenCode 桌面端", version: "1.3.9", platform: "Windows", size: "95 MB", date: "2026-11-20", url: "#" },
    ] },
    { kind: "chat", label: "對話", hint: "選一個專案，直接跟地端模型談那個專案的開發",
      endpoint: "http://vm-llm.lab.local:8080/v1/chat/completions", model: "qwen3-32b",
      projects: [
        { key: "general", label: "一般", system: "你是實驗室的開發助理，用繁體中文回答。" },
        { key: "SDGS", label: "SDGS 卡牌遊戲", system: "你是 SDGS 卡牌學習遊戲（CardLearn SDGs 5.0）的開發助理，熟悉遊戲規則與前端程式。用繁體中文回答。" },
        { key: "STATAI", label: "STATAI 知識庫", system: "你是 STATAI 設計規範 RAG 知識庫的開發助理，熟悉向量檢索與分段策略。用繁體中文回答。" },
        { key: "OMNIS", label: "LabPortal OMNIS", system: "你是 LabPortal OMNIS 入口網站的開發助理，資料正本在 apps.js，內容檔在 content/。用繁體中文回答。" },
        { key: "VoxLink", label: "聲鏈 VoxLink", system: "你是聲鏈 VoxLink 語音轉逐字稿工具的開發助理。用繁體中文回答。" },
      ] },
    { kind: "records", label: "對話紀錄", hint: "依月份與專案分組，一張卡一段對話", items: [
      { title: "幫 STATAI 設計 RAG 分段策略", date: "2026-12-13", path: ["2026-12", "STATAI"], model: "Qwen3-32B", turns: 24, tags: ["RAG"], url: "#", summary: "比較固定長度與語意切段，最後採標題切段加重疊 200 token。" },
      { title: "SDGS 卡牌規則 QA", date: "2026-12-11", path: ["2026-12", "SDGS"], model: "Qwen3-32B", turns: 12, tags: ["遊戲規則"], url: "#" },
      { title: "麥味登排班模型討論", date: "2026-12-05", path: ["2026-12", "產學"], model: "Qwen3-32B", turns: 31, tags: ["產學", "機密"], url: "#", summary: "僅產學成員可看。" },
      { title: "LangChain Agent 工具設計", date: "2026-11-29", path: ["2026-11", "地端 LLM"], model: "Qwen3-14B", turns: 18, tags: ["LangChain"], url: "#" },
    ] },
    { kind: "records", label: "版本", hint: "現役與歷史模型，一張卡一個版本", items: [
      { title: "Qwen3-32B Q4_K_M", date: "2026-12-01", path: ["Qwen3"], vram: "20 GB", status: "現役", tags: ["主力"], summary: "一般對話與 Agent 用；32K context。" },
      { title: "Qwen3-14B Q5_K_M", date: "2026-11-10", path: ["Qwen3"], vram: "11 GB", status: "備用", summary: "顯存吃緊時切換。" },
      { title: "bge-m3", date: "2026-11-10", path: ["Embedding"], vram: "2 GB", status: "現役", summary: "STATAI RAG 的向量模型。" },
      { title: "Llama-3.1-8B", date: "2026-10-02", path: ["Llama"], vram: "6 GB", status: "停用", summary: "中文表現不如 Qwen3，已下架。" },
    ] },
  ],
};
