/* 聲鏈 VoxLink 的應用內容（2026-12-14 起為真實資料） */
window.OMNIS_CONTENT = window.OMNIS_CONTENT || {};
(() => {
  const DOC = "https://github.com/machencompeq/LabPortal_OMNIS/blob/main/專案/VoxLink/";
  window.OMNIS_CONTENT["TOOL-02"] = {
    server: {
      host: "網頁與 API：VM 140.115.82.165（尚未部署）；轉錄：主機 DESKTOP-UM87FMH 的 GPU",
      role: "錄音上傳、邊錄邊轉、課程自動配對、逐字稿交給 NoteDistill",
      url: "",
      notes: "部署到 VM、加 NPM 路徑、轉錄程式開機自動啟動，都要負責人同意。顯卡照 SYSTEM-03 規則：LLM 優先。",
    },
    sections: [
      { kind: "records", label: "進度", hint: "已完成與進行中的功能", items: [
        { title: "定稿轉錄改用 Qwen3-ASR-1.7B", date: "2026-12-14", path: ["進行中"], status: "實測中", tags: ["GPU", "中文"],
          summary: "中文錯字率比 Whisper 低（官方測試 2.41% 對 4.09%）。GPU 空著才用，每段 3 分鐘；LLM 一來就停手，剩下改用 Whisper 在 CPU 補完。模型只從官方 Qwen 下載、固定版本、執行時離線。" },
        { title: "邊錄邊轉逐字稿", date: "2026-12-14", path: ["已完成"], status: "可用", tags: ["即時"],
          summary: "手機或電腦網頁錄音，每 2 秒上傳一段，幾秒內看到預覽文字；預覽用 CPU，不佔 LLM 的顯卡。" },
        { title: "EEClass 課表自動同步", date: "2026-12-14", path: ["已完成"], status: "可用", tags: ["EEClass"],
          summary: "每天 07:40、17:40 同步，停課與公告都會算進去；錄音依時間自動配對課程，不用再手動匯入。" },
        { title: "手動修正錄音基本資料", date: "2026-12-14", path: ["已完成"], status: "可用",
          summary: "改時段、沒有對應課程時，可改課程（或標成非課程）、主題與時間，也能改回自動配對。" },
        { title: "錄音紀錄表", date: "2026-12-14", path: ["已完成"], status: "可用",
          summary: "每筆可分別勾「錄音」「逐字稿」，下載所選：一個檔直接下載，多個打包成 ZIP。" },
        { title: "部署到 VM", date: "2026-12-14", path: ["待同意"], status: "等負責人",
          summary: "API 放 VM、轉錄程式留在主機 GPU；上線後要再測 iPhone 長時間錄音。" },
      ] },
      { kind: "links", label: "文件", items: [
        { label: "README", url: DOC + "README.md", note: "元件、已做、待做、已知問題" },
        { label: "架構規劃", url: DOC + "docx/架構規劃.md", note: "GPU 政策、即時轉錄流程、EEClass 串接" },
        { label: "顯存估算", url: DOC + "docx/顯存估算.md", note: "ASR 與地端 LLM 共用一張 16 GB 卡" },
      ] },
    ],
  };
})();
