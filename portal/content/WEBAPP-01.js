/* SDGS（CardLearn）的應用內容（真實內容，2026-12-15 核對）
   程式在另一個私有 repo：machencompeq/SDGsCardGame；細節見該 repo 的 CLAUDE.md 與 docs/handoff/。 */
window.OMNIS_CONTENT = window.OMNIS_CONTENT || {};
window.OMNIS_CONTENT["WEBAPP-01"] = {
  server: { host: "VM 140.115.82.165", role: "正式站（cardlearn-app ＋ PostgreSQL ＋ Redis）", url: "https://www.cathylanguagehub.com/",
            notes: "2026-11-09 起由實驗室 VM 提供服務；Railway 只當雲端備援。對外公開，不限校內。" },
  sections: [
    { kind: "links", label: "入口", items: [
      { label: "CardLearn 首頁", url: "https://www.cathylanguagehub.com/", note: "SDGs 卡牌學習遊戲" },
      { label: "學生登入", url: "https://www.cathylanguagehub.com/pages/login.html", note: "帳號由老師匯入名單後發放" },
      { label: "學生首頁", url: "https://www.cathylanguagehub.com/pages/member_index.html", note: "登入後的遊戲與學習紀錄" },
      { label: "教師後台", url: "https://www.cathylanguagehub.com/pages/teacher_dashboard.html", note: "名單、內容編輯、學習紀錄、流量報表；需教師權限" },
      { label: "健康檢查", url: "https://www.cathylanguagehub.com/health", note: "回 200 代表 app 與資料庫正常" },
    ] },
    { kind: "records", label: "營運", hint: "", items: [
      { title: "部署", date: "2026-11-09", path: ["說明"], status: "運作中",
        summary: "推送 main 分支即部署；VM 每小時 :15 自動拉取並重建，急件可手動執行 deploy.sh --build。正式資料的任何更動（帳號、課程權限、解鎖、設定）要先經負責人同意。" },
      { title: "備份", date: "2026-12-01", path: ["說明"], status: "運作中",
        summary: "每天 03:30 備份資料庫與錄音，週日另打包音檔；05:00 再複製一份到實驗室主機硬碟。學生學習資料永久保存，只在 VM 剩不到 8 GB 時才清最舊的週備份與每日資料庫，錄音封存永不刪。發版或改正式資料前先手動備份一次。" },
      { title: "網站打不開時", date: "2026-12-01", path: ["說明"], status: "運作中",
        summary: "ping 得到但網頁不通，先查實驗室主機的 Norton 360 防火牆是否把有線網路判成公用網路而擋掉 VM 的連入（2026-11-26 至 12-01 發生過）。" },
      { title: "機器人防護", date: "2026-11-15", path: ["說明"], status: "運作中",
        summary: "正式站會擋無頭瀏覽器與自動化 User-Agent；做線上測試要用一般瀏覽器的 User-Agent。" },
    ] },
  ],
};
