/* EEClass 課程包的應用內容（真實內容） */
window.OMNIS_CONTENT = window.OMNIS_CONTENT || {};
window.OMNIS_CONTENT["LEARNING-04"] = {
  server: { host: "VM 140.115.82.165", role: "EEClass 爬取與打包", url: "https://omnis.140-115-82-165.sslip.io/eeclass-pack/", notes: "只限校內 IP；需要邀請碼" },
  sections: [
    { kind: "records", label: "進度", hint: "", items: [
      { title: "自助打包工具上線", date: "2026-12-14", path: ["已完成"], status: "可用",
        summary: "受邀請碼限定的人輸入自己的 EEClass 帳密，伺服器幫他爬一次自己的課程資料（公告、作業、教材、行事曆、個人紀錄），打包成 zip 下載。" },
      { title: "密碼不保存", date: "2026-12-14", path: ["已完成"], status: "可用",
        summary: "EEClass 密碼只在登入那一刻用於換 cookie，之後立刻丟棄，不寫檔、不進 log、不進資料庫。稽核只記帳號、IP、時間、課程與檔案數、zip 大小與下載時間，不含密碼。" },
      { title: "邀請碼限定對象", date: "2026-12-14", path: ["已完成"], status: "可用",
        summary: "不對全校開放；只有拿到負責人發的邀請碼才能用。邀請碼可設使用次數上限、可停用。" },
      { title: "一次一個、24 小時後刪除", date: "2026-12-14", path: ["已完成"], status: "可用",
        summary: "同時只處理一位使用者，其他人排隊，避免拖垮同台 VM 的 CardLearn。打包好的 zip 保留 24 小時後連同資料自動刪除。" },
      { title: "共用爬蟲", date: "2026-12-14", path: ["說明"], status: "可用",
        summary: "爬蟲沿用 115_1_curriculum 的 crawler；每個工作用獨立暫存目錄與一份空白手動提醒，不會把別人的提醒或 cookie 帶過去。zip 不含原始快取與助教端學生個資。" },
    ] },
    { kind: "links", label: "入口", items: [
      { label: "EEClass 課程打包", url: "https://omnis.140-115-82-165.sslip.io/eeclass-pack/", note: "輸入自己的帳密、拿 zip；需邀請碼，只限校內" },
    ] },
    { kind: "links", label: "文件", items: [
      { label: "說明與設計", url: "https://github.com/machencompeq/LabPortal_OMNIS/blob/main/專案/EEClass/pack/README.md", note: "密碼不留、邀請碼、稽核、部署" },
    ] },
  ],
};
