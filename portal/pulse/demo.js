/* 示範模式（網址加 ?demo=1）的資料：照設計稿 designs/pulse-llm-ui/ 的內容，全部是假的，不連線、不存檔。 */
window.PULSE_DEMO = (() => {
  const at = (day, hm) => { const d = new Date(); d.setDate(d.getDate() + day); const [h, m] = hm.split(":"); d.setHours(+h, +m, 0, 0); return d.toISOString(); };
  const svc = (group, list) => list.map(([name, status, note, used_by_me]) => ({ id: name, group, name, status, note: note || "", used_by_me: !!used_by_me }));
  const job = (id, lane, app, title, status, x) => ({ id, lane, app, title, status, owner_is_me: false, ...x });
  const me = { owner_is_me: true };
  return {
    models: [
      { id: "qwen3:14b", good: "中文對話、整理筆記、摘要", speed: "快", state: "loaded" },
      { id: "deepseek-r1:14b", good: "需要推理的題目、數學、證明", speed: "中等，會先思考", state: "ready" },
      { id: "gemma3:12b", good: "英文寫作、讀圖片", speed: "快", state: "ready", vision: true },
      { id: "qwen2.5-coder:14b", good: "寫程式，程式助手專用", speed: "快", state: "ready", code: true },
      { id: "whisper-large-v3", good: "語音轉文字，VOXLINK 使用", speed: "一小時錄音約 6 分鐘", state: "loaded", tool: true },
      { id: "llama3.3:70b", good: "最強但很大", speed: "", state: "off", note: "這台主機跑不動" },
    ],
    services: [
      ...svc("推論", [["對話 API", "ok", "", 1], ["Embedding 向量化", "ok"], ["推理模型", "ok", "第一次用要載入約 20 秒"]]),
      ...svc("語音", [["語音轉文字（VOXLINK）", "slow", "排隊較長，新檔案約 3 分鐘後開始", 1], ["說話者辨識", "ok"]]),
      ...svc("資料處理", [["講義整理（知識蒸餾）", "ok", "", 1], ["PDF / PPT 解析", "ok"], ["課程筆記搜尋", "ok"]]),
      ...svc("開發工具", [["程式助手（Open Code）", "ok", "", 1], ["本機 MCP 伺服器", "ok", "3 個在線"], ["工作流（LangChain）", "planned"]]),
      ...svc("平台與節點", [["Portal 入口", "ok"], ["登入與權限", "ok"], ["通知服務", "ok"], ["檔案儲存", "ok"], ["實驗室主機", "ok"], ["Jetson 邊緣節點", "planned", "接上後分擔小模型"], ["備份", "ok"]]),
    ],
    headline: { tone: "ok", short: "服務正常", title: "大部分服務正常，語音轉文字比較慢", sub: "新的對話約 5 分鐘後開始；長錄音建議晚上 10 點後再送。" },
    lanes: [
      { id: "llm", name: "LLM 推論", where: "主機 GPU", running: 1, waiting: 3, wait_text: "約 5 分鐘", my_count: 1, health: "slow", jobs: [
        job("T-1042", "llm", "知識蒸餾", "講義整理", "running", { progress: 64, eta_text: "約 2 分鐘完成" }),
        job("T-1044", "llm", "對話", "第二點再講細一點…", "queued", { ...me, position: 1, eta_text: "約 2 分鐘後開始" }),
        job("T-1045", "llm", "Open Code", "程式任務", "queued", { position: 2, eta_text: "約 4 分鐘後開始" }),
        job("T-1047", "llm", "對話", "對話", "queued", { position: 3, eta_text: "約 5 分鐘後開始" })] },
      { id: "asr", name: "語音轉文字", where: "主機 GPU", running: 1, waiting: 4, wait_text: "約 12 分鐘", my_count: 1, health: "slow", jobs: [
        job("T-1040", "asr", "VOXLINK", "轉錄", "running", { progress: 30, eta_text: "約 6 分鐘完成" }),
        job("T-1043", "asr", "VOXLINK", "12/15 商業智慧.m4a", "queued", { ...me, position: 1, eta_text: "約 3 分鐘後開始" }),
        job("T-1046", "asr", "VOXLINK", "轉錄", "queued", { position: 2, eta_text: "約 8 分鐘後開始" })] },
      { id: "embed", name: "文件解析與向量化", where: "主機 CPU", running: 1, waiting: 2, wait_text: "約 1 分鐘", my_count: 0, health: "ok", jobs: [
        job("T-1048", "embed", "知識蒸餾", "PPT 解析", "running", { progress: 80, eta_text: "快好了" })] },
      { id: "batch", name: "夜間批次", where: "主機 GPU", running: 0, waiting: 2, wait_text: "22:00 開始", my_count: 0, health: "ok", jobs: [
        job("B-22", "batch", "知識蒸餾", "本週講義整理", "scheduled", { who: "排程", eta_text: "今晚 22:00" })] },
      { id: "agent", name: "程式代理工具呼叫", where: "主機 CPU", running: 0, waiting: 0, wait_text: "馬上開始", my_count: 0, health: "ok", jobs: [] },
      { id: "edge", name: "邊緣節點（小模型）", where: "Jetson", running: null, waiting: null, wait_text: "規劃中", my_count: 0, health: "planned", jobs: [] },
    ],
    events: [
      { id: "e1", start: at(0, "22:00"), end: at(0, "23:30"), type: "batch", title: "本週講義整理", impact_text: "LLM 推論期間較慢", lanes: ["LLM 推論"] },
      { id: "e2", start: at(0, "23:00"), type: "mine", title: "自動轉錄：新上傳的錄音", impact_text: "你設定的每日排程", lanes: ["語音轉文字"] },
      { id: "e3", start: at(1, "02:00"), end: at(1, "02:20"), type: "update", title: "模型更新：qwen3:14b", impact_text: "期間對話改用 gemma3:12b", lanes: ["LLM 推論"] },
      { id: "e4", start: at(1, "14:00"), end: at(1, "16:00"), type: "reservation", title: "GPU 預約：實驗室成員訓練模型", impact_text: "期間只能用小模型，轉錄暫停", lanes: ["主機 GPU"] },
      { id: "e5", start: at(5, "08:00"), end: at(5, "09:00"), type: "maintenance", title: "主機例行維護", impact_text: "所有服務暫停，排隊中的任務會保留", lanes: ["全部"] },
      { id: "e6", start: at(5, "10:00"), type: "batch", title: "每週備份", impact_text: "不影響使用", lanes: ["檔案儲存"] },
    ],
    jobs: [
      job("T-1043", "asr", "VOXLINK", "12/15 商業智慧.m4a", "queued", { ...me, position: 1, eta_text: "約 3 分鐘後開始" }),
      job("T-1044", "llm", "對話", "第二點再講細一點，順便出兩題練習題", "queued", { ...me, position: 2, conv: "demo-1" }),
      job("T-1039", "asr", "VOXLINK", "12/12 專題會議.wma", "failed", { ...me, error_hint: "檔案格式不支援", fix: "轉成 mp3 再試" }),
      job("T-1038", "llm", "對話", "企業網路三個重點", "done", { ...me, conv: "demo-1", at: at(0, "00:05") }),
      job("T-1036", "asr", "VOXLINK", "12/10 企業電腦網路.m4a", "done", { ...me, at: at(0, "00:01") }),
    ],
    doneToday: { n: 9, sub: "6 個對話、3 個轉錄" },
    connectors: [["V", "VOXLINK 逐字稿", "上課錄音轉成的文字稿", true], ["知", "課程筆記（知識蒸餾）", "整理好的講義與重點", true], ["G", "Google Drive", "讀取你的文件與簡報"], ["GH", "GitHub", "讀取程式庫與議題"], ["N", "Notion", "讀取筆記頁面"]],
    plugins: [["OC", "Open Code", "程式助手，在終端機或這裡使用", true], ["A", "Aider", "另一個終端機程式代理", false], ["C", "Continue", "在 VS Code 裡用本機模型", false], ["LC", "LangChain 工作流", "把多個步驟串成自動流程", null]],
    mcps: [["filesystem", "~/projects，程式助手和對話可讀", "11 個工具"], ["sqlite-lab", "實驗室感測資料庫，唯讀", "6 個工具"], ["voxlink-mcp", "查詢與下載逐字稿", "4 個工具"]],
    tools: [["think", "深入思考", "回答前先想久一點", false], ["notes", "我的課程筆記", "知識蒸餾整理好的講義", true], ["vox", "VOXLINK 逐字稿", "上課錄音的文字稿", true], ["drive", "Google Drive", "尚未連接，先到設定連接", false], ["web", "網路搜尋", "會把問題送到外部，預設關閉", false]],
    toast: { title: "轉錄完成：12/10 企業電腦網路", sub: "T-1036 · 你在哪個 App 都會收到這個通知", go: "tasks" },
    convs: [
      { id: "demo-1", title: "企業網路三個重點", model: "qwen3:14b", msgs: [
        { role: "user", content: "幫我把這堂課的逐字稿整理成三個重點，每點附上老師舉的例子。", files: [{ name: "12/10 企業電腦網路 · 逐字稿", src: "VOXLINK", text: "" }] },
        { role: "assistant", content: "這堂課的三個重點：\n\n1. **VLAN 切分**：同一台交換器分成多個廣播網域。老師舉的例子是把學生宿舍和行政單位切開，彼此看不到對方的廣播。\n2. **OSPF 區域設計**：用 Area 0 當骨幹，其他區域都接回骨幹，路由表才不會無限長大。\n3. **NAT 與 PAT**：校內很多私有 IP 共用一個對外 IP，用連接埠區分是哪台電腦的連線。", meta: { model: "qwen3:14b", tps: 42, secs: 4.1, ctx: 3110 } },
        { role: "user", content: "第二點再講細一點，順便幫我出兩題練習題。" }] },
      ...[["VOXLINK 需求整理", true], ["商業智慧考前複習"], ["OSPF 練習題"], ["MQTT 論文摘要修改"], ["多益單字測驗"], ["Jetson 跑模型的記憶體"]]
        .map(([title, star], i) => ({ id: "demo-" + (i + 2), title, star: !!star, model: "qwen3:14b", msgs: [{ role: "user", content: title }, { role: "assistant", content: "（示範對話）" }] })),
    ].map((c, i) => ({ created: Date.now() - i * 6e6, updated: Date.now() - i * 6e6, star: false, ...c })),
    wait: { title: "排隊中：你是第 2 位", sub: "前面有 1 個講義整理、1 個你自己的轉錄。輪到時會自動開始，約 5 分鐘後。完成時會通知你。" },
  };
})();
