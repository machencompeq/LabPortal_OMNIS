/* 地端 LLM 模型的應用內容（2026-12-14 起為真實資料） */
window.OMNIS_CONTENT = window.OMNIS_CONTENT || {};
(() => {
  const DOC = "https://github.com/machencompeq/LabPortal_OMNIS/blob/main/專案/";
  window.OMNIS_CONTENT["TOOL-01"] = {
    sections: [
      { kind: "chat", label: "對話", hint: "全頁對話（#/chat）：自建專案、看圖、深入思考與文字生圖",
        endpoint: "/v1/chat/completions", auth: true, think: true,
        notice: "第一次使用請輸入管理者核發的 API key；金鑰保存在此瀏覽器本機，共用設備請勿輸入。模型切換可能需要約 1 分鐘載入。",
        // 預設是第一項（使用者在對話頁選過模型的話，沿用他自己的選擇）。2026-12-17 起預設改為 qwen2.5-abliterate；還原：把 qwen3:14b 移回第一位
        models: [
          { id: "huihui_ai/qwen2.5-abliterate:14b", label: "Qwen2.5 14B abliterated（中文）" },
          { id: "qwen3:14b", label: "Qwen3 14B（中文）" },
          { id: "gemma4:12b", label: "Gemma 4 12B（看圖）", vision: true },
        ],
        // 專案改由使用者在對話頁自建（名稱、專案指示、參考檔案，存在瀏覽器 IndexedDB）；這裡只放所有對話共用的基本指示
        system: "你是實驗室的助理，用台灣繁體中文回答。你本身不會產生圖片；使用者想生圖時，請他打開輸入框裡的「生圖」開關，再輸入想要的畫面描述送出，由實驗室的地端生圖模型產生。",
        projectBudget: 24000 },
      { kind: "records", label: "模型", hint: "顯卡上同時只放一個，換模型要等幾秒；閒置 5 分鐘自動卸載", items: [
        { title: "gpt-oss:20b", date: "2026-12-14", path: ["Ollama"], vram: "13–14 GB", status: "故障：CUDA 啟動失敗，已從對話選單移除", tags: ["待修"],
          summary: "推理、英文、寫程式、agent。MoE，每個 token 只用 3.6B 參數，約 90 tok/s。中文較弱。" },
        { title: "huihui_ai/qwen2.5-abliterate:14b", date: "2026-12-17", path: ["Ollama"], vram: "約 9.0 GB＋上下文（實測載入後 12.3 GB）", status: "網站對話預設", tags: ["中文"],
          summary: "Qwen2.5 14B 的 abliterated 版（移除拒答機制），Q4 量化，100% 跑在 GPU。中文回答正常，沒有思考模式，對話頁的「深入思考」對它沒有作用。" },
        { title: "qwen3:14b", date: "2026-12-14", path: ["Ollama"], vram: "約 9.3 GB＋上下文", status: "已安裝", tags: ["中文"],
          summary: "中文最好，給 NoteDistill 整理筆記與課堂摘要。常輸出簡體，接 OpenCC 轉台灣繁體。" },
        { title: "gemma4:12b", date: "2026-12-14", path: ["Ollama"], vram: "約 7.6 GB＋上下文", status: "已安裝", tags: ["看圖"],
          summary: "看投影片照片、板書、截圖；其他模型不能看圖。" },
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
