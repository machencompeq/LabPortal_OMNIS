/* =====================================================================
   LabPortal OMNIS ── 應用對帳表（唯一正本）
   © 2026 Ming-An Chen. All rights reserved.
   ---------------------------------------------------------------------
   這是整個 Portal 的資料來源。要新增、修改、下架應用，只改這個檔案，
   index.html 開啟時會自動重算分類比例、計數、缺漏欄位與關聯。

   分層：OMNIS_CATEGORIES 是第一層（首頁的圖示磚）。要在某一類底下再分一層，
   新增一個分類並填 parent（例：{ parent: "TOOL", label: "語音", icon: "mic" }），
   應用的 cat 填最底層那個分類的 key。層數不限，麵包屑與側欄會自動長出來。
   icon 可用的名稱：wrench, book, globe, factory, server, mic, map, chart, shield, layers, folder, cpu, bell, users

   欄位說明（★ 必填）
     id       ★ 唯一代號，格式「分類-兩位數」，例如 TOOL-04。新增一列就往下編號，不要重用舊號。
     cat      ★ 分類，只能是下方 OMNIS_CATEGORIES 的 key：TOOL / LEARNING / WEBAPP / INDUSTRY / SYSTEM
     name     ★ 應用名稱（卡片標題）
     brief      一句話說明（30 字內最好）
     status     運作中 / 開發中 / 規劃中 / 停用   （空白視為 規劃中）
     owner      負責人（空白會被對帳表標成「待補」）
     url        入口網址（空白會被標成「待補」）
     tags       標籤陣列，供搜尋
     deps       依賴的其他應用 id 陣列（會在明細抽屜顯示並可點擊）
     confidential  true 代表機密／地端限定，卡片會多一個紅色標記
     updated    這一列最後修改日 YYYY-MM-DD
     note       備註（只在應用頁顯示）
     content    應用內容檔路徑，例如 "content/TOOL-02.js"；放下載、後台、紀錄（結構見 docs/內容檔格式.md）
   ===================================================================== */

window.OMNIS_META = {
  title: "LabPortal OMNIS",
  fullName: "Operational Monitoring & Network Intelligence System",
  tableName: "實驗室應用對帳表",
};

window.OMNIS_CATEGORIES = {
  TOOL:     { label: "工具",     desc: "給實驗室所有人共用的底層能力",         color: "#B4600F", icon: "wrench",  parent: null },
  LEARNING: { label: "學習",     desc: "課程知識的取得、提煉與封裝",           color: "#1F7A5C", icon: "book",    parent: null },
  WEBAPP:   { label: "網頁應用", desc: "對外或對內提供服務的獨立網站",         color: "#5B4BB5", icon: "globe",   parent: null },
  INDUSTRY: { label: "產學",     desc: "合作企業的機密工作區，一律地端處理",   color: "#A83A3A", icon: "factory", parent: null },
  SYSTEM:   { label: "系統",     desc: "支撐以上所有應用的平台基礎設施",       color: "#2F5F9E", icon: "server",  parent: null },
};

window.OMNIS_STATUSES = ["運作中", "開發中", "規劃中", "停用"];

window.OMNIS_APPS = [
  /* ── TOOL ──────────────────────────────────────────────────────── */
  { id: "TOOL-01", cat: "TOOL", name: "地端 LLM 模型",
    brief: "自架大型語言模型，OpenAI 相容 API；先做 Portal 對話，之後接 OpenCode",
    status: "運作中", owner: "", url: "https://omnis.140-115-82-165.sslip.io/v1",
    tags: ["LLM", "LangChain", "OpenCode", "API", "Agent"], deps: [],
    confidential: false, updated: "2026-12-15", note: "需 API key；只限校內", content: "content/TOOL-01.js?v=20261221a" },

  { id: "TOOL-02", cat: "TOOL", name: "VoxLink（聲鏈）",
    brief: "Voice eXtraction & Linkage：錄音轉成逐字稿",
    status: "運作中", owner: "", url: "https://omnis.140-115-82-165.sslip.io/voxlink/",
    tags: ["語音", "逐字稿", "ASR"], deps: ["TOOL-01"],
    confidential: false, updated: "2026-12-14", note: "", content: "content/TOOL-02.js" },

  { id: "TOOL-04", cat: "TOOL", name: "地端 OCR 與掃描件結構化提取器",
    brief: "掃描件、照片先 OCR，再抽成結構化欄位（表格、表單、發票），全程地端",
    status: "規劃中", owner: "", url: "",
    tags: ["OCR", "掃描", "結構化", "表單"], deps: ["TOOL-01"],
    confidential: false, updated: "2026-12-14", note: "" },

  { id: "TOOL-03", cat: "TOOL", name: "課程知識鏈轉 SKILLS",
    brief: "把一門課的逐字稿與講義，轉成 AI 可以直接掛載的 SKILL 包",
    status: "規劃中", owner: "", url: "",
    tags: ["SKILL", "課程", "知識鏈"], deps: ["TOOL-02", "TOOL-04", "LEARNING-01"],
    confidential: false, updated: "2026-12-14", note: "" },

  /* ── LEARNING ──────────────────────────────────────────────────── */
  { id: "LEARNING-01", cat: "LEARNING", name: "NoteDistill（筆記蒸餾器）",
    brief: "把兩小時密密麻麻的逐字稿，提煉成高純度的核心知識",
    status: "規劃中", owner: "", url: "",
    tags: ["筆記", "摘要", "蒸餾", "逐字稿"], deps: ["TOOL-01", "TOOL-02"],
    confidential: false, updated: "2026-12-14", note: "", content: "content/LEARNING-01.js" },

  { id: "LEARNING-02", cat: "LEARNING", name: "SKILLS / PLUGIN 包",
    brief: "自己寫的，和依風險等級整理的開源 Skill",
    status: "開發中", owner: "", url: "",
    tags: ["SKILL", "PLUGIN", "開源"], deps: ["TOOL-01"],
    confidential: false, updated: "2026-12-21", note: "", content: "content/LEARNING-02.js?v=20261221b" },

  { id: "LEARNING-03", cat: "LEARNING", name: "過去課程 SKILLS",
    brief: "歷年課程已轉成 SKILL 的知識包，可直接掛載",
    status: "規劃中", owner: "", url: "",
    tags: ["SKILL", "課程", "歷年"], deps: ["TOOL-03"],
    confidential: false, updated: "2026-12-14", note: "" },

  { id: "LEARNING-04", cat: "LEARNING", name: "EEClass 課程包與行事曆",
    brief: "受邀者輸入自己的 EEClass 帳密，爬下課程公告、作業、教材與行事曆，打包成 zip 下載",
    status: "運作中", owner: "", url: "https://omnis.140-115-82-165.sslip.io/eeclass-pack/",
    tags: ["EEClass", "行事曆", "課程", "打包"], deps: ["SYSTEM-05"],
    confidential: false, updated: "2026-12-14", note: "密碼不保存；需邀請碼；只限校內", content: "content/LEARNING-04.js" },

  { id: "LEARNING-05", cat: "LEARNING", name: "計劃案",
    brief: "研究計畫與申請案的文件與進度",
    status: "規劃中", owner: "", url: "",
    tags: ["計畫", "申請"], deps: [],
    confidential: false, updated: "2026-12-14", note: "" },

  { id: "LEARNING-06", cat: "LEARNING", name: "學習資料庫",
    brief: "依學期、課程、週次整理自己的筆記、教材、考試、考古題與解答，任意檔案都能上傳並保留版本，聲鏈錄音自動掛到對應週次",
    status: "運作中", owner: "", url: "https://omnis.140-115-82-165.sslip.io/learn/",
    tags: ["筆記", "教材", "考古題", "多學期", "版本"], deps: ["TOOL-02", "LEARNING-04"],
    confidential: false, updated: "2026-12-17", note: "與聲鏈同一帳號；只限校內" },

  { id: "LEARNING-07", cat: "LEARNING", name: "證照",
    brief: "多益、iPAS 的教材、題庫、模擬考成績與考期放在同一處",
    status: "規劃中", owner: "", url: "",
    tags: ["證照", "多益", "TOEIC", "iPAS", "成績", "考期"], deps: ["LEARNING-06", "SYSTEM-05"],
    confidential: false, updated: "2026-12-24", note: "題庫與教材有版權，不進 git；只限校內", content: "content/LEARNING-07.js?v=20261224a" },

  { id: "LEARNING-08", cat: "LEARNING", name: "3D 建模",
    brief: "從手機相簿上傳繞著人拍的照片，做成可以轉 360 度看的 3D 人像，每一版都留著",
    status: "運作中", owner: "", url: "https://omnis.140-115-82-165.sslip.io/m3d/",
    tags: ["3D", "建模", "Blender", "人像", "模型", "算圖", "版本"], deps: ["LEARNING-06"],
    confidential: false, updated: "2026-12-25", note: "照片和模型只放在顯卡主機；只限校內，要登入金鑰", content: "content/LEARNING-08.js?v=20261225a" },

  /* ── WEBAPP ────────────────────────────────────────────────────── */
  { id: "WEBAPP-01", cat: "WEBAPP", name: "SDGS",
    brief: "SDGs 卡牌學習遊戲（CardLearn SDGs 5.0）",
    status: "運作中", owner: "", url: "https://www.cathylanguagehub.com/",
    tags: ["SDGs", "卡牌", "遊戲", "教育", "CardLearn"], deps: [],
    confidential: false, updated: "2026-12-15", note: "正式站在實驗室 VM（2026-11-09 起），Railway 備援；對外公開", content: "content/WEBAPP-01.js" },

  { id: "WEBAPP-02", cat: "WEBAPP", name: "STATAI",
    brief: "設計規範 RAG 知識庫問答",
    status: "開發中", owner: "", url: "",
    tags: ["RAG", "知識庫", "設計規範"], deps: ["TOOL-01"],
    confidential: false, updated: "2026-12-14", note: "" },

  { id: "WEBAPP-03", cat: "WEBAPP", name: "股市／期貨／比特幣 研究報告",
    brief: "環境、政府、市場、產業研究，加上技術／基本／籌碼／消息面分析，自動產出報告",
    status: "規劃中", owner: "", url: "",
    tags: ["股市", "期貨", "比特幣", "財經", "報告"], deps: ["TOOL-01", "SYSTEM-05"],
    confidential: false, updated: "2026-12-14", note: "" },

  { id: "WEBAPP-04", cat: "WEBAPP", name: "旅遊",
    brief: "3D 互動旅遊手冊：行程、路線規劃與景點地圖（第一版：小琉球）",
    status: "開發中", owner: "", url: "",
    tags: ["旅遊", "3D", "Three.js", "地圖", "行程"], deps: [],
    confidential: false, updated: "2026-12-14", note: "", content: "content/WEBAPP-04.js" },

  { id: "WEBAPP-05", cat: "WEBAPP", name: "試衣間",
    brief: "線上試衣間",
    status: "開發中", owner: "", url: "",
    tags: ["試衣", "影像"], deps: [],
    confidential: false, updated: "2026-12-14", note: "" },

  /* ── INDUSTRY ──────────────────────────────────────────────────── */
  { id: "INDUSTRY-01", cat: "INDUSTRY", name: "COMPEQ",
    brief: "敬鵬產學合作工作區",
    status: "規劃中", owner: "", url: "",
    tags: ["產學", "機密"], deps: ["SYSTEM-06"],
    confidential: true, updated: "2026-12-14", note: "" },

  { id: "INDUSTRY-02", cat: "INDUSTRY", name: "麥味登",
    brief: "麥味登產學合作工作區",
    status: "規劃中", owner: "", url: "",
    tags: ["產學", "機密"], deps: ["SYSTEM-06"],
    confidential: true, updated: "2026-12-14", note: "" },

  /* ── SYSTEM ────────────────────────────────────────────────────── */
  { id: "SYSTEM-01", cat: "SYSTEM", name: "監控分析",
    brief: "GPU／CPU 算力負載、API 延遲與 Token 消耗觀測",
    status: "規劃中", owner: "", url: "",
    tags: ["監控", "GPU", "Token", "延遲"], deps: ["TOOL-01"],
    confidential: false, updated: "2026-12-14", note: "" },

  { id: "SYSTEM-02", cat: "SYSTEM", name: "權限系統（RBAC）",
    brief: "角色分級：教授、碩博生、專題生與產學專案的權限控管",
    status: "規劃中", owner: "", url: "",
    tags: ["RBAC", "權限", "角色"], deps: [],
    confidential: false, updated: "2026-12-14", note: "" },

  { id: "SYSTEM-03", cat: "SYSTEM", name: "算力排程與任務佇列",
    brief: "統一調度語音轉錄、筆記蒸餾、財經分析與地端 LLM 的顯存資源",
    status: "開發中", owner: "", url: "",
    tags: ["排程", "佇列", "GPU", "顯存"], deps: ["TOOL-01", "TOOL-02", "LEARNING-01", "WEBAPP-03"],
    confidential: false, updated: "2026-12-14", note: "", content: "content/SYSTEM-03.js" },

  { id: "SYSTEM-04", cat: "SYSTEM", name: "SKILLS / MCP 註冊市集",
    brief: "一鍵掛載、更新與管理課程知識包及內部工具插件",
    status: "規劃中", owner: "", url: "",
    tags: ["SKILL", "MCP", "市集", "插件"], deps: ["LEARNING-02", "LEARNING-03"],
    confidential: false, updated: "2026-12-14", note: "" },

  { id: "SYSTEM-05", cat: "SYSTEM", name: "自動化排程與通知中樞",
    brief: "定時觸發每日市場研究報告、EEClass 同步與完稿推播",
    status: "開發中", owner: "", url: "",
    tags: ["排程", "通知", "推播", "cron", "保留時段"], deps: ["WEBAPP-03", "LEARNING-04"],
    confidential: false, updated: "2026-12-14", note: "", content: "content/SYSTEM-05.js" },

  { id: "SYSTEM-06", cat: "SYSTEM", name: "產學工作區隔離與稽核",
    brief: "COMPEQ、麥味登等機密資料獨立儲存、強制走地端模型並留存操作日誌",
    status: "規劃中", owner: "", url: "",
    tags: ["隔離", "稽核", "日誌", "機密"], deps: ["INDUSTRY-01", "INDUSTRY-02", "TOOL-01", "SYSTEM-02"],
    confidential: false, updated: "2026-12-14", note: "" },

  { id: "SYSTEM-07", cat: "SYSTEM", name: "微服務狀態與容器控制台",
    brief: "監控 SDGS、STATAI 等 WebApp 的運行健康度、錯誤日誌與重啟管理",
    status: "規劃中", owner: "", url: "",
    tags: ["容器", "健康度", "日誌", "重啟"], deps: ["WEBAPP-01", "WEBAPP-02", "WEBAPP-03", "WEBAPP-04", "WEBAPP-05"],
    confidential: false, updated: "2026-12-14", note: "" },

  { id: "SYSTEM-08", cat: "SYSTEM", name: "OMNIS 整合後台",
    brief: "管理者專用：服務健康、GPU 與轉錄佇列、主機與營運紀錄；需登入",
    status: "運作中", owner: "", url: "https://omnis.140-115-82-165.sslip.io/admin/",
    tags: ["後台", "管理", "監控"], deps: ["SYSTEM-03", "TOOL-02"],
    confidential: false, updated: "2026-12-17", note: "只限管理者；只限校內" },
];
