/* 地端 LLM 模型的應用內容（2026-12-14 起為真實資料） */
window.OMNIS_CONTENT = window.OMNIS_CONTENT || {};
(() => {
  const DOC = "https://github.com/machencompeq/LabPortal_OMNIS/blob/main/專案/";
  window.OMNIS_CONTENT["TOOL-01"] = {
    server: {
      host: "主機 DESKTOP-UM87FMH：RTX 5060 Ti 16 GB、i7-14700F、32 GB RAM",
      role: "Ollama 0.40.22（Windows 原生），OpenAI 相容 API",
      url: "https://omnis.140-115-82-165.sslip.io/v1",
      notes: "Ollama 只聽主機本機 127.0.0.1，關閉雲端模型。對外入口是 https://omnis.140-115-82-165.sslip.io/v1（OpenAI 相容，只限校內、要 API key）：主機經反向 SSH 通道（工作排程「地端 LLM 通道」）接到 VM 的 llm-bridge，再由 NPM 檢查 key。API key 在主機 Datacenter\\_private\\地端LLM-API金鑰.txt。顯卡規則見 SYSTEM-03，保留時段見 SYSTEM-05。",
    },
    sections: [
      { kind: "chat", label: "對話", hint: "OpenCode 之後再接；先用這個對話視窗。選專案和模型就能談",
        endpoint: "/v1/chat/completions", auth: true, think: true,
        notice: "第一次使用先按「API key」輸入金鑰（向負責人索取），之後存在這台瀏覽器。預設直接回答（約 1 秒開始出字）；勾「深入思考」會先推理，較準但要多等 10–30 秒。換模型要等約 1 分鐘載入。",
        models: [
          { id: "qwen3:14b", label: "Qwen3 14B（中文）" },
          { id: "gemma4:12b", label: "Gemma 4 12B（看圖）", vision: true },
        ],
        projects: [
          { key: "general", label: "一般", system: "你是實驗室的開發助理，用繁體中文回答。" },
          { key: "SDGS", label: "SDGS 卡牌遊戲", system: "你是 SDGS 卡牌學習遊戲（CardLearn SDGs 5.0）的開發助理，熟悉遊戲規則與前端程式。用繁體中文回答。" },
          { key: "STATAI", label: "STATAI 知識庫", system: "你是 STATAI 設計規範 RAG 知識庫的開發助理，熟悉向量檢索與分段策略。用繁體中文回答。" },
          { key: "OMNIS", label: "LabPortal OMNIS", system: "你是 LabPortal OMNIS 入口網站的開發助理，資料正本在 apps.js，內容檔在 content/。用繁體中文回答。" },
          { key: "VoxLink", label: "聲鏈 VoxLink", system: "你是聲鏈 VoxLink 語音轉逐字稿工具的開發助理。用繁體中文回答。" },
        ] },
      { kind: "records", label: "模型", hint: "顯卡上同時只放一個，換模型要等幾秒；閒置 5 分鐘自動卸載", items: [
        { title: "gpt-oss:20b", date: "2026-12-14", path: ["Ollama"], vram: "13–14 GB", status: "故障：CUDA 啟動失敗，已從對話選單移除", tags: ["待修"],
          summary: "推理、英文、寫程式、agent。MoE，每個 token 只用 3.6B 參數，約 90 tok/s。中文較弱。" },
        { title: "qwen3:14b", date: "2026-12-14", path: ["Ollama"], vram: "約 9.3 GB＋上下文", status: "已安裝", tags: ["中文"],
          summary: "中文最好，給 NoteDistill 整理筆記與課堂摘要。常輸出簡體，接 OpenCC 轉台灣繁體。" },
        { title: "gemma4:12b", date: "2026-12-14", path: ["Ollama"], vram: "約 7.6 GB＋上下文", status: "已安裝", tags: ["看圖"],
          summary: "看投影片照片、板書、截圖；前兩個不能看圖。" },
        { title: "bge-m3", date: "2026-12-14", path: ["向量"], vram: "不用 GPU", status: "規劃中",
          summary: "知識庫（RAG）向量，由 Open WebUI 內建引擎用 CPU 跑，不佔顯卡。" },
      ] },
      { kind: "links", label: "文件", items: [
        { label: "部署架構（現行）", url: DOC + "LOCALLLM/docx/部署架構.md", note: "Windows 原生 Ollama，入口走 VM 的 NPM" },
        { label: "Ollama 啟動設定", url: DOC + "LOCALLLM/host/start-ollama.ps1", note: "一次一個模型、上下文 16K、KV q8_0、保留時段自動讓路" },
        { label: "GPU 與模型使用規則", url: DOC + "ComputeQueue/docx/GPU使用規則.md", note: "所有專案共用（SYSTEM-03）" },
      ] },
    ],
  };
})();
