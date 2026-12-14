/* 聲鏈 VoxLink 的應用內容（2026-12-14 起為真實資料） */
window.OMNIS_CONTENT = window.OMNIS_CONTENT || {};
(() => {
  const DOC = "https://github.com/machencompeq/LabPortal_OMNIS/blob/main/專案/VoxLink/";
  window.OMNIS_CONTENT["TOOL-02"] = {
    server: {
      host: "網頁與 API：VM 140.115.82.165（容器 voxlink）；轉錄：主機 DESKTOP-UM87FMH 的 GPU",
      role: "錄音上傳、邊錄邊轉、課程自動配對、逐字稿交給 NoteDistill",
      url: "https://omnis.140-115-82-165.sslip.io/voxlink/",
      notes: "2026-12-14 上線，只限校內 IP。模型不在 VM：Qwen3-ASR、Whisper 跑在主機 GPU，主機的 worker 主動向 VM 領工作。顯卡照 SYSTEM-03 規則：LLM 優先。",
    },
    sections: [
      { kind: "records", label: "進度", hint: "已完成與進行中的功能", items: [
        { title: "需求清單 2026-12：佇列、轉錄紀錄、堂次、依課程收合", date: "2026-12-15", path: ["已完成"], status: "可用", tags: ["錄音紀錄"],
          summary: "工作台與錄音紀錄頁有「轉錄佇列」：每個工作有 task ID（VL-編號），看得到正在轉哪一個、進度與排隊順序。每筆錄音可看自己的轉錄紀錄（開始、進度、完成、失敗原因）。同一門課多堂自動加「第 N 堂」，檔名不再重複。錄音紀錄依學期 → 課程 → 堂次收合，先依課程再依時間排。修好勾選框（全選、部分選、篩選後），改成只下載所選，拿掉「打包全部逐字稿」。上傳時顯示百分比、成功後顯示排隊位置與轉錄進度。PPT 對應改由知識蒸餾負責。" },
        { title: "定稿轉錄改用 Qwen3-ASR-1.7B", date: "2026-12-14", path: ["已完成"], status: "可用", tags: ["GPU", "中文"],
          summary: "40 分鐘課堂約 2 分鐘轉完、峰值顯存 7.7 GB；合成語音測試錯字率 0.85%（Whisper turbo 4.18%）。GPU 空著才用，每段 60 秒；LLM 一來就停手，剩下改用 Whisper 在 CPU 補完。模型只從官方 Qwen 下載、固定版本、執行時離線。" },
        { title: "照架構規劃改版：工作台、錄音紀錄、課表與設定", date: "2026-12-14", path: ["已完成"], status: "可用",
          summary: "工作台顯示今天的課程、課表同步狀態與最近錄音；即時錄音顯示網路與課程；有逐字稿的錄音可開「逐字稿確認」直接改字、確認課程、下載 TXT／Markdown／SRT／VTT。課表與設定只看同步狀態與預設值。" },
        { title: "OMNIS 後台", date: "2026-12-14", path: ["進行中"], status: "規劃中",
          summary: "重新匯入課表、轉錄主機與佇列等管理功能移出 VoxLink，改放全系統後台。" },
        { title: "邊錄邊轉逐字稿", date: "2026-12-14", path: ["已完成"], status: "可用", tags: ["即時"],
          summary: "手機或電腦網頁錄音，每 0.5 秒上傳一段；灰色暫定文字約 1～2 秒內出現（2026-12-15 實測中位數 1.6 秒，原本約 15 秒），十幾秒後換成較準的預覽。預覽用 CPU，不佔 LLM 的顯卡。" },
        { title: "EEClass 課表自動同步", date: "2026-12-14", path: ["已完成"], status: "可用", tags: ["EEClass"],
          summary: "每天 07:40、17:40 同步，停課與公告都會算進去；錄音依時間自動配對課程，不用再手動匯入。" },
        { title: "手動修正錄音基本資料", date: "2026-12-14", path: ["已完成"], status: "可用",
          summary: "改時段、沒有對應課程時，可改課程（或標成非課程）、主題與時間，也能改回自動配對。" },
        { title: "錄音紀錄表", date: "2026-12-14", path: ["已完成"], status: "可用",
          summary: "依學期 → 課程 → 堂次收合；每筆可分別勾「錄音」「逐字稿」，也可全選或整組勾選，下載所選：一個檔直接下載，多個打包成 ZIP。" },
        { title: "部署到 VM", date: "2026-12-14", path: ["已完成"], status: "上線",
          summary: "網頁與 API 在 VM 容器、經 NPM 走 omnis 網域 /voxlink/；轉錄程式在主機登入後自動啟動。HTTPS 上傳到轉錄完成已實測。還要測 iPhone 長時間錄音；校外（手機網路）連不到。" },
      ] },
      { kind: "links", label: "後台與入口", items: [
        { label: "VoxLink 網頁", url: "https://omnis.140-115-82-165.sslip.io/voxlink/", note: "校內網路直接開，不用登入" },
        { label: "錄音紀錄", url: "https://omnis.140-115-82-165.sslip.io/voxlink/#recordings", note: "轉錄佇列、依課程收合、下載所選、轉錄紀錄、逐字稿確認" },
        { label: "課表與設定", url: "https://omnis.140-115-82-165.sslip.io/voxlink/#settings", note: "EEClass 同步狀態、近兩週課程、公告、預設值" },
      ] },
      { kind: "links", label: "文件", items: [
        { label: "README", url: DOC + "README.md", note: "元件、已做、待做、已知問題" },
        { label: "架構規劃", url: DOC + "docx/架構規劃.md", note: "GPU 政策、即時轉錄流程、EEClass 串接" },
        { label: "顯存估算", url: DOC + "docx/顯存估算.md", note: "ASR 與地端 LLM 共用一張 16 GB 卡" },
      ] },
    ],
  };
})();
