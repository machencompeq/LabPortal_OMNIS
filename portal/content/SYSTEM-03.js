/* 算力排程與任務佇列（SYSTEM-03）：GPU 與模型使用規則 */
window.OMNIS_CONTENT = window.OMNIS_CONTENT || {};
(() => {
  const DOC = "https://github.com/machencompeq/LabPortal_OMNIS/blob/main/專案/";
  window.OMNIS_CONTENT["SYSTEM-03"] = {
    server: {
      host: "主機 DESKTOP-UM87FMH：RTX 5060 Ti 16 GB（同時接螢幕，閒置約用 1.3 GB）",
      role: "全實驗室唯一一張 GPU；所有專案照同一份規則用",
      url: "",
      notes: "要用 GPU、呼叫 LLM、下載模型、加定時工作，先讀規則，再到 SYSTEM-05 登記時段。",
    },
    sections: [
      { kind: "records", label: "優先順序", hint: "數字小的先；別人的保留時段（SYSTEM-05）時大家都讓", items: [
        { title: "P0 互動 LLM", date: "2026-12-14", path: ["優先順序"], tags: ["Ollama"],
          summary: "Portal 對話窗、OpenCode、NoteDistill 互動問答。隨時可用，其他工作都讓它。" },
        { title: "P1 課程批次（VoxLink 定稿轉錄）", date: "2026-12-14", path: ["優先順序"], tags: ["Qwen3-ASR"],
          summary: "只在 GPU 空著時用；全主機一次一個；每段 3 分鐘，段與段之間檢查，LLM 一來就讓出，剩下改用 CPU。" },
        { title: "P2 LLM 批次", date: "2026-12-14", path: ["優先順序"], tags: ["Ollama"],
          summary: "NoteDistill 批次蒸餾、MarketReport、STATAI。一次只送 1 個請求、固定一個模型，大量工作排在 00:00–07:00。" },
        { title: "P3 大量運算", date: "2026-12-14", path: ["優先順序"], tags: ["CPU"],
          summary: "知識庫向量（bge-m3）、OCR 批次。只用 CPU，不上 GPU。" },
      ] },
      { kind: "records", label: "核准模型", hint: "只從官方來源、固定版本、權重只收 safetensors／GGUF，執行時不連網", items: [
        { title: "gpt-oss:20b", date: "2026-12-14", path: ["LLM（Ollama）"], vram: "13–14 GB", summary: "預設 LLM。" },
        { title: "qwen3:14b", date: "2026-12-14", path: ["LLM（Ollama）"], vram: "約 9.3 GB＋上下文", summary: "中文 LLM。" },
        { title: "gemma4:12b", date: "2026-12-14", path: ["LLM（Ollama）"], vram: "約 7.6 GB＋上下文", summary: "看圖 LLM。" },
        { title: "Qwen3-ASR-1.7B", date: "2026-12-14", path: ["語音（VoxLink）"], vram: "峰值 7.7 GB（申報 9000 MiB）",
          summary: "Qwen/Qwen3-ASR-1.7B @ 7278e1e，Apache-2.0。VoxLink 定稿轉錄。" },
        { title: "Qwen3-ForcedAligner-0.6B", date: "2026-12-14", path: ["語音（VoxLink）"], vram: "含在上一列",
          summary: "Qwen/Qwen3-ForcedAligner-0.6B @ c7cbfc2，Apache-2.0。逐字時間戳。" },
        { title: "Whisper large-v3-turbo／small", date: "2026-12-14", path: ["語音（VoxLink）"], vram: "CPU",
          summary: "turbo 是 Qwen 的 CPU 備援；small 給即時預覽。" },
      ] },
      { kind: "links", label: "文件", items: [
        { label: "GPU 與模型使用規則", url: DOC + "ComputeQueue/docx/GPU使用規則.md", note: "所有專案都要照做" },
        { label: "排程總表與保留時段", url: DOC + "Scheduler/docx/排程總表.md", note: "SYSTEM-05" },
      ] },
    ],
  };
})();
