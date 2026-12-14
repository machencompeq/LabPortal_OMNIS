/* 聲鏈 VoxLink 的應用內容（範例資料：位址、檔名都是假的，換成真的後把 sample 刪掉） */
window.OMNIS_CONTENT = window.OMNIS_CONTENT || {};
window.OMNIS_CONTENT["TOOL-02"] = {
  sample: true,
  server: { host: "VM-voxlink（與 Portal 同一台主機上的 VM）", role: "轉錄服務（Whisper）", url: "http://vm-voxlink.lab.local:8000", notes: "GPU 由 SYSTEM-03 算力排程分配" },
  sections: [
    { kind: "links", label: "後台與入口", items: [
      { label: "後台管理", url: "http://vm-voxlink.lab.local:8000/admin", note: "轉錄佇列、模型切換、磁碟用量" },
      { label: "API 文件", url: "http://vm-voxlink.lab.local:8000/docs", note: "上傳音檔、查詢進度、取回逐字稿" },
      { label: "逐字稿資料夾", url: "file://nas/voxlink/transcripts", note: "原始 .md 與 .srt" },
    ] },
    { kind: "downloads", label: "下載", items: [
      { label: "VoxLink 桌面錄音端", version: "0.3.1", platform: "Windows", size: "48 MB", date: "2026-12-10", url: "#", notes: "修正長錄音分段上傳" },
      { label: "VoxLink 桌面錄音端", version: "0.3.0", platform: "Windows", size: "47 MB", date: "2026-11-28", url: "#" },
      { label: "VoxLink 桌面錄音端", version: "0.3.1", platform: "macOS", size: "52 MB", date: "2026-12-10", url: "#" },
    ] },
    { kind: "records", label: "逐字稿", hint: "依月份分組，點一筆直接開逐字稿；「打包下載」可勾多筆合併成 zip", pack: true, items: [
      { title: "組會：期末進度報告", date: "2026-12-12", path: ["2026-12"], duration: "1 小時 52 分", tags: ["組會"], url: "#", summary: "六位同學輪流報告，教授針對 SDGS 與 STATAI 給了修改方向。" },
      { title: "機器學習 第 14 週", date: "2026-12-10", path: ["2026-12"], duration: "2 小時 05 分", tags: ["課程", "機器學習"], url: "#", summary: "Transformer 注意力機制與位置編碼。",
        images: [ { src: "content/img/sample-board-1.svg", alt: "板書：注意力公式" }, { src: "content/img/sample-board-2.svg", alt: "板書：位置編碼" } ] },
      { title: "麥味登 需求訪談", date: "2026-12-03", path: ["2026-12"], duration: "58 分", tags: ["產學", "訪談"], url: "#", summary: "門市排班與食材預測需求。機密，僅產學成員可看。" },
      { title: "機器學習 第 13 週", date: "2026-12-03", path: ["2026-12"], duration: "1 小時 58 分", tags: ["課程", "機器學習"], url: "#" },
      { title: "組會：論文讀書會", date: "2026-11-28", path: ["2026-11"], duration: "1 小時 20 分", tags: ["組會", "讀書會"], url: "#" },
      { title: "機器學習 第 12 週", date: "2026-11-26", path: ["2026-11"], duration: "2 小時 01 分", tags: ["課程", "機器學習"], url: "#" },
      { title: "COMPEQ 週會", date: "2026-11-20", path: ["2026-11"], duration: "45 分", tags: ["產學"], url: "#" },
    ] },
  ],
};
