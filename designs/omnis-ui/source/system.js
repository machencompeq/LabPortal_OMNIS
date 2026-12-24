(function () {
  var APPS = [{"id": "TOOL-01", "cat": "TOOL", "name": "地端 LLM 模型", "brief": "自架大型語言模型，OpenAI 相容 API；先做 Portal 對話，之後接 OpenCode", "status": "運作中", "owner": "", "url": 1, "deps": [], "confidential": false, "updated": "2026-12-15"}, {"id": "TOOL-02", "cat": "TOOL", "name": "VoxLink（聲鏈）", "brief": "Voice eXtraction & Linkage：錄音轉成逐字稿", "status": "運作中", "owner": "", "url": 1, "deps": ["TOOL-01"], "confidential": false, "updated": "2026-12-14"}, {"id": "TOOL-04", "cat": "TOOL", "name": "地端 OCR 與掃描件結構化提取器", "brief": "掃描件、照片先 OCR，再抽成結構化欄位（表格、表單、發票），全程地端", "status": "規劃中", "owner": "", "url": 0, "deps": ["TOOL-01"], "confidential": false, "updated": "2026-12-14"}, {"id": "TOOL-03", "cat": "TOOL", "name": "課程知識鏈轉 SKILLS", "brief": "把一門課的逐字稿與講義，轉成 AI 可以直接掛載的 SKILL 包", "status": "規劃中", "owner": "", "url": 0, "deps": ["TOOL-02", "TOOL-04", "LEARNING-01"], "confidential": false, "updated": "2026-12-14"}, {"id": "LEARNING-01", "cat": "LEARNING", "name": "NoteDistill（筆記蒸餾器）", "brief": "把兩小時密密麻麻的逐字稿，提煉成高純度的核心知識", "status": "規劃中", "owner": "", "url": 0, "deps": ["TOOL-01", "TOOL-02"], "confidential": false, "updated": "2026-12-14"}, {"id": "LEARNING-02", "cat": "LEARNING", "name": "SKILLS / PLUGIN 包", "brief": "實驗室自製的 Skill 與 Plugin 套件庫", "status": "規劃中", "owner": "", "url": 0, "deps": [], "confidential": false, "updated": "2026-12-14"}, {"id": "LEARNING-03", "cat": "LEARNING", "name": "過去課程 SKILLS", "brief": "歷年課程已轉成 SKILL 的知識包，可直接掛載", "status": "規劃中", "owner": "", "url": 0, "deps": ["TOOL-03"], "confidential": false, "updated": "2026-12-14"}, {"id": "LEARNING-04", "cat": "LEARNING", "name": "EEClass 課程包與行事曆", "brief": "受邀者輸入自己的 EEClass 帳密，爬下課程公告、作業、教材與行事曆，打包成 zip 下載", "status": "運作中", "owner": "", "url": 1, "deps": ["SYSTEM-05"], "confidential": false, "updated": "2026-12-14"}, {"id": "LEARNING-05", "cat": "LEARNING", "name": "計劃案", "brief": "研究計畫與申請案的文件與進度", "status": "規劃中", "owner": "", "url": 0, "deps": [], "confidential": false, "updated": "2026-12-14"}, {"id": "WEBAPP-01", "cat": "WEBAPP", "name": "SDGS", "brief": "SDGs 卡牌學習遊戲（CardLearn SDGs 5.0）", "status": "運作中", "owner": "", "url": 1, "deps": [], "confidential": false, "updated": "2026-12-15"}, {"id": "WEBAPP-02", "cat": "WEBAPP", "name": "STATAI", "brief": "設計規範 RAG 知識庫問答", "status": "開發中", "owner": "", "url": 0, "deps": ["TOOL-01"], "confidential": false, "updated": "2026-12-14"}, {"id": "WEBAPP-03", "cat": "WEBAPP", "name": "股市／期貨／比特幣 研究報告", "brief": "環境、政府、市場、產業研究，加上技術／基本／籌碼／消息面分析，自動產出報告", "status": "規劃中", "owner": "", "url": 0, "deps": ["TOOL-01", "SYSTEM-05"], "confidential": false, "updated": "2026-12-14"}, {"id": "WEBAPP-04", "cat": "WEBAPP", "name": "旅遊", "brief": "3D 互動旅遊手冊：行程、路線規劃與景點地圖（第一版：小琉球）", "status": "開發中", "owner": "", "url": 0, "deps": [], "confidential": false, "updated": "2026-12-14"}, {"id": "WEBAPP-05", "cat": "WEBAPP", "name": "試衣間", "brief": "線上試衣間", "status": "開發中", "owner": "", "url": 0, "deps": [], "confidential": false, "updated": "2026-12-14"}, {"id": "INDUSTRY-01", "cat": "INDUSTRY", "name": "COMPEQ", "brief": "敬鵬產學合作工作區", "status": "規劃中", "owner": "", "url": 0, "deps": ["SYSTEM-06"], "confidential": true, "updated": "2026-12-14"}, {"id": "INDUSTRY-02", "cat": "INDUSTRY", "name": "麥味登", "brief": "麥味登產學合作工作區", "status": "規劃中", "owner": "", "url": 0, "deps": ["SYSTEM-06"], "confidential": true, "updated": "2026-12-14"}, {"id": "SYSTEM-01", "cat": "SYSTEM", "name": "監控分析", "brief": "GPU／CPU 算力負載、API 延遲與 Token 消耗觀測", "status": "規劃中", "owner": "", "url": 0, "deps": ["TOOL-01"], "confidential": false, "updated": "2026-12-14"}, {"id": "SYSTEM-02", "cat": "SYSTEM", "name": "權限系統（RBAC）", "brief": "角色分級：教授、碩博生、專題生與產學專案的權限控管", "status": "規劃中", "owner": "", "url": 0, "deps": [], "confidential": false, "updated": "2026-12-14"}, {"id": "SYSTEM-03", "cat": "SYSTEM", "name": "算力排程與任務佇列", "brief": "統一調度語音轉錄、筆記蒸餾、財經分析與地端 LLM 的顯存資源", "status": "開發中", "owner": "", "url": 0, "deps": ["TOOL-01", "TOOL-02", "LEARNING-01", "WEBAPP-03"], "confidential": false, "updated": "2026-12-14"}, {"id": "SYSTEM-04", "cat": "SYSTEM", "name": "SKILLS / MCP 註冊市集", "brief": "一鍵掛載、更新與管理課程知識包及內部工具插件", "status": "規劃中", "owner": "", "url": 0, "deps": ["LEARNING-02", "LEARNING-03"], "confidential": false, "updated": "2026-12-14"}, {"id": "SYSTEM-05", "cat": "SYSTEM", "name": "自動化排程與通知中樞", "brief": "定時觸發每日市場研究報告、EEClass 同步與完稿推播", "status": "開發中", "owner": "", "url": 0, "deps": ["WEBAPP-03", "LEARNING-04"], "confidential": false, "updated": "2026-12-14"}, {"id": "SYSTEM-06", "cat": "SYSTEM", "name": "產學工作區隔離與稽核", "brief": "COMPEQ、麥味登等機密資料獨立儲存、強制走地端模型並留存操作日誌", "status": "規劃中", "owner": "", "url": 0, "deps": ["INDUSTRY-01", "INDUSTRY-02", "TOOL-01", "SYSTEM-02"], "confidential": false, "updated": "2026-12-14"}, {"id": "SYSTEM-07", "cat": "SYSTEM", "name": "微服務狀態與容器控制台", "brief": "監控 SDGS、STATAI 等 WebApp 的運行健康度、錯誤日誌與重啟管理", "status": "規劃中", "owner": "", "url": 0, "deps": ["WEBAPP-01", "WEBAPP-02", "WEBAPP-03", "WEBAPP-04", "WEBAPP-05"], "confidential": false, "updated": "2026-12-14"}];
  var CATS = {"TOOL": {"label": "工具", "desc": "給實驗室所有人共用的底層能力", "color": "#B4600F", "icon": "wrench", "parent": null}, "LEARNING": {"label": "學習", "desc": "課程知識的取得、提煉與封裝", "color": "#1F7A5C", "icon": "book", "parent": null}, "WEBAPP": {"label": "網頁應用", "desc": "對外或對內提供服務的獨立網站", "color": "#5B4BB5", "icon": "globe", "parent": null}, "INDUSTRY": {"label": "產學", "desc": "合作企業的機密工作區，一律地端處理", "color": "#A83A3A", "icon": "factory", "parent": null}, "SYSTEM": {"label": "系統", "desc": "支撐以上所有應用的平台基礎設施", "color": "#2F5F9E", "icon": "server", "parent": null}};
  var byId = {}; APPS.forEach(function (a) { byId[a.id] = a; });
  var $ = function (id) { return document.getElementById(id); };
  var esc = function (s) { return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); };
  var note = function (t) { if (window.__omnisNote) window.__omnisNote(t); };

  var IC = {
    chat: '<path d="M4 5h16v11H9l-5 4z"/>', plus: '<path d="M12 5v14M5 12h14"/>', side: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
    folder: '<path d="M3 7h6l2 2h10v10H3z"/>', key: '<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M17 6l3 3"/>', send: '<path d="M12 19V5M6 11l6-6 6 6"/>',
    clip: '<path d="M20 11l-8.5 8.5a5 5 0 0 1-7-7L13 4a3.5 3.5 0 0 1 5 5l-8.5 8.5a2 2 0 0 1-3-3L14 7"/>', bulb: '<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9V16h7v-2.1A6 6 0 0 0 12 3z"/>',
    down: '<path d="M6 9l6 6 6-6"/>', dl: '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>', ext: '<path d="M14 4h6v6M20 4l-9 9M18 14v6H4V6h6"/>',
    wrench: '<path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L4 17l3 3 5.3-5.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.5-.5-.5-2.5z"/>', mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
    upload: '<path d="M12 20V9M7 14l5-5 5 5M5 4h14"/>', check: '<path d="M5 12l5 5 9-10"/>', alert: '<path d="M12 8v5M12 16.5v.5M10.3 3.9 2.4 18a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/>',
    grid: '<rect x="4" y="4" width="7" height="7" rx="1"/><rect x="13" y="4" width="7" height="7" rx="1"/><rect x="4" y="13" width="7" height="7" rx="1"/><rect x="13" y="13" width="7" height="7" rx="1"/>',
    pulse: '<path d="M3 12h4l3-7 4 14 3-7h4"/>', list: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>', server: '<rect x="3" y="4" width="18" height="7" rx="1.5"/><rect x="3" y="13" width="18" height="7" rx="1.5"/><path d="M7 7.5h.01M7 16.5h.01"/>',
    shield: '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/>', cal: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>', clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    retry: '<path d="M4 4v6h6M20 20v-6h-6M5 15a8 8 0 0 0 14 2M19 9A8 8 0 0 0 5 7"/>', doc: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M9 13h6M9 17h6"/>', back: '<path d="M15 6l-6 6 6 6"/>'
  };
  IC.home = '<path d="M3 11 12 4l9 7"/><path d="M5 10v10h14V10"/>';
  IC.book = '<path d="M4 5a2 2 0 0 1 2-2h14v16H6a2 2 0 0 0-2 2z"/><path d="M4 19a2 2 0 0 1 2-2h14"/>';
  IC.globe = '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>';
  IC.factory = '<path d="M3 21V9l6 4V9l6 4V5h6v16z"/>';
  IC.pin = '<path d="M12 17v5M5 17h14l-2-5V5h1V3H6v2h1v7z"/>';
  IC.search = '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>';
  IC.logout = '<path d="M10 17l5-5-5-5M15 12H3M12 3h7v18h-7"/>';
  IC.stop = '<rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" stroke="none"/>';
  IC.copy = '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/>';
  IC.more = '<circle cx="5" cy="12" r="1.5" fill="currentColor"/><circle cx="12" cy="12" r="1.5" fill="currentColor"/><circle cx="19" cy="12" r="1.5" fill="currentColor"/>';
  IC.split = '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M14 4v16"/>';
  IC.pencil = '<path d="M4 20h4l10-10-4-4L4 16z"/>';
  var icon = function (n) { return '<svg class="i" viewBox="0 0 24 24" aria-hidden="true">' + (IC[n] || "") + "</svg>"; };
  var pill = function (s) {
    var k = s === "運作中" ? "ok" : s === "開發中" ? "dev" : s === "故障" ? "bad" : "";
    return '<span class="pill ' + k + '">' + esc(s) + "</span>";
  };

  // ── 示範資料（數字全部是示範，不是量測值）──────────────────
  var SHARE = { // 占總資源的 24 小時平均 %：CPU、記憶體、GPU 時間
    "TOOL-01": [6, 18, 41], "TOOL-02": [9, 6, 22], "LEARNING-04": [2, 3, 0], "WEBAPP-02": [1, 2, 0], "WEBAPP-04": [1, 2, 0],
    "WEBAPP-05": [2, 3, 9], "SYSTEM-03": [1, 1, 0], "SYSTEM-05": [1, 1, 0]
  };
  var NOW_SHARE = { "TOOL-01": [4, 18, 100], "TOOL-02": [12, 5, 0], "LEARNING-04": [1, 3, 0], "WEBAPP-05": [0, 3, 0] };
  var EXTERNAL = { "WEBAPP-01": "部署在外部主機，不占實驗室資源" };

  // ── 共用：入口頁首麵包屑 ───────────────────────────────
  var PORTAL_RE = /^#\/(|table(\?.*)?|TOOL|LEARNING|WEBAPP|INDUSTRY|SYSTEM)$/;
  function crumbs(list) {
    $("crumbs").innerHTML = list.map(function (c, i) { return i < list.length - 1 && c[1] ? '<a href="' + c[1] + '"' + (PORTAL_RE.test(c[1]) ? ' data-portal="' + c[1] + '"' : "") + '>' + esc(c[0]) + "</a> ›" : "<span>" + esc(c[0]) + "</span>"; }).join(" ");
  }

  // ── 統一版型 ───────────────────────────────────────────
  var TAB_ORDER = [["main", "主要功能"], ["records", "紀錄"], ["status", "服務狀態"], ["download", "下載"], ["help", "說明"]];
  function appShell(a, base, tabs, cur, body, opts) {
    opts = opts || {};
    crumbs([["首頁", "#/"], [CATS[a.cat] ? CATS[a.cat].label : a.cat, "#/" + a.cat], [a.name, ""]]);
    var open = opts.openHref ? '<a class="btn primary" href="' + opts.openHref + '">' + icon("ext") + "開啟系統</a>" : a.url ? '<a class="btn primary" href="#" data-open="' + esc(a.name) + '">' + icon("ext") + "開啟系統</a>" : '<button class="btn" disabled title="還沒有入口">尚未開放</button>';
    if (opts.inside) {
      crumbs([["首頁", "#/"], [a.name, opts.backHref || "#/"], ["系統內", ""]]);
      return sysHead(a.name, opts.icon || "wrench", base, tabs, cur, ["狀態與說明", opts.backHref || "#/"]) + body;
    }
    var head = '<section class="app-head"><div class="app-ico">' + icon(opts.icon || "wrench") + '</div><div class="grow"><h1>' + esc(a.name) + " " + pill(a.status) + "</h1><p>" + esc(opts.brief || a.brief || "") + "</p></div>" + (opts.noOpen ? "" : open) + "</section>";
    var t = '<nav class="tabs" aria-label="' + esc(a.name) + ' 分頁">' + tabs.map(function (x) { return '<a href="' + base + "/" + x[0] + '"' + (x[0] === cur ? ' aria-current="page"' : "") + ">" + esc(x[1]) + "</a>"; }).join("") + "</nav>";
    return head + t + body;
  }

  // 圖表小工具（全部示範資料）
  function lineChart(series, o) {
    // series: [{name, color, pts:[..]}], o: {max, unit, labels:[..], h}
    var W = 760, H = o.h || 200, L = 44, T = 10, B = 26, n = series[0].pts.length, max = o.max || 100;
    var x = function (i) { return L + (W - L - 10) * i / (n - 1); }, y = function (v) { return T + (H - T - B) * (1 - v / max); };
    var s = '<svg class="chart" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' + esc(o.label || "") + '">';
    [0, .25, .5, .75, 1].forEach(function (f) { var v = max * f; s += '<line x1="' + L + '" x2="' + (W - 10) + '" y1="' + y(v) + '" y2="' + y(v) + '" stroke="#EEF1F4"/><text x="' + (L - 6) + '" y="' + (y(v) + 4) + '" text-anchor="end">' + (Math.round(v * 10) / 10) + (o.unit || "") + "</text>"; });
    series.forEach(function (sr) {
      var pts = sr.pts.map(function (v, i) { return x(i) + "," + y(v); }).join(" ");
      if (sr.area) s += '<polygon points="' + pts + " " + x(n - 1) + "," + y(0) + " " + x(0) + "," + y(0) + '" fill="' + sr.color + '" fill-opacity=".12"/>';
      s += '<polyline fill="none" stroke="' + sr.color + '" stroke-width="2" points="' + pts + '"/>';
      sr.pts.forEach(function (v, i) { s += '<circle cx="' + x(i) + '" cy="' + y(v) + '" r="7" fill="transparent" data-tip="' + esc((o.labels ? o.labels[i] + "・" : "") + sr.name + "：" + v + (o.unit || "")) + '"/>'; });
    });
    if (o.labels) o.labels.forEach(function (t, i) { if (i % (o.every || 1) === 0) s += '<text x="' + x(i) + '" y="' + (H - 6) + '" text-anchor="middle">' + esc(t) + "</text>"; });
    s += "</svg>";
    if (series.length > 1) s += '<div class="legend">' + series.map(function (sr) { return '<span><i style="background:' + sr.color + '"></i>' + esc(sr.name) + "</span>"; }).join("") + "</div>";
    return s;
  }
  function barChart(groups, o) {
    // groups: [{label, parts:[{name,color,v}]}] 堆疊長條；o: {unit, max, h}
    var W = 760, H = o.h || 200, L = 44, T = 10, B = 26, n = groups.length;
    var max = o.max || Math.max.apply(null, groups.map(function (g) { return g.parts.reduce(function (a, p) { return a + p.v; }, 0); })) * 1.15;
    var bw = (W - L - 10) / n, y = function (v) { return T + (H - T - B) * (1 - v / max); };
    var s = '<svg class="chart" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' + esc(o.label || "") + '">';
    [0, .5, 1].forEach(function (f) { var v = max * f; s += '<line x1="' + L + '" x2="' + (W - 10) + '" y1="' + y(v) + '" y2="' + y(v) + '" stroke="#EEF1F4"/><text x="' + (L - 6) + '" y="' + (y(v) + 4) + '" text-anchor="end">' + Math.round(v) + (o.unit || "") + "</text>"; });
    groups.forEach(function (g, i) {
      var base = 0, cx = L + bw * i + bw / 2, w = Math.min(bw * .6, 48);
      g.parts.forEach(function (p) { var top = base + p.v; s += '<rect x="' + (cx - w / 2) + '" y="' + y(top) + '" width="' + w + '" height="' + Math.max(y(base) - y(top), 0) + '" rx="3" fill="' + p.color + '" data-tip="' + esc(g.label + "・" + p.name + "：" + p.v + (o.unit || "")) + '"/>'; base = top; });
      s += '<text x="' + cx + '" y="' + (H - 6) + '" text-anchor="middle">' + esc(g.label) + "</text>";
    });
    s += "</svg>";
    var names = {}; groups.forEach(function (g) { g.parts.forEach(function (p) { names[p.name] = p.color; }); });
    if (Object.keys(names).length > 1) s += '<div class="legend">' + Object.keys(names).map(function (k) { return '<span><i style="background:' + names[k] + '"></i>' + esc(k) + "</span>"; }).join("") + "</div>";
    return s;
  }
  function pairChart(rows, o) {
    // rows: [[label, est, actual]]；淺色預估、深色實際
    var W = 760, H = o.h || 210, L = 44, T = 10, B = 28, n = Math.max(rows.length, 1);
    var max = Math.max.apply(null, rows.map(function (r) { return Math.max(r[1], r[2]); }).concat([1])) * 1.15;
    var gw = (W - L - 10) / n, bw = Math.min(gw * .32, 26), y = function (v) { return T + (H - T - B) * (1 - v / max); };
    var s = '<svg class="chart" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' + esc(o.label || "") + '">';
    [0, .5, 1].forEach(function (f) { var v = max * f; s += '<line x1="' + L + '" x2="' + (W - 10) + '" y1="' + y(v) + '" y2="' + y(v) + '" stroke="#EEF1F4"/><text x="' + (L - 6) + '" y="' + (y(v) + 4) + '" text-anchor="end">' + Math.round(v) + (o.unit || "") + "</text>"; });
    rows.forEach(function (r, i) {
      var cx = L + gw * i + gw / 2;
      s += '<rect x="' + (cx - bw - 2) + '" y="' + y(r[1]) + '" width="' + bw + '" height="' + Math.max(y(0) - y(r[1]), 0) + '" rx="3" fill="var(--c1)" opacity=".35" data-tip="' + esc(r[0] + "・預估：" + r[1] + (o.unit || "")) + '"/>';
      s += '<rect x="' + (cx + 2) + '" y="' + y(r[2]) + '" width="' + bw + '" height="' + Math.max(y(0) - y(r[2]), 0) + '" rx="3" fill="' + (r[2] > r[1] ? "var(--c2)" : "var(--c1)") + '" data-tip="' + esc(r[0] + "・實際：" + r[2] + (o.unit || "")) + '"/>';
      s += '<text x="' + cx + '" y="' + (H - 8) + '" text-anchor="middle">' + esc(r[0]) + "</text>";
    });
    s += "</svg>";
    s += '<div class="legend"><span><i style="background:var(--c1);opacity:.35"></i>預估等待</span><span><i style="background:var(--c1)"></i>實際（準時或更快）</span><span><i style="background:var(--c2)"></i>實際（比預估久）</span></div>';
    return s;
  }
  function hbars(rows, o) {
    // rows: [[label, value, color]] 橫條；o: {unit}
    var W = 760, L = 190, rh = 26, H = rows.length * rh + 6, max = Math.max.apply(null, rows.map(function (r) { return r[1]; }).concat([1]));
    var s = '<svg class="chart" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' + esc(o.label || "") + '">';
    rows.forEach(function (r, i) {
      var y = i * rh + 3, w = (W - L - 70) * r[1] / max;
      s += '<text class="lbl" x="0" y="' + (y + 15) + '">' + esc(r[0]) + '</text><rect x="' + L + '" y="' + (y + 4) + '" width="' + w + '" height="' + (rh - 10) + '" rx="3" fill="' + (r[2] || "var(--c1)") + '" data-tip="' + esc(r[0] + "：" + r[1] + (o.unit || "")) + '"/><text x="' + (L + w + 6) + '" y="' + (y + 15) + '">' + r[1] + (o.unit || "") + "</text>";
    });
    return s + "</svg>";
  }
  function bandChart(rows) {
    // rows: [[label, [[start,end,color,tip]...]]] 24 小時時段帶
    var pct = function (h) { return (h / 24 * 100) + "%"; };
    return '<div class="band">' + rows.map(function (r) {
      return '<div class="row"><span>' + esc(r[0]) + '</span><div class="track">' + r[1].map(function (b) { return '<i style="left:' + pct(b[0]) + ";width:" + (Math.max(b[1] - b[0], .2) / 24 * 100) + "%;background:" + b[2] + '" data-tip="' + esc(b[3] || r[0]) + '"></i>'; }).join("") + "</div></div>";
    }).join("") + '<div class="row"><span></span><div class="axis"><span>00:00</span><span>06:00</span><span>12:00</span><span>18:00</span><span>24:00</span></div></div></div>';
  }
  function statTile(k, v, d, cls, sparkHtml) { return '<div class="stat"><div class="k">' + k + '</div><div class="v' + (cls ? " " + cls : "") + '">' + v + "</div>" + (d ? '<div class="d">' + d + "</div>" : "") + (sparkHtml || "") + "</div>"; }
  function seq(seed, n, lo, hi) { var out = [], v = (lo + hi) / 2; for (var i = 0; i < n; i++) { v = Math.max(lo, Math.min(hi, v + Math.sin(i * 1.7 + seed) * (hi - lo) * .18 + Math.cos(i * .6 + seed * 2) * (hi - lo) * .08)); out.push(Math.round(v * 10) / 10); } return out; }
  var HOURS = []; for (var hh = 0; hh < 24; hh++) HOURS.push((hh < 10 ? "0" : "") + hh + ":00");
  var DAYS7 = ["12/10", "12/11", "12/12", "12/13", "12/14", "12/15", "今天"];

  // 服務狀態頁：左側子導覽（總覽｜佇列｜排程｜用量）＋圖表；每個系統同一個樣子
  var ST_NAV = [["overview", "總覽", "pulse"], ["health", "健康", "shield"], ["queue", "佇列", "list"], ["schedule", "排程", "grid"], ["usage", "用量", "chat"]];
  var HS = { ok: ["ok", "正常"], slow: ["dev", "變慢"], bad: ["bad", "中斷"], off: ["", "尚未啟用"] };
  function healthSum(h) {
    var slow = h.nodes.filter(function (n) { return n.st === "slow"; }), bad = h.nodes.filter(function (n) { return n.st === "bad"; });
    return { st: bad.length ? "bad" : slow.length ? "slow" : "ok", n: h.nodes.filter(function (n) { return n.st === "ok"; }).length, all: h.nodes.length,
      txt: bad.length ? "有 " + bad.length + " 項中斷，現在不能用" : slow.length ? "可以用，有 " + slow.length + " 項變慢" : "整條鏈都正常，可以用" };
  }
  function healthChain(h) {
    return '<ol class="hc">' + h.nodes.map(function (n) { return '<li class="' + n.st + '"><b>' + esc(n.n) + '</b><span class="muted">' + esc(n.role) + '</span><span class="pill ' + HS[n.st][0] + '">' + HS[n.st][1] + '</span><span class="ms">' + esc(n.ms) + "</span></li>"; }).join("") + "</ol>";
  }
  function healthBody(h) {
    var m = healthSum(h);
    return '<div class="status-banner hl-banner ' + m.st + '">' + icon(m.st === "ok" ? "check" : "alert") + m.txt + " <span>" + m.n + " / " + m.all + ' 項正常・15 秒前檢查</span><button class="btn sm" style="margin-left:auto" data-note="線上版會立刻重新檢查整條鏈。">' + icon("retry") + "重新檢查</button></div>" +
      '<div class="card chart-card" style="margin-top:14px"><h2>你按下去之後會經過的服務</h2><p class="muted" style="margin:-6px 0 14px">由左到右就是請求走的順序。中間任何一格變紅，後面的就到不了。</p>' + healthChain(h) + "</div>" +
      '<div class="card"><h2>每一項出問題時，對你的影響</h2><table class="table"><thead><tr><th>服務</th><th>現在</th><th>出問題時會怎樣</th><th class="hide-s">你可以怎麼做</th></tr></thead><tbody>' +
      h.nodes.map(function (n) { return "<tr><td><b>" + esc(n.n) + '</b></td><td><span class="pill ' + HS[n.st][0] + '">' + HS[n.st][1] + "</span></td><td>" + esc(n.hit) + '</td><td class="hide-s">' + esc(n.act) + "</td></tr>"; }).join("") + "</tbody></table></div>" +
      '<div class="card"><h2>最近 30 天</h2><p class="muted" style="margin:-6px 0 12px">一格是一天，最右邊是今天。綠色正常、黃色變慢、紅色中斷過。</p><div class="up">' +
      h.nodes.map(function (n) { var t = ""; for (var i = 0; i < 30; i++) { var c = (n.hist || {})[i] || (i === 29 ? n.st : "ok"); t += '<i class="' + c + '" data-tip="' + (i === 29 ? "今天" : (29 - i) + " 天前") + "：" + HS[c][1] + '"></i>'; } return "<span>" + esc(n.n) + '</span><div class="days">' + t + '</div><span class="pct">' + n.up + "</span>"; }).join("") + "</div></div>" +
      '<div class="card"><h2>最近的異常</h2><ul class="q-list">' + h.events.map(function (e) { return '<li><span class="muted" style="width:96px">' + e[0] + '</span><span class="who">' + esc(e[1]) + '</span><span class="muted">' + esc(e[2]) + "</span></li>"; }).join("") + "</ul></div>" +
      '<div class="card"><h2>也會受影響的應用</h2><p class="muted" style="margin:-6px 0 10px">這些應用用到同一條鏈，這裡出問題時它們也會慢或停。</p>' + related(h.rel) + "</div>";
  }
  function statusPage(base, sub, d) {
    sub = ST_NAV.some(function (x) { return x[0] === sub; }) ? sub : "overview";
    var nav = '<nav class="a-nav" aria-label="服務狀態"><div class="a-h">服務狀態</div>' + ST_NAV.map(function (x) { return '<a href="' + base + "/status/" + x[0] + '"' + (x[0] === sub ? ' aria-current="page"' : "") + ">" + icon(x[2]) + x[1] + "</a>"; }).join("") + "</nav>";
    var body;
    if (sub === "overview") {
      body = '<div class="status-banner">' + icon(d.ok ? "check" : "alert") + d.headline + " <span>" + d.sub + "</span></div>" +
        '<div class="stats" style="margin-top:14px">' + d.tiles.map(function (t) { return statTile(t[0], t[1], t[2], t[3], t[4]); }).join("") + "</div>" +
        '<div class="card chart-card" style="margin-bottom:14px"><h2 style="display:flex;align-items:center">應用鏈健康<a class="btn sm" style="margin-left:auto;font-weight:400" href="' + base + '/status/health">看每一項</a></h2>' + healthChain(d.health) + "</div>" +
        '<div class="charts2"><div class="card chart-card"><h2>' + d.main[0] + '</h2><p class="muted" style="margin:-6px 0 10px">' + d.main[1] + "</p>" + d.main[2] + "</div>" +
        (d.second ? '<div class="card chart-card"><h2>' + d.second[0] + '</h2><p class="muted" style="margin:-6px 0 10px">' + d.second[1] + "</p>" + d.second[2] + "</div>" : "") + "</div>";
    } else if (sub === "health") {
      body = healthBody(d.health);
    } else if (sub === "queue") {
      var L = d.lane || { holder: null, waiting: [] }, hd = L.holder;
      var lane = '<div class="lane">' +
        '<div class="lane-box gpu' + (hd ? "" : " idle") + '"><div class="lb-h">' + icon("pulse") + esc(L.title || "顯示卡現在給誰") + "</div>" +
        (hd ? "<b>" + esc(hd[0]) + '</b><span class="muted">' + esc(hd[1]) + '</span><div class="bar"><i style="width:' + hd[2] + '%"></i></div><span class="muted">' + esc(hd[3]) + "</span>" : '<b>' + esc(L.idle || "沒有人在用") + '</b><span class="muted">送出就會馬上開始</span>') + "</div>" +
        '<div class="lane-arrow" aria-hidden="true">←</div>' +
        '<ol class="lane-q">' + (L.waiting.length ? L.waiting.map(function (w, k) {
          return "<li" + (w.me ? ' class="me"' : "") + '><span class="pos">' + (k + 1) + '</span><div class="grow"><b>' + esc(w.name) + '</b><span class="muted">' + esc(w.what) + '</span></div><div class="est"><span class="muted">預估等</span><b>' + esc(w.est) + "</b></div></li>";
        }).join("") : '<li class="none">沒有人在排隊，送出就會馬上處理</li>') + "</ol></div>";
      var tbl = '<table class="table"><thead><tr><th>順位</th><th>誰</th><th>工作</th><th class="hide-s">送出</th><th>預估開始</th><th>預估等待</th><th>已經等了</th></tr></thead><tbody>' +
        (L.waiting.length ? L.waiting.map(function (w, k) { return "<tr" + (w.me ? ' style="background:var(--accent-soft)"' : "") + '><td class="num">' + (k + 1) + "</td><td>" + esc(w.name) + "</td><td>" + esc(w.what) + '</td><td class="hide-s">' + esc(w.time) + "</td><td>" + esc(w.start) + "</td><td>" + esc(w.est) + "</td><td>" + esc(w.waited) + "</td></tr>"; }).join("") : '<tr><td colspan="7" class="muted">目前沒有人在排隊</td></tr>') + "</tbody></table>";
      var ea = d.estAct || [], diffs = ea.map(function (r) { return Math.abs(r[2] - r[1]); }), over = ea.filter(function (r) { return r[2] > r[1]; }).length, within = ea.filter(function (r) { return Math.abs(r[2] - r[1]) <= (d.estTol || 10); }).length;
      var avg = diffs.length ? Math.round(diffs.reduce(function (a, b) { return a + b; }, 0) / diffs.length) : 0, mx = Math.max.apply(null, ea.map(function (r) { return r[2]; }).concat([0]));
      var acc = '<div class="acc">' + statTile("預估平均誤差", "±" + avg + " <small>" + (d.estUnit || "秒").trim() + "</small>", "最近 " + ea.length + " 件") +
        statTile("實際比預估久", over + " <small>/ " + ea.length + " 件</small>", "預估偏樂觀的件數", over > ea.length / 2 ? "warn" : "") +
        statTile("最長實際等待", mx + " <small>" + (d.estUnit || "秒").trim() + "</small>", "多半是排在大工作後面") +
        statTile("預估準確率", Math.round(within * 100 / Math.max(ea.length, 1)) + "<small>%</small>", "誤差在 " + (d.estTol || 10) + " " + (d.estUnit || "秒").trim() + " 內", "ok") + "</div>";
      body = '<div class="card chart-card"><h2>現在的隊伍</h2><p class="muted" style="margin:-6px 0 12px">左邊是正在做的工作，右邊是排在後面的工作，順序就是真正會被處理的順序。你的那一筆有框線。</p>' + lane + "</div>" +
        '<div class="card"><h2>排隊中的工作</h2><div class="tbl-x">' + tbl + "</div></div>" +
        '<div class="card chart-card"><h2>預估等待 vs 實際等待（最近 ' + ea.length + ' 件）</h2><p class="muted" style="margin:-6px 0 10px">淺色是送出時告訴你的預估，深色是實際等到開始的時間。兩條差很多代表預估要調。</p>' + acc + pairChart(ea, { unit: d.estUnit || " 秒", label: "預估與實際等待" }) + "</div>" +
        '<div class="card chart-card"><h2>每小時排隊件數與平均等待（今天）</h2><p class="muted" style="margin:-6px 0 10px">長條是那一小時送進來的件數，線是平均等多久才開始。</p>' + d.queueChart + "</div>" +
        '<p class="muted" style="margin-top:12px">' + d.foot + "</p>";
    } else if (sub === "schedule") {
      body = '<div class="card chart-card"><h2>一天的時段怎麼分</h2><p class="muted" style="margin:-6px 0 10px">同一張顯示卡，什麼時候給誰。滑過色帶看說明。</p>' + bandChart(d.bands) + "</div>" +
        '<div class="card"><h2>接下來會變慢或暫停的時間</h2><table class="table"><thead><tr><th>時間</th><th>什麼事</th><th>對你的影響</th></tr></thead><tbody>' + d.upcoming.map(function (r) { return "<tr><td>" + r[0] + "</td><td>" + esc(r[1]) + "</td><td>" + esc(r[2]) + "</td></tr>"; }).join("") + "</tbody></table></div>" +
        '<div class="card"><h2>保留時段</h2><p class="muted" style="margin:0 0 8px">負責人把某段時間留給一個專案時，其他工作全部讓路。</p>' + (d.reservations.length ? '<ul class="q-list">' + d.reservations.map(function (r) { return '<li><span class="who">' + esc(r[0]) + '</span><span class="muted">' + esc(r[1]) + "</span></li>"; }).join("") + "</ul>" : '<div class="empty">目前沒有保留時段</div>') + "</div>";
    } else {
      body = '<div class="stats">' + d.usageTiles.map(function (t) { return statTile(t[0], t[1], t[2], t[3]); }).join("") + "</div>" +
        '<div class="charts2"><div class="card chart-card"><h2>' + d.usage1[0] + '</h2><p class="muted" style="margin:-6px 0 10px">' + d.usage1[1] + "</p>" + d.usage1[2] + "</div>" +
        '<div class="card chart-card"><h2>' + d.usage2[0] + '</h2><p class="muted" style="margin:-6px 0 10px">' + d.usage2[1] + "</p>" + d.usage2[2] + "</div></div>";
    }
    return '<p class="note">' + DEMO_TXT + '</p><div class="st">' + nav + "<section>" + body + "</section></div>";
  }
  var DEMO_TXT = "數字都是示範資料；上線後由仲裁器、閘道與排程表即時提供。";

  // 服務狀態：每個系統都用這一個樣子（舊版三欄，保留給管理後台用）
  function statusPanel(o) {
    var col = function (title, n, items, emptyText) {
      return '<div class="card q-col"><h3>' + title + ' <span class="n">' + n + "</span></h3>" + (items.length ? '<ul class="q-list">' + items.join("") + "</ul>" : '<div class="empty">' + emptyText + "</div>") + "</div>";
    };
    return '<div class="status-banner">' + icon("check") + o.headline + " <span>" + o.sub + "</span></div>" +
      (o.extra || "") +
      '<div class="grid g3" style="margin-top:14px">' +
      col("執行中", o.running.length + " 件", o.running, "目前沒有在跑的工作") +
      col("排隊中", o.waiting.length + " 件", o.waiting, "沒有人在排隊，送出就會馬上處理") +
      col("最近完成", "最近 " + o.done.length + " 件", o.done, "還沒有完成的工作") + "</div>" +
      '<p class="muted" style="margin-top:12px">' + o.foot + "</p>";
  }

  // ── 地端 LLM 模型（TOOL-01）────────────────────────────
  var LLM_TABS = [["models", "模型"], ["status", "服務狀態"], ["download", "下載"], ["help", "說明"]];
  var LLM_SYS = [["chat", "對話"], ["models", "模型"]];
  var MODELS = [
    { id: "qwen3:14b", name: "Qwen3 14B", use: "一般中文", desc: "中文問答、改寫、摘要、寫信。大部分情況選它。", state: "運作中" },
    { id: "gemma4:12b", name: "Gemma 4 12B", use: "看圖", desc: "可以貼圖片：看圖表、截圖、照片並用中文說明。", state: "運作中" },
    { id: "auto", name: "自動選擇（現在用 Qwen3 14B）", auto: true }
  ];
  var chatModel = 2, thinking = false, sideCollapsed = false;
  function llmChat(active) {
    var side = '<aside class="chat-side">' +
      '<button class="side-btn" data-act="side" title="收合側欄">' + icon("side") + '<span class="lbl">收合</span></button>' +
      '<a class="side-btn new" href="#/llm/chat">' + icon("plus") + '<span class="lbl">新對話</span></a>' +
      '<button class="side-btn" data-act="projects">' + icon("folder") + '<span class="lbl">專案</span></button>' +
      '<div class="side-h">最近</div><div class="recent">' +
      ["整理期末報告大綱（示範）", "把會議重點改成條列（示範）", "解釋這張圖表（示範）"].map(function (t, i) {
        return '<a class="side-btn' + (active && i === 0 ? " on" : "") + '" href="#/llm/chat/demo">' + esc(t) + "</a>";
      }).join("") + "</div>" +
      '<div class="side-foot"><button class="side-btn" data-act="key">' + icon("key") + '<span class="lbl">我的金鑰（給 OpenCode 用）</span></button></div></aside>';
    var m = MODELS[chatModel];
    var composer = '<div class="composer-wrap">' +
      '<div class="queue-hint">' + icon("clock") + "現在有 1 人在用，你送出後排第 2 位，大約等前一則回完。</div>" +
      '<div class="composer"><label class="sr" for="cin">輸入訊息</label><textarea id="cin" rows="2" placeholder="問任何問題，或貼上一段文字…"></textarea>' +
      '<div class="c-row"><button class="ic-btn" data-act="attach" title="附加檔案或圖片">' + icon("clip") + "</button>" +
      '<button class="toggle" data-act="think" aria-pressed="' + thinking + '">' + icon("bulb") + "深入思考</button><span class=\"sp\"></span>" +
      '<div class="model-menu"><button data-act="menu" aria-haspopup="true" aria-expanded="false">' + esc(m.name) + "・" + esc(m.use) + icon("down") + "</button>" +
      '<div class="menu" id="mmenu" hidden>' + MODELS.map(function (x, i) { return '<button data-model="' + i + '"><b>' + esc(x.name) + "</b><small>" + esc(x.use) + "：" + esc(x.desc) + "</small></button>"; }).join("") + "</div></div>" +
      '<button class="send" data-act="send" title="送出">' + icon("send") + "</button></div></div>" +
      (active ? "" : '<div class="suggest"><button data-s="幫我把這段文字改得更通順">改寫一段文字</button><button data-s="幫我整理成三點摘要">整理重點</button><button data-s="這張圖在說什麼？">看圖說明</button></div>') +
      '<div class="chat-foot">對話只存在這台瀏覽器，不會上傳到伺服器保存。</div></div>';
    var main = active
      ? '<div class="chat-scroll"><div class="msgs"><div class="msg-u">幫我把期末報告分成四段大綱，主題是中小企業導入 AI。（示範對話）</div>' +
        '<div class="msg-a"><div class="by">' + esc(m.name) + '</div><p>可以這樣分四段：</p><ul><li>一、背景：中小企業的人力與預算限制</li><li>二、可行做法：先從客服、文件整理這類重複工作開始</li><li>三、案例比較：自建、租用雲端、地端模型三種成本</li><li>四、建議與風險：資料外流、維護人力、成效追蹤</li></ul><p>要我把每一段再展開成兩三個重點嗎？</p></div></div></div>'
      : '<div class="chat-scroll"><div class="greet"><h2>今天想做什麼？</h2><p class="muted">實驗室自己的模型，資料不出實驗室。</p></div></div>';
    return '<div class="chat-shell' + (sideCollapsed ? " collapsed" : "") + '">' + side + '<div class="chat-main">' + main + composer + "</div></div>";
  }
  function llmModels() {
    return '<div class="grid g2">' + MODELS.filter(function (m) { return !m.auto; }).map(function (x, i) {
      return '<div class="card model-card"><h3>' + esc(x.name) + " " + pill(x.state) + '</h3><div><span class="pill plain">' + esc(x.use) + "</span></div><p style=\"margin:0;color:var(--ink-2)\">" + esc(x.desc) + '</p><div class="use"><a class="btn sm" href="#/llm/chat" data-model-go="' + i + '">' + icon("chat") + "用它對話</a></div></div>";
    }).join("") + '</div><p class="muted" style="margin-top:12px">只列出現在能用的模型。暫停或維修中的模型不會出現在這裡。</p>';
  }
  function llmStatus(sub) {
    var gpu = seq(3, 24, 5, 92), lat = seq(5, 24, .6, 3.4), q = seq(7, 24, 0, 6).map(Math.round), w = seq(9, 24, 2, 40).map(Math.round);
    return statusPage("#/llm", sub, {
      ok: true, headline: "服務正常", sub: "現在載入的模型：Gemma 4 12B（看圖）・顯示卡沒有大工作在跑",
      tiles: [
        ["現在能不能用", "可以", "要排一下，前面 1 位", "ok"],
        ["排隊中", "2 <small>則對話</small>", "另有 1 件批次排到夜間"],
        ["今天對話", "138 <small>則</small>", "比昨天多 12%"],
        ["平均等待", "4 <small>秒</small>", "過去一小時"]
      ],
      main: ["顯示卡使用率（過去 24 小時）", "線越高代表顯示卡越忙。夜間的高峰是批次工作，白天是大家的對話。",
        lineChart([{ name: "GPU 使用率", color: "var(--c1)", pts: gpu, area: true }], { max: 100, unit: "%", labels: HOURS, every: 3, label: "過去 24 小時 GPU 使用率" })],
      second: ["回應第一個字要等多久（過去 24 小時）", "超過 3 秒通常是正在換模型或有大工作佔著顯示卡。",
        lineChart([{ name: "首字延遲", color: "var(--c7)", pts: lat }], { max: 4, unit: " 秒", labels: HOURS, every: 3, label: "首字延遲" })],
      health: { rel: ["TOOL-02", "LEARNING-01", "WEBAPP-02"], nodes: [
        { n: "OMNIS 入口", role: "你現在看的網站", st: "ok", ms: "42 ms", up: "99.9%", hit: "網頁打不開", act: "確認連的是校內網路" },
        { n: "登入與金鑰", role: "確認你能不能用", st: "ok", ms: "18 ms", up: "99.9%", hit: "登不進去，或顯示金鑰無效", act: "重新登入；還是不行找負責人" },
        { n: "連線通道", role: "從網站接到運算主機", st: "ok", ms: "9 ms", up: "99.2%", hist: { 11: "bad", 12: "slow" }, hit: "送出後一直沒有回應", act: "等 1 分鐘再試，會自動重連" },
        { n: "排隊調度", role: "決定誰先用顯示卡", st: "ok", ms: "6 ms", up: "99.8%", hit: "不知道排第幾，也輪不到", act: "看「佇列」有沒有在前進" },
        { n: "模型服務", role: "載入模型並產生回答", st: "ok", ms: "0.9 秒", up: "98.6%", hist: { 6: "slow", 20: "slow", 21: "bad" }, hit: "回答很慢，或出現錯誤", act: "換另一個模型試試" },
        { n: "顯示卡", role: "真正做運算的硬體", st: "ok", ms: "使用 63%", up: "99.5%", hist: { 20: "slow" }, hit: "所有模型都不能用", act: "只能等負責人處理" }
      ], events: [["12/07 14:20", "模型服務中斷：換模型時記憶體不足，重新啟動後恢復", "18 分鐘"], ["12/06 10:05", "模型服務變慢：顯示卡同時在跑生圖", "52 分鐘"], ["11/27 09:12", "連線通道斷線，自動重連成功", "6 分鐘"]] },
      lane: { holder: ["別人的對話・Gemma 4 12B", "已跑 12 秒，預估 25 秒", 48, "預估 16:07:05 回完"], waiting: [
        { name: "另一位使用者", what: "對話・Gemma 4 12B", time: "16:06:40", start: "16:07:05", est: "約 13 秒", waited: "12 秒" },
        { name: "你的對話", what: "對話・Qwen3 14B（要換模型）", me: true, time: "16:06:48", start: "16:08:10", est: "約 78 秒", waited: "4 秒" },
        { name: "NoteDistill", what: "蒸餾 3 堂（批次）", time: "16:00:00", start: "00:00 之後", est: "排到夜間", waited: "—" }
      ] },
      estAct: [["16:01", 3, 4], ["15:58", 2, 2], ["15:50", 5, 9], ["15:41", 38, 55], ["15:30", 8, 6], ["15:22", 0, 1], ["15:10", 12, 20], ["14:58", 9, 7], ["14:40", 120, 210], ["14:31", 2, 3]], estUnit: " 秒", estTol: 10,
      running: ['<li><span class="who">一則對話（Gemma 4 12B）</span><span class="muted">已跑 12 秒</span></li>'],
      waiting: ['<li><span class="who">另一位使用者</span><span class="muted">第 1 位</span></li>', '<li><span class="who me">你的對話</span><span class="muted">第 2 位</span></li>'],
      done: ['<li><span class="who">對話</span><span class="muted">3 分鐘前</span></li>', '<li><span class="who">對話</span><span class="muted">9 分鐘前</span></li>', '<li><span class="who">夜間批次</span><span class="muted">今天 06:40</span></li>'],
      queueChart: barChart(HOURS.map(function (h, i) { return { label: i % 3 === 0 ? h : "", parts: [{ name: "送進來的件數", color: "var(--c1)", v: q[i] }] }; }), { unit: " 件", h: 190, label: "每小時排隊件數" }) +
        lineChart([{ name: "平均等待", color: "var(--c2)", pts: w }], { max: 60, unit: " 秒", labels: HOURS, every: 3, h: 150, label: "平均等待秒數" }),
      foot: "大型工作（VoxLink 定稿、生圖）在跑時，對話會先排隊；輸入框上方會告訴你排第幾位。等超過 9 分鐘會直接回「目前忙碌，請稍後再試」。",
      bands: [
        ["備份", [[3, 5.5, "#B8C0CB", "03:00–05:30 備份時段，不排重的工作"]]],
        ["夜間批次", [[0, 3, "var(--c4)", "00:00–03:00 筆記蒸餾、報告"], [5.5, 7, "var(--c4)", "05:30–07:00 批次"]]],
        ["互動對話", [[8, 22, "var(--c1)", "08:00–22:00 上課與互動時段，顯示卡留給對話"]]],
        ["大工作可能插入", [[11.5, 13, "var(--c2)", "VoxLink 定稿常在這段"], [17.5, 18.6, "var(--c2)", "VoxLink 定稿"], [14, 15.3, "var(--c3)", "生圖"]]]
      ],
      upcoming: [["今天 17:30", "VoxLink 定稿轉錄（約 60 分鐘）", "對話會排隊，等它做完"], ["今天 22:00", "EEClass 爬蟲", "不影響對話"], ["明天 00:00–07:00", "夜間批次（筆記蒸餾、報告）", "對話仍可用，但回得慢一些"], ["明天 03:00–05:30", "備份", "不影響對話"]],
      reservations: [["SDGS 卡牌課", "每週二 13:20–15:10（2027-02-17 起）"]],
      usageTiles: [["今天請求", "138 <small>則</small>", "對話 121・程式 17"], ["今天 token", "412K", "輸入 310K・輸出 102K"], ["本週使用者", "9 <small>人</small>", "最多的一人 31%"], ["換模型次數", "6", "每次約 40 秒"]],
      usage1: ["每天請求數（最近 7 天）", "分成對話與程式助手（OpenCode）兩種來源。",
        barChart(DAYS7.map(function (dname, i) { return { label: dname, parts: [{ name: "對話", color: "var(--c1)", v: [96, 110, 88, 42, 35, 121, 121][i] }, { name: "程式助手", color: "var(--c7)", v: [8, 12, 15, 3, 2, 17, 17][i] }] }; }), { unit: " 則", label: "每天請求數" })],
      usage2: ["哪個模型用得多（本週 token）", "一次只載一個模型，換來換去會多等；多數情況用 Qwen3 就好。",
        hbars([["Qwen3 14B・一般中文", 1840, "var(--c1)"], ["Gemma 4 12B・看圖", 410, "var(--c3)"], ["夜間批次（Qwen3）", 960, "var(--c4)"]], { unit: " K", label: "各模型 token" })]
    });
  }
  var DOWNLOADS = [
    { n: "OpenCode", d: "寫程式用的 AI 助手，有桌面版和終端機版。", s: "可下載", href: "https://opencode.ai/download", ext: true },
    { n: "OMNIS 設定包", d: "裝好就能連實驗室模型，含工具、Skills 與安裝程式。", s: "可下載", href: "https://github.com/machencompeq/LabPortal_OMNIS/tree/main/專案/LOCALLLM/opencode", ext: true },
    { n: "Agent 服務與 MCP 範例", d: "要自己寫 Agent 或工具，從這裡開始。", s: "可下載", href: "https://github.com/machencompeq/LabPortal_OMNIS/tree/main/專案/LOCALLLM/agent", ext: true },
    { n: "Skills 範例", d: "筆記整理與變更檢查兩個範例，照著改就能做自己的。", s: "可下載", href: "https://github.com/machencompeq/LabPortal_OMNIS/tree/main/專案/LOCALLLM/skills", ext: true }
  ];
  function llmDownload() {
    return '<div class="card">' + DOWNLOADS.map(function (x) {
      var btn = x.s === "可下載" ? '<a class="btn sm primary" href="' + x.href + '" target="_blank" rel="noopener">' + icon(x.ext ? "ext" : "dl") + "前往下載</a>" : '<button class="btn sm" disabled>' + icon("dl") + "下載</button>";
      return '<div class="dl-row"><div class="grow"><b>' + esc(x.n) + '</b><span class="muted">' + esc(x.d) + "</span></div>" + (x.s === "待補" ? '<span class="pill dev">待補</span>' : '<span class="pill ok">可下載</span>') + btn + "</div>";
    }).join("") + '</div>';
  }
  function related(ids) {
    return '<div class="rel">' + ids.map(function (id) { var a = byId[id]; return a ? '<a class="btn sm" href="' + appHref(id) + '">' + esc(a.name) + "</a>" : ""; }).join("") + "</div>";
  }
  function llmHelp() {
    return '<div class="help">' +
      '<div class="card"><h2>這是什麼</h2><p>地端 LLM 是實驗室自己架的大型語言模型。模型檔和運算都在實驗室的主機上，你送出的文字與圖片不會離開校內網路，也不會被拿去訓練。它提供跟市面上相同的 OpenAI 相容介面，所以 Portal 的對話窗、OpenCode、各位自己寫的程式，都用同一個網址和同一把金鑰連上來。</p><p>按右上角「開啟系統」會進到對話頁；這一頁（Portal 頁）只放模型清單、服務狀態、下載與說明，方便在不開系統的情況下先確認現在能不能用、該用哪個模型。</p></div>' +
      '<div class="card"><h2>能做什麼</h2><p>一般中文的問答、改寫、摘要、翻譯、寫信、整理條列，用 Qwen3 14B。貼圖片請它看圖表、截圖、投影片照片、板書，用 Gemma 4 12B。寫程式與修改專案，用 OpenCode 接上同一個模型，在你自己的電腦上讀寫檔案。批次工作（例如 NoteDistill 把逐字稿蒸餾成筆記、每日研究報告）由排程中樞在夜間送進來，不需要人守著。</p><p>它做不到的事：不能上網查資料（模型執行時是離線的），不會記得上一次對話（對話只存在你的瀏覽器），一次能讀的內容有上限（約一萬六千個 token，大約一萬字中文），太長的文件要先切段或先放進知識庫再問。</p></div>' +
      '<div class="card"><h2>怎麼開始</h2><ol><li>按「開啟系統」進對話頁。第一次用 EEClass 帳號登入，金鑰會自動發給你；之後在自己的電腦上不用再登入。公用電腦請取消「保持登入」。</li><li>輸入框右下角選模型。預設「自動選擇」：貼了圖就用 Gemma 4 12B，其他用 Qwen3 14B。想固定用哪個也可以自己指定。</li><li>打字送出。回答會一個字一個字串流出來；需要模型多想一步時再打開「深入思考」，會比較慢。</li><li>想換主題就按「新對話」。要把相關對話放在一起，用側欄的「專案」。</li></ol></div>' +
      '<div class="card"><h2>模型怎麼選</h2><dl class="kv"><dt>Qwen3 14B</dt><dd>中文最穩，能做工具呼叫，給對話、程式助手與批次筆記用。偶爾會輸出簡體字，系統會自動轉成台灣用語。</dd><dt>Gemma 4 12B</dt><dd>能看圖。圖表、截圖、照片都可以貼；文字能力略弱於 Qwen3，看完圖要深入討論可以再換回來。</dd><dt>gpt-oss 20B</dt><dd>推理與英文較強，目前故障維修中，修好後會回到清單。</dd></dl><p style="margin-top:10px">顯示卡一次只放得下一個模型。你換模型時，別人正在用的模型會被卸載再載入你的，大家都要多等；批次工作固定用 Qwen3 就是為了避免這種來回切換。</p></div>' +
      '<div class="card"><h2>排隊與等待</h2><p>實驗室只有一張顯示卡，而且和 VoxLink 定稿轉錄、生圖共用。規則是「大工作一開跑，對話先讓路」：VoxLink 在定稿一堂課或有人在生圖時，你的對話會先排隊，輸入框上方會顯示「現在排第幾位」。通常等幾十秒到幾分鐘；等超過九分鐘系統會直接告訴你「目前忙碌」，請稍後再送。</p><p>什麼時候會比較慢，看「服務狀態」的「排程」分頁：夜間 00:00 到 07:00 是批次時段，03:00 到 05:30 是備份，白天 08:00 到 22:00 顯示卡優先留給對話。負責人也可能把某段時間保留給上課，那段時間其他工作全部讓路。</p></div>' +
      '<div class="card"><h2>隱私與資料</h2><p>對話內容只存在你這台瀏覽器，換電腦、清除瀏覽資料就不見；伺服器不保存對話原文。管理者看得到的是誰在什麼時候用了哪個模型、用了多少 token，看不到你問了什麼。產學專案（COMPEQ、麥味登）的資料一律只走地端模型，網路層就擋住對外連線。</p><p>金鑰請當成密碼：不要貼在對話裡、不要放進程式碼或 git，寫程式時用環境變數讀。</p></div>' +
      '<div class="card"><h2>在自己的程式裡用</h2><p>到「下載」分頁拿 OpenCode 與設定檔範本：把範本放到 OpenCode 的設定資料夾，設好環境變數裡的金鑰，就能用「omnis/qwen3:14b」這個模型名稱在終端機或桌面版裡改專案。OpenCode 會在改檔前先問你、禁止讀取金鑰檔與執行 git push，規則都寫在範本裡。</p><p>用 Python 的話，直接用 openai 官方套件把 base_url 指到實驗室網址即可；LangChain 用 ChatOpenAI 加 base_url。範本專案示範了串流、工具呼叫與處理「顯示卡忙」訊息的寫法。寫 Agent 請照「LangChain 與 OpenCode 架構規劃」：工具要宣告副作用等級，預設唯讀，要寫檔先出 diff 給人核准。</p></div>' +
      '<div class="card"><h2>使用規則</h2><ul><li>同一時間一個人只開一則對話；批次工作一次只送一個請求。</li><li>大量工作（整學期逐字稿、整批報告）排在 00:00–07:00，先到排程總表登記。</li><li>不要自己把模型載到顯示卡，一律呼叫這個服務。</li><li>模型回答可能有錯，重要內容要自己查證；產學資料不要貼進非產學專案的對話。</li></ul></div>' +
      '<div class="card"><h2>相關應用</h2><p>這些系統也用到地端模型。</p>' + related(["TOOL-02", "LEARNING-01", "WEBAPP-02", "WEBAPP-01", "TOOL-03"]) + "</div></div>";
  }

  // ── VOXLINK（TOOL-02）─────────────────────────────────
  var VX_TABS = [["status", "服務狀態"], ["help", "說明"]];
  var VX_SYS = [["home", "錄音與上傳"], ["schedule", "課表"], ["records", "紀錄"], ["settings", "設定"]];
  var STAGES = ["上傳中", "排隊中", "轉錄中", "完成"];
  function upBox(st) {
    // st: { stage: 0..3, pct, pos, fail }
    if (!st) return '<div class="drop" id="drop">' + icon("upload") + '<p style="margin:8px 0 10px"><b>把錄音檔拖進來</b>，或</p><button class="btn primary" data-act="pick">選擇檔案</button><p class="muted" style="margin:10px 0 0">支援 mp3、m4a、wav，一次一個檔案</p></div>';
    var steps = STAGES.map(function (s, i) {
      var k = st.fail && i === st.stage ? "fail" : i < st.stage || (i === 3 && st.stage === 3) ? "done" : i === st.stage ? "now" : "";
      var t = s === "排隊中" && i === st.stage && st.pos ? "排隊中（第 " + st.pos + " 位）" : s;
      return '<span class="' + k + '">' + t + "</span>";
    }).join("");
    var msg = st.fail ? '<span style="color:var(--danger)">' + icon("alert") + " 失敗：" + esc(st.fail) + '</span><button class="btn sm" data-act="retry">' + icon("retry") + "重試</button>"
      : st.stage === 3 ? '<span style="color:var(--ok)">轉錄完成，共 42 分鐘。</span><a class="btn sm primary" href="#/vox/records">' + icon("doc") + "查看逐字稿</a>"
      : st.stage === 0 ? "正在上傳，請先不要關掉這頁。" : st.stage === 1 ? "已收到檔案，輪到你時會自動開始。" : "正在轉成文字，完成後這裡會出現逐字稿連結。";
    var pct = st.stage === 0 ? st.pct : st.stage === 1 ? 100 : st.stage === 2 ? 62 : 100;
    return '<div class="drop has"><div class="up-file">' + icon("mic") + '<div class="grow"><b>企業電腦網路-第15週.m4a</b><span class="muted">38.4 MB・' + (st.stage === 0 ? "已上傳 " + Math.round(38.4 * st.pct / 100 * 10) / 10 + " MB" : "上傳完成") + "</span></div></div>" +
      '<div class="bar"><i style="width:' + pct + "%;" + (st.fail ? "background:var(--danger)" : "") + '"></i></div><div class="steps">' + steps + '</div><div class="up-msg">' + msg + "</div></div>";
  }
  var upState = null, upTimer = null;
  function vxHome() {
    return '<div class="vx-home"><div class="grid"><div class="card rec-card"><button class="rec-btn" data-act="rec" title="開始錄音">' + icon("mic") + '</button><b>開始錄音</b><span class="muted">錄完自動上傳並轉成逐字稿</span></div>' +
      '<div id="upwrap">' + upBox(upState) + '</div></div>' +
      '<div class="card today"><span class="muted">今天的課</span><span class="t">企業電腦網路</span><span>14:00 – 16:50・第 15 週</span><span class="muted">MIS case — Group Presentations and discussion</span><a href="#/vox/schedule" style="margin-top:6px">看完整課表 ›</a></div></div>';
  }
  function vxUploadStates() {
    var list = [
      ["上傳中", { stage: 0, pct: 46 }], ["排隊中", { stage: 1, pos: 2 }], ["轉錄中", { stage: 2 }], ["完成", { stage: 3 }], ["失敗", { stage: 1, fail: "檔案格式無法讀取，請換成 mp3 或 m4a" }]
    ];
    return '<p class="note">這頁把上傳框的五種狀態排在一起給你看。實際使用時，同一個上傳框會依序變化，按鈕在上傳時會停用，避免重複送出。</p><div class="grid g2">' +
      list.map(function (x) { return '<div><div class="muted" style="margin:0 0 6px">' + x[0] + "</div>" + upBox(x[1]) + "</div>"; }).join("") + "</div>";
  }
  function vxSchedule() {
    var rows = [
      ["12/15（二）", "企業電腦網路", "14:00 – 16:50", "第 15 週", ""], ["12/18（五）", "電腦網路安全", "14:00 – 16:50", "第 15 週", ""],
      ["12/21（一）", "管理資訊系統", "全天", "第 16 週", ""], ["12/22（二）", "企業電腦網路", "14:00 – 16:50", "期末考", "考試"]
    ];
    return '<div class="card"><h2>接下來的課</h2><table class="table"><thead><tr><th>日期</th><th>課程</th><th>時間</th><th>週次</th><th></th></tr></thead><tbody>' +
      rows.map(function (r) { return "<tr><td>" + r[0] + "</td><td>" + esc(r[1]) + "</td><td>" + r[2] + "</td><td>" + r[3] + "</td><td>" + (r[4] ? '<span class="pill dev">' + r[4] + "</span>" : "") + "</td></tr>"; }).join("") +
      '</tbody></table></div><div class="card"><h2>課表來源</h2><p class="muted" style="margin:0">從 EEClass 同步，每天早上更新一次。要改課表請到「設定」。</p></div>';
  }
  function vxStatus(sub) {
    var lag = seq(11, 24, 1.2, 2.4), q = seq(13, 24, 0, 3).map(Math.round), w = seq(15, 24, 0, 25).map(Math.round);
    return statusPage("#/vox", sub, {
      ok: true, headline: "服務正常", sub: "轉錄主機在線・定稿暫時改用 CPU，因為地端 LLM 正在使用顯示卡，速度會慢一些",
      tiles: [
        ["轉錄主機", "在線", "最後回報 15 秒前", "ok"],
        ["排隊中", "2 <small>件</small>", "正在轉 1 件，預估 16:34 做完"],
        ["今天轉錄", "4 <small>堂</small>", "共 10 小時 12 分"],
        ["即時字幕延遲", "1.6 <small>秒</small>", "過去一小時平均"]
      ],
      main: ["即時字幕延遲（過去 24 小時）", "錄音中畫面上文字落後多少秒。超過 3 秒代表主機 CPU 被別的工作占住。",
        lineChart([{ name: "延遲", color: "var(--c2)", pts: lag, area: true }], { max: 4, unit: " 秒", labels: HOURS, every: 3, label: "即時字幕延遲" })],
      second: ["定稿轉錄用 GPU 還是 CPU（本週）", "地端 LLM 在用顯示卡時，定稿改走 CPU，一堂課從約 6 分鐘變成約 40 分鐘。",
        barChart(DAYS7.map(function (dname, i) { return { label: dname, parts: [{ name: "GPU", color: "var(--c3)", v: [3, 2, 4, 1, 0, 3, 2][i] }, { name: "CPU", color: "#B8C0CB", v: [1, 2, 0, 0, 1, 1, 2][i] }] }; }), { unit: " 堂", h: 170, label: "定稿轉錄用 GPU 或 CPU" })],
      health: { rel: ["LEARNING-01", "TOOL-03", "TOOL-01"], nodes: [
        { n: "OMNIS 入口", role: "你現在看的網站", st: "ok", ms: "42 ms", up: "99.9%", hit: "網頁打不開", act: "確認連的是校內網路" },
        { n: "VoxLink 網站", role: "錄音、上傳、看逐字稿", st: "ok", ms: "55 ms", up: "99.7%", hit: "不能錄音也不能上傳", act: "錄音檔先留在電腦，之後再傳" },
        { n: "錄音檔儲存", role: "保存你上傳的檔案", st: "ok", ms: "剩 71%", up: "100%", hit: "上傳會失敗", act: "錄音檔先不要刪" },
        { n: "轉錄佇列", role: "排定先轉哪一份", st: "ok", ms: "12 ms", up: "99.8%", hit: "一直停在「排隊中」", act: "看「佇列」有沒有在前進" },
        { n: "即時字幕", role: "錄音時同步出字", st: "ok", ms: "1.6 秒", up: "98.9%", hist: { 8: "slow", 16: "bad" }, hit: "畫面沒有字，但錄音照常", act: "錄完再看定稿" },
        { n: "定稿轉錄", role: "錄完後重跑一次，較準", st: "slow", ms: "改用 CPU", up: "97.8%", hist: { 5: "slow", 6: "slow", 20: "slow", 21: "slow" }, hit: "會完成，但一堂課約 40 分鐘", act: "不用重傳，等它做完" }
      ], events: [["今天 16:02", "定稿改用 CPU：顯示卡正在給對話使用", "進行中"], ["12/02 13:40", "即時字幕中斷：麥克風收音停止，已自動恢復", "3 分鐘"], ["11/24 15:10", "即時字幕變慢：主機 CPU 被其他工作占用", "41 分鐘"]] },
      lane: { title: "轉錄主機現在在做", idle: "沒有工作在跑", holder: ["定稿轉錄・統計學 第 9 週", "用 CPU・已跑 12 分，預估 40 分", 30, "預估 16:34 做完"], waiting: [
        { name: "資料結構 第 8 週", what: "定稿轉錄・2 小時 05 分", time: "16:01", start: "16:34", est: "約 28 分", waited: "5 分" },
        { name: "你上傳的 SDGS 討論", what: "定稿轉錄・48 分", me: true, time: "16:05", start: "17:14", est: "約 68 分", waited: "1 分" }
      ] },
      estAct: [["統計 W8", 6, 6], ["資料結構 W7", 6, 41], ["SDGS 討論", 4, 4], ["統計 W9", 6, 7], ["機器學習 W6", 8, 52], ["資料結構 W8", 6, 6], ["專題會議", 3, 3]], estUnit: " 分", estTol: 3,
      running: [], waiting: [],
      done: ['<li><span class="who">企業電腦網路・第 15 週</span><span class="muted">14 分鐘前・GPU</span></li>', '<li><span class="who">電腦網路安全・第 14 週</span><span class="muted">昨天 18:40・CPU</span></li>', '<li><span class="who">管理資訊系統・第 13 週</span><span class="muted">11/30・GPU</span></li>'],
      queueChart: barChart(HOURS.map(function (h, i) { return { label: i % 3 === 0 ? h : "", parts: [{ name: "上傳件數", color: "var(--c2)", v: q[i] }] }; }), { unit: " 件", h: 190, label: "每小時上傳件數" }) +
        lineChart([{ name: "平均等待", color: "var(--c1)", pts: w }], { max: 30, unit: " 分", labels: HOURS, every: 3, h: 150, label: "平均等待分鐘" }),
      foot: "即時字幕、上傳轉錄、定稿三條佇列都在這裡。處理主機的細節只在管理後台。",
      bands: [
        ["上課錄音", [[9, 12, "var(--c2)", "09:00–12:00 上午課"], [14, 17, "var(--c2)", "14:00–17:00 下午課"]]],
        ["定稿轉錄", [[12, 13.2, "var(--c3)", "下課後立即定稿（GPU 空就用 GPU）"], [17, 18.3, "var(--c3)", "下課後定稿"]]],
        ["讓路給對話", [[8, 22, "var(--c1)", "08:00–22:00 LLM 對話優先；定稿需要時改 CPU"]]],
        ["備份", [[3, 5.5, "#B8C0CB", "03:00–05:30 不排重的工作"]]]
      ],
      upcoming: [["今天 17:00", "企業電腦網路下課，自動定稿", "約 6 分鐘（GPU）或 40 分鐘（CPU）"], ["每天 07:40、17:40", "EEClass 課表同步", "不影響錄音"], ["明天 03:00–05:30", "備份", "不影響錄音"]],
      reservations: [["SDGS 卡牌課", "每週二 13:20–15:10：定稿改 CPU，即時字幕照常"]],
      usageTiles: [["本週錄音", "14 <small>堂</small>", "共 35 小時"], ["本週逐字稿", "14 <small>份</small>", "全部已定稿"], ["送去蒸餾", "11 <small>份</small>", "3 份使用者關掉"], ["平均字錯率", "6.8 <small>%</small>", "抽樣校對 3 份"]],
      usage1: ["每天錄了幾小時（最近 7 天）", "分課程看，知道哪門課的逐字稿最多。",
        barChart(DAYS7.map(function (dname, i) { return { label: dname, parts: [{ name: "企業電腦網路", color: "var(--c1)", v: [0, 2.7, 0, 0, 0, 2.8, 2.9][i] }, { name: "電腦網路安全", color: "var(--c2)", v: [2.6, 0, 2.5, 0, 0, 0, 0][i] }, { name: "管理資訊系統", color: "var(--c3)", v: [0, 0, 0, 0, 0, 2.8, 0][i] }] }; }), { unit: " 小時", label: "每天錄音小時" })],
      usage2: ["各課程逐字稿總長（本學期）", "長度是錄音時間，不是字數。",
        hbars([["企業電腦網路", 38.5, "var(--c1)"], ["電腦網路安全", 36.2, "var(--c2)"], ["管理資訊系統", 33.9, "var(--c3)"], ["專題討論", 9.5, "var(--c4)"]], { unit: " 小時", label: "各課程逐字稿總長" })]
    });
  }
  function vxHelp() {
    return '<div class="help">' +
      '<div class="card"><h2>這是什麼</h2><p>VoxLink（聲鏈）把上課錄音自動轉成逐字稿，並依課表整理成「課程／週次」。錄音在你的瀏覽器或手機進行，檔案上傳到實驗室的伺服器，由實驗室主機上的語音模型轉成文字；全程不經過外部服務。按右上角「開啟系統」進到錄音與上傳的畫面；這一頁只放服務狀態與說明。</p></div>' +
      '<div class="card"><h2>一堂課的流程</h2><ol><li>上課前打開系統，首頁會顯示今天的課（從 EEClass 課表同步）。按下紅色按鈕開始錄音，畫面上會邊錄邊出現即時字幕，落後大約一到兩秒。</li><li>下課按停止，錄音自動上傳。上傳框本身會顯示進度，接著依序出現「排隊中、轉錄中、完成」。</li><li>定稿轉錄用主機的語音模型重跑一次，比即時字幕準很多，並補上時間戳。顯示卡空著時約六分鐘一堂課；地端 LLM 正在用顯示卡時改走 CPU，約四十分鐘。</li><li>完成後逐字稿出現在「紀錄」，可以下載 Markdown、SRT、VTT、TXT，也可以多選幾堂打包成 zip。</li><li>預設會把定稿送去 NoteDistill 蒸餾成筆記；不想送的錄音可以在那一筆關掉。</li></ol></div>' +
      '<div class="card"><h2>課表與命名</h2><p>課表每天早上從 EEClass 同步。錄音會自動命名成「課程名稱－第 N 週」，同一堂課錄了兩段會標成第 1 段、第 2 段。課表不對（調課、補課）時到系統的「設定」重新同步或手動改；沒有登入、沒有對應課程的訪客錄音只會留在本機清單，不會送去蒸餾。</p></div>' +
      '<div class="card"><h2>即時字幕與定稿的差別</h2><dl class="kv"><dt>即時字幕</dt><dd>用小模型在 CPU 上跑，目的是上課時馬上看到文字，錯字較多、沒有標點整理。</dd><dt>定稿逐字稿</dt><dd>用大模型重跑整段錄音，有時間戳、段落與標點，簡體字會轉成台灣用語。紀錄頁與打包下載都是用定稿。</dd></dl></div>' +
      '<div class="card"><h2>顯示卡共用與等待</h2><p>定稿轉錄和地端 LLM、生圖共用同一張顯示卡。規則是「大工作優先」：定稿一開始跑，LLM 對話會先排隊；反過來，如果顯示卡被長時間占住，定稿會改用 CPU 繼續做，不會停在那裡等。上傳本身不受影響。想知道現在會不會慢，看「服務狀態」的總覽與排程分頁。</p></div>' +
      '<div class="card"><h2>隱私與保存</h2><p>錄音檔與逐字稿只放在實驗室伺服器，跟著 VM 每日備份。只有錄的人和負責人看得到；送去蒸餾的只有「已定稿、已確認課程」的登入帳號錄音。想刪除就在紀錄頁刪那一筆，筆記裡來自它的內容也會一起拿掉。</p></div>' +
      '<div class="card"><h2>使用規則</h2><ul><li>一堂課一個錄音檔；超過三小時請分段。</li><li>支援 mp3、m4a、wav；手機錄音直接上傳即可。</li><li>有人在錄音時不要在同一台主機跑大量 CPU 工作，即時字幕會卡。</li><li>逐字稿有錯請在系統裡修訂，會產生新版本，不要另外存檔。</li></ul></div>' +
      '<div class="card"><h2>相關應用</h2><p>逐字稿接著會流到這些系統。</p>' + related(["LEARNING-01", "TOOL-03", "LEARNING-04", "TOOL-01"]) + "</div></div>";
  }
  function vxSettings() {
    return '<div class="grid g2"><div class="card"><h2>課表</h2><p class="muted">從 EEClass 匯入課程與上課時間。</p><button class="btn" data-note="複製版不會連 EEClass">' + icon("cal") + "重新同步課表</button></div>" +
      '<div class="card"><h2>轉錄</h2><p class="muted">預設語言與是否自動定稿。</p><button class="btn" data-note="複製版不會改設定">調整轉錄設定</button></div></div>';
  }

  // ── 其他工具類（規劃中的用同一版型，只留有內容的分頁）──────
  function toolPlanned(a) {
    return appShell(a, "#/tool/" + a.id, [["help", "說明"]], "help",
      '<div class="card"><h2>這個系統在做什麼</h2><p style="margin:0;color:var(--ink-2)">' + esc(a.brief || "") + '</p></div><div class="card"><h2>目前進度</h2><p class="muted" style="margin:0">' + pill(a.status) + " 還沒有可以用的畫面。上線後會依序出現「主要功能｜紀錄｜服務狀態｜下載」分頁，樣子和地端 LLM、VoxLink 一樣。</p></div>", { noOpen: true });
  }

  // ── 管理後台 ───────────────────────────────────────────
  var ADMIN_NAV = [["apps", "應用總覽", "grid"], ["resources", "資源監控", "pulse"], ["queue", "佇列與排程", "list"], ["hosts", "主機與模型", "server"], ["tools", "工具箱", "wrench"], ["access", "成員與權限", "shield"]];
  function adminShell(cur, title, right, body) {
    crumbs([["首頁", "#/"], ["管理後台", "#/admin/apps"], [title, ""]]);
    return '<div class="admin"><nav class="a-nav" aria-label="管理後台"><div class="a-h">管理後台</div>' + ADMIN_NAV.map(function (x) {
      return '<a href="#/admin/' + x[0] + '"' + (x[0] === cur ? ' aria-current="page"' : "") + ">" + icon(x[2]) + esc(x[1]) + "</a>";
    }).join("") + '</nav><section><div class="a-head"><h1>' + esc(title) + '</h1><span class="sp"></span>' + (right || "") + "</div>" + body + "</section></div>";
  }
  var DEMO = '<span class="demo-tag">示範資料</span>';
  function miniBars(id) {
    if (EXTERNAL[id]) return '<div class="mini"><span class="na">' + EXTERNAL[id] + "</span></div>";
    var s = SHARE[id];
    if (!s) return '<div class="mini"><span class="na">尚未上線，沒有資源用量</span></div>';
    return '<div class="mini">' + [["CPU", s[0]], ["記憶體", s[1]], ["GPU 時間", s[2]]].map(function (x) {
      return "<div>" + x[0] + " " + x[1] + '%<div class="track"><i style="width:' + Math.max(x[1], x[1] ? 3 : 0) + '%"></i></div></div>';
    }).join("") + "</div>";
  }
  var appFilter = { cat: "", st: "", open: {} };
  function adminApps() {
    var count = function (s) { return APPS.filter(function (a) { return a.status === s; }).length; };
    var chip = function (key, val, label, on) { return '<button data-f' + key + '="' + val + '" aria-pressed="' + on + '">' + label + "</button>"; };
    var filters = '<div class="filters"><span>分類</span><div class="seg">' + chip("cat", "", "全部", !appFilter.cat) + Object.keys(CATS).map(function (k) { return chip("cat", k, CATS[k].label, appFilter.cat === k); }).join("") + "</div>" +
      '<span>狀態</span><div class="seg">' + chip("st", "", "全部", !appFilter.st) + ["運作中", "開發中", "規劃中"].map(function (x) { return chip("st", x, x, appFilter.st === x); }).join("") + "</div></div>";
    var bar = function (label, v) { return '<td class="hide-s"><span class="bar"><span class="track"><i style="width:' + Math.max(v, v ? 3 : 0) + '%"></i></span>' + v + "%</span></td>"; };
    var rows = "";
    Object.keys(CATS).forEach(function (k) {
      if (appFilter.cat && appFilter.cat !== k) return;
      var list = APPS.filter(function (a) { return a.cat === k && (!appFilter.st || a.status === appFilter.st); });
      if (!list.length) return;
      var live = list.filter(function (a) { return a.status !== "規劃中"; }), planned = list.filter(function (a) { return a.status === "規劃中"; });
      // 只看規劃中、或這一類已展開時，規劃中也逐列顯示
      if (appFilter.st === "規劃中" || appFilter.open[k]) { live = list; planned = []; }
      rows += '<tr class="cat"><td colspan="6"><i style="background:' + CATS[k].color + '"></i>' + esc(CATS[k].label) + ' <span class="muted" style="font-weight:400">' + list.length + "</span></td></tr>";
      live.forEach(function (a) {
        var s = SHARE[a.id], cells = EXTERNAL[a.id] ? '<td class="hide-s" colspan="3"><span class="na">' + EXTERNAL[a.id] + "</span></td>" : s ? bar("CPU", s[0]) + bar("記憶體", s[1]) + bar("GPU", s[2]) : '<td class="hide-s" colspan="3"><span class="na">尚未上線，沒有資源用量</span></td>';
        rows += '<tr class="row"><td class="nm"><b>' + esc(a.name) + "</b><small>" + a.id + "</small></td><td>" + pill(a.status) + "</td>" + cells + '<td class="go"><a href="#/admin/app/' + a.id + '">詳情 ›</a></td></tr>';
      });
      if (planned.length) rows += '<tr class="planned"><td colspan="5">規劃中 ' + planned.length + " 個：" + planned.map(function (a) { return '<a href="#/admin/app/' + a.id + '">' + esc(a.name) + "</a>"; }).join("") + '</td><td class="go"><a href="#" data-expand="' + k + '">逐列展開</a></td></tr>';
    });
    var table = '<table class="dense"><thead><tr><th>應用</th><th>狀態</th><th class="hide-s">CPU</th><th class="hide-s">記憶體</th><th class="hide-s">GPU 時間</th><th></th></tr></thead><tbody>' + (rows || '<tr><td colspan="6" class="na" style="padding:18px">沒有符合的應用</td></tr>') + "</tbody></table>";
    var stats = '<div class="grid g4">' + [["應用總數", APPS.length], ["運作中", count("運作中")], ["開發中", count("開發中")], ["規劃中", count("規劃中")]].map(function (x) {
      return '<div class="stat"><div class="k">' + x[0] + '</div><div class="v">' + x[1] + "</div></div>";
    }).join("") + "</div>";
    return adminShell("apps", "應用總覽", DEMO, stats + filters + table + '<p class="muted" style="margin:10px 0 0">三條是這個應用占全部資源的比例（24 小時平均）。規劃中的應用收成一列，點名稱看詳情，或「逐列展開」。</p>');
  }

  // 資源監控圖表
  var LANES = [
    ["地端 LLM・對話", "var(--c1)", [[8.5, 9.2], [10, 11.5], [13.2, 14], [15.5, 17.4], [20, 21.3]]],
    ["地端 LLM・夜間批次", "var(--c4)", [[0.5, 3.2], [4, 6.5]]],
    ["VoxLink・定稿", "var(--c2)", [[11.6, 12.8], [17.5, 18.6]]],
    ["生圖", "var(--c3)", [[14.1, 15.3], [21.5, 22.2]]]
  ];
  function timeline() {
    var W = Math.max(640, Math.min(1180, innerWidth - 340)), L = 150, top = 6, lh = 34, H = top + LANES.length * lh + 26, x = function (h) { return L + (W - L - 10) * h / 24; };
    var s = '<svg class="chart" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="過去 24 小時 GPU 占用時間軸，每個應用一條泳道">';
    for (var h = 0; h <= 24; h += 3) s += '<line x1="' + x(h) + '" y1="' + top + '" x2="' + x(h) + '" y2="' + (top + LANES.length * lh) + '" stroke="#EEF1F4"/><text x="' + x(h) + '" y="' + (H - 8) + '" text-anchor="middle">' + (h < 10 ? "0" : "") + h + ":00</text>";
    LANES.forEach(function (ln, i) {
      var y = top + i * lh;
      s += '<text class="lbl" x="0" y="' + (y + lh / 2 + 4) + '">' + ln[0] + "</text>";
      ln[2].forEach(function (b) {
        var t = ln[0] + "：" + fmt(b[0]) + "–" + fmt(b[1]);
        s += '<rect x="' + x(b[0]) + '" y="' + (y + 7) + '" width="' + Math.max(x(b[1]) - x(b[0]) - 2, 2) + '" height="' + (lh - 14) + '" rx="3" fill="' + ln[1] + '" data-tip="' + t + '"/>';
      });
    });
    return s + "</svg>";
  }
  function fmt(h) { var m = Math.round((h % 1) * 60); return (h < 10 ? "0" : "") + Math.floor(h) + ":" + (m < 10 ? "0" : "") + m; }
  function vramStack() {
    // 每小時顯存（GB）：桌面保留、LLM、VoxLink、生圖
    var W = 760, H = 230, L = 40, T = 10, B = 26, cap = 16, y = function (v) { return T + (H - T - B) * (1 - v / cap); }, x = function (i) { return L + (W - L - 10) * i / 23; };
    var series = [
      ["桌面保留", "#B8C0CB", function () { return 1.3; }],
      ["地端 LLM", "var(--c1)", function (i) { return (i < 7 || (i >= 8 && i <= 21)) ? (i < 7 ? 9.3 : 7.6) : 0; }],
      ["VoxLink", "var(--c2)", function (i) { return (i === 12 || i === 18) ? 4.1 : 0; }],
      ["生圖", "var(--c3)", function (i) { return (i === 14 || i === 21) ? 6.2 : 0; }]
    ];
    // 同一時段只有一個大工作：VoxLink、生圖時 LLM 讓出
    var data = []; for (var i = 0; i < 24; i++) { var row = series.map(function (s) { return s[2](i); }); if (row[2] || row[3]) row[1] = 0; data.push(row); }
    var s = '<svg class="chart" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="過去 24 小時顯存用量堆疊圖，上限 16 GB">';
    [0, 4, 8, 12, 16].forEach(function (v) { s += '<line x1="' + L + '" x2="' + (W - 10) + '" y1="' + y(v) + '" y2="' + y(v) + '" stroke="#EEF1F4"/><text x="' + (L - 6) + '" y="' + (y(v) + 4) + '" text-anchor="end">' + v + "</text>"; });
    var base = data.map(function () { return 0; });
    series.forEach(function (sr, k) {
      var upper = data.map(function (r, i) { return base[i] + r[k]; });
      var pts = upper.map(function (v, i) { return x(i) + "," + y(v); }).join(" ") + " " + base.slice().reverse().map(function (v, j) { return x(23 - j) + "," + y(v); }).join(" ");
      s += '<polygon points="' + pts + '" fill="' + sr[1] + '" fill-opacity=".85" stroke="#fff" stroke-width="1"/>';
      base = upper;
    });
    data.forEach(function (r, i) { var tot = r.reduce(function (a, b) { return a + b; }, 0); s += '<rect x="' + (x(i) - 12) + '" y="' + T + '" width="24" height="' + (H - T - B) + '" fill="transparent" data-tip="' + fmt(i) + "　共 " + tot.toFixed(1) + " GB（" + series.map(function (sr, k) { return r[k] ? sr[0] + " " + r[k] : ""; }).filter(Boolean).join("、") + '）"/>'; });
    s += '<line x1="' + L + '" x2="' + (W - 10) + '" y1="' + y(15) + '" y2="' + y(15) + '" stroke="var(--danger)" stroke-dasharray="5 4"/><text x="' + (W - 12) + '" y="' + (y(15) - 5) + '" text-anchor="end" style="fill:var(--danger)">可用上限 15 GB</text>';
    [0, 6, 12, 18, 23].forEach(function (i) { s += '<text x="' + x(i) + '" y="' + (H - 6) + '" text-anchor="middle">' + fmt(i) + "</text>"; });
    s += "</svg>" + '<div class="legend">' + series.map(function (sr) { return '<span><i style="background:' + sr[1] + '"></i>' + sr[0] + "</span>"; }).join("") + "</div>";
    return s;
  }
  function shareBars(which) {
    var idx = which === "cpu" ? 0 : which === "mem" ? 1 : 2, label = ["CPU", "記憶體", "GPU 時間"][idx];
    var rows = Object.keys(SHARE).map(function (id) { return [byId[id] ? byId[id].name : id, SHARE[id][idx], id]; }).filter(function (r) { return r[1] > 0; }).sort(function (a, b) { return b[1] - a[1]; });
    var W = 760, L = 210, rh = 26, H = rows.length * rh + 6, max = Math.max.apply(null, rows.map(function (r) { return r[1]; }).concat([10]));
    var s = '<svg class="chart" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="各應用占' + label + '比例">';
    rows.forEach(function (r, i) {
      var y = i * rh + 3, w = (W - L - 60) * r[1] / max;
      s += '<text class="lbl" x="0" y="' + (y + 15) + '">' + esc(r[0]) + '</text><rect x="' + L + '" y="' + (y + 4) + '" width="' + w + '" height="' + (rh - 10) + '" rx="3" fill="var(--c1)" data-tip="' + esc(r[0]) + "　" + label + " " + r[1] + '%"/><text x="' + (L + w + 6) + '" y="' + (y + 15) + '" style="fill:var(--ink-2)">' + r[1] + "%</text>";
    });
    return s + "</svg>";
  }
  var shareWhich = "gpu";
  function adminResources() {
    return adminShell("resources", "資源監控", DEMO,
      '<div class="card chart-card"><h2>GPU 占用時間軸（過去 24 小時）</h2><p class="muted" style="margin:-6px 0 10px">每個應用一條泳道，看兩個大工作有沒有同時占用顯示卡。</p>' + timeline() +
      '<div class="ok-line">' + icon("check") + "過去 24 小時沒有兩個大工作重疊；VoxLink 定稿和生圖在跑時，對話都有讓出。</div></div>" +
      '<div class="card chart-card"><h2>顯存用量（過去 24 小時，堆疊）</h2>' + vramStack() + "</div>" +
      '<div class="card chart-card"><div style="display:flex;align-items:center;gap:12px;margin-bottom:10px"><h2 style="margin:0">各應用占比（24 小時平均）</h2><span class="sp" style="flex:1"></span><div class="seg" role="group" aria-label="切換資源">' +
      [["gpu", "GPU 時間"], ["cpu", "CPU"], ["mem", "記憶體"]].map(function (x) { return '<button data-share="' + x[0] + '" aria-pressed="' + (shareWhich === x[0]) + '">' + x[1] + "</button>"; }).join("") + '</div></div><div id="shareChart">' + shareBars(shareWhich) + "</div></div>");
  }
  function adminQueue() {
    var pri = [["1", "大任務", "生圖、VoxLink 定稿", "獨占顯示卡，其他 GPU 工作等它做完"], ["2", "互動對話", "地端 LLM 對話", "等候超過 9 分鐘就回「目前忙碌」"], ["3", "夜間批次", "LLM 批次", "只在 00:00–07:00，一次一則"], ["4", "大量 CPU", "向量化、OCR", "用 CPU，不搶顯示卡"], ["5", "即時 CPU", "VoxLink 即時字幕", "固定 4 個執行緒"]];
    return adminShell("queue", "佇列與排程", DEMO,
      '<div class="grid g3"><div class="stat"><div class="k">顯示卡現在給誰</div><div class="v" style="font-size:18px;margin-top:4px">地端 LLM・對話</div><div class="muted">租用 12 秒，心跳正常</div></div><div class="stat"><div class="k">GPU 排隊</div><div class="v">1 <small>件</small></div></div><div class="stat"><div class="k">今晚批次</div><div class="v">3 <small>件待跑</small></div></div></div>' +
      '<div class="card"><h2>優先順序</h2><table class="table"><thead><tr><th>順位</th><th>類別</th><th>誰</th><th>規則</th></tr></thead><tbody>' + pri.map(function (r) { return "<tr><td>" + r[0] + "</td><td>" + r[1] + "</td><td>" + r[2] + '</td><td class="muted">' + r[3] + "</td></tr>"; }).join("") + "</tbody></table></div>" +
      '<div class="card"><h2>各系統佇列</h2><table class="table"><thead><tr><th>系統</th><th class="num">執行中</th><th class="num">排隊</th><th>最近完成</th></tr></thead><tbody>' +
      [["地端 LLM", 1, 1, "3 分鐘前"], ["VoxLink 上傳轉錄", 0, 0, "錄音 #21"], ["VoxLink 定稿", 0, 0, "昨天 18:40"], ["生圖", 0, 0, "昨天 21:55"]].map(function (r) { return "<tr><td>" + r[0] + '</td><td class="num">' + r[1] + '</td><td class="num">' + r[2] + "</td><td>" + r[3] + "</td></tr>"; }).join("") + "</tbody></table></div>" +
      '<div class="card"><h2>租用規則</h2><ul style="margin:0;padding-left:20px;color:var(--ink-2)"><li>每 20 秒回報一次心跳，90 秒沒心跳就收回。</li><li>單次租用超過 1 小時自動收回。</li><li>對話最多排 9 分鐘，超過就告訴使用者稍後再試。</li></ul></div>');
  }
  function adminHosts() {
    return adminShell("hosts", "主機與模型", "",
      '<p class="note warn">這一頁只給管理者看。主機規格、部署方式、模型參數都收在這裡，使用者頁不再出現。</p>' +
      '<div class="grid g2"><div class="card"><h2>GPU 主機 <span class="pill ok">上線</span></h2><dl class="kv"><dt>作業系統</dt><dd>Windows 11</dd><dt>顯示卡</dt><dd>RTX 5060 Ti 16 GB（同時接螢幕，平時約占 1.3 GB）</dd><dt>處理器</dt><dd>i7-14700F・28 執行緒</dd><dt>記憶體</dt><dd>32 GB</dd><dt>跑什麼</dt><dd>模型服務、GPU 仲裁器、VoxLink 工作程式</dd></dl></div>' +
      '<div class="card"><h2>正式站虛擬機 <span class="pill ok">上線</span></h2><dl class="kv"><dt>記憶體</dt><dd>約 12 GB</dd><dt>跑什麼</dt><dd>OMNIS 入口、EEClass 課程包、CardLearn、反向代理</dd><dt>對外入口</dt><dd>所有服務經反向代理進來</dd></dl></div></div>' +
      '<div class="card"><h2>模型</h2><table class="table"><thead><tr><th>模型</th><th>用途</th><th>顯存</th><th>位置</th><th>狀態</th></tr></thead><tbody>' +
      [["qwen3:14b", "一般中文對話", "約 9.3 GB + 上下文", "GPU", "運作中"], ["gemma4:12b", "看圖", "約 7.6 GB + 上下文", "GPU", "運作中"], ["gpt-oss:20b", "（已從對話移除）", "13–14 GB", "GPU", "故障"], ["bge-m3", "向量化", "—", "CPU", "規劃中"], ["Qwen3-ASR-1.7B", "VoxLink 定稿", "—", "GPU", "運作中"], ["Whisper small", "VoxLink 即時字幕", "—", "CPU", "運作中"]].map(function (r) {
        return "<tr><td><code>" + r[0] + "</code></td><td>" + r[1] + "</td><td>" + r[2] + "</td><td>" + r[3] + "</td><td>" + pill(r[4]) + "</td></tr>";
      }).join("") + '</tbody></table><p class="muted" style="margin:10px 0 0">模型服務設定：同時只載入 1 個模型、同模型 2 個並行、上下文 16K、閒置 5 分鐘卸載、保留 1 GB 給桌面。gpt-oss:20b 啟動失敗，故障排除前不開放。</p></div>');
  }

  // 單一應用詳情
  var ARCH = {
    "TOOL-01": [["使用者", "瀏覽器或 OpenCode"], ["反向代理", "正式站虛擬機"], ["GPU 仲裁器", "排隊、租用", 1], ["模型服務", "GPU 主機"]],
    "TOOL-02": [["使用者", "錄音、上傳"], ["VoxLink 網站", "正式站虛擬機", 1], ["工作程式", "GPU 主機"], ["語音模型", "即時字幕／定稿"]],
    "LEARNING-04": [["使用者", "申請打包"], ["反向代理", "正式站虛擬機"], ["課程包服務", "正式站虛擬機", 1], ["EEClass", "學校系統"]],
    "SYSTEM-03": [["各應用", "送出 GPU 工作"], ["GPU 仲裁器", "租用、心跳、排隊", 1], ["模型服務", "GPU 主機"]]
  };
  function archSvg(id, a) {
    var nodes = ARCH[id] || [["使用者", ""], [a.name, "架構待補", 1]];
    var W = 760, bw = 150, gap = (W - nodes.length * bw) / Math.max(nodes.length - 1, 1), H = 96;
    var s = '<svg class="arch" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' + esc(a.name) + ' 程式架構圖"><defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="#7A8594" stroke="none"/></marker></defs>';
    nodes.forEach(function (n, i) {
      var x = i * (bw + gap);
      s += '<rect x="' + x + '" y="18" width="' + bw + '" height="58" rx="10"' + (n[2] ? ' class="hl"' : "") + '/><text x="' + (x + bw / 2) + '" y="44" text-anchor="middle">' + esc(n[0]) + '</text><text class="sub" x="' + (x + bw / 2) + '" y="62" text-anchor="middle">' + esc(n[1]) + "</text>";
      if (i < nodes.length - 1) s += '<path d="M' + (x + bw + 4) + " 47 L" + (x + bw + gap - 6) + ' 47"/>';
    });
    return s + "</svg>";
  }
  function spark(seed) {
    var W = 300, H = 56, pts = [], v = 30;
    for (var i = 0; i < 24; i++) { v = Math.max(2, Math.min(95, v + Math.sin(i * 1.7 + seed) * 14 + Math.cos(i * .6 + seed * 2) * 6)); pts.push(v); }
    var x = function (i) { return 4 + (W - 8) * i / 23; }, y = function (v) { return H - 4 - (H - 8) * v / 100; };
    return '<svg class="chart" viewBox="0 0 ' + W + " " + H + '" aria-hidden="true"><polyline fill="none" stroke="var(--c1)" stroke-width="2" points="' + pts.map(function (v, i) { return x(i) + "," + y(v); }).join(" ") + '"/></svg>';
  }
  var detailMode = "avg";
  function adminApp(id) {
    var a = byId[id]; if (!a) return adminShell("apps", "找不到這個應用", "", '<div class="empty">沒有這個應用。<a href="#/admin/apps">回應用總覽</a></div>');
    var s = detailMode === "avg" ? SHARE[id] : (NOW_SHARE[id] || (SHARE[id] ? [0, SHARE[id][1], 0] : null));
    var tiles;
    if (EXTERNAL[id]) tiles = '<div class="empty">' + EXTERNAL[id] + "。</div>";
    else if (!s) tiles = '<div class="empty">' + esc(a.status) + "，還沒有資源用量。上線後這裡會顯示它占全部資源的比例。</div>";
    else tiles = '<div class="grid g3">' + [["CPU", s[0]], ["記憶體", s[1]], ["GPU 時間", s[2]]].map(function (x, i) {
      return '<div class="stat"><div class="k">占全部 ' + x[0] + '</div><div class="v">' + x[1] + '<small>%</small></div>' + spark(i + id.length) + '<div class="muted">過去 24 小時</div></div>';
    }).join("") + "</div>";
    var seg = '<div class="seg" role="group" aria-label="切換"><button data-mode="avg" aria-pressed="' + (detailMode === "avg") + '">24 小時平均</button><button data-mode="now" aria-pressed="' + (detailMode === "now") + '">即時</button></div>';
    var info = '<dl class="kv"><dt>分類</dt><dd>' + esc(CATS[a.cat] ? CATS[a.cat].label : a.cat) + "</dd><dt>狀態</dt><dd>" + pill(a.status) + "</dd><dt>版本</dt><dd>待補</dd><dt>負責人</dt><dd>" + esc(a.owner || "待補") + "</dd><dt>相依</dt><dd>" + ((a.deps || []).length ? a.deps.map(function (d) { return byId[d] ? '<a href="#/admin/app/' + d + '">' + esc(byId[d].name) + "</a>" : esc(d); }).join("、") : "無") + "</dd><dt>最後更新</dt><dd>" + esc(a.updated || "—") + "</dd></dl>";
    var links = '<div class="rel">' + (a.url ? '<a class="btn sm" href="#" data-open="' + esc(a.name) + '">' + icon("ext") + "開啟系統</a>" : "") + '<a class="btn sm" href="' + appHref(id) + '">使用者頁</a><a class="btn sm" href="#/admin/resources">資源監控</a></div>';
    var conf = a.confidential ? '<p class="note warn">產學機密工作區：後台只顯示狀態與資源用量，不顯示內容。</p>' : "";
    crumbs([["首頁", "#/"], ["管理後台", "#/admin/apps"], ["應用總覽", "#/admin/apps"], [a.name, ""]]);
    var body = conf + '<div class="card"><div style="display:flex;align-items:center;gap:12px;margin-bottom:12px"><h2 style="margin:0">占全部資源</h2>' + DEMO + '<span style="flex:1"></span>' + (s ? seg : "") + "</div>" + tiles + "</div>" +
      '<div class="card"><h2>程式架構圖</h2>' + archSvg(id, a) + (ARCH[id] ? "" : '<p class="muted" style="margin:8px 0 0">這個應用的架構還沒寫，先放占位。</p>') + "</div>" +
      '<div class="grid g2"><div class="card"><h2>服務資訊</h2>' + info + '</div><div class="card"><h2>連結</h2>' + links + "</div></div>";
    var html = adminShell("apps", a.name, pill(a.status), '<a href="#/admin/apps" class="muted" style="display:inline-flex;align-items:center;gap:4px;margin:-6px 0 10px">' + icon("back") + "應用總覽</a>" + body);
    return html;
  }

  // ── 首頁（新版入口：只列提案頁）──────────────────────────
  function home() {
    crumbs([["首頁", ""]]);
    return '<p class="note"><a href="#/" data-portal="#/">回首頁</a></p>';
  }

  var NAV_CATS = [["TOOL", "wrench"], ["LEARNING", "book"], ["WEBAPP", "globe"], ["INDUSTRY", "factory"], ["SYSTEM", "server"]];
  function renderNav() {
    var h = location.hash || "#/";
    var item = function (href, label, ico, n, on, portal, color) {
      return '<a class="nav-item" href="' + href + '"' + (portal ? ' data-portal="' + href + '"' : "") + (on ? ' aria-current="page"' : "") + (color ? ' style="--c:' + color + '"' : "") + ">" + icon(ico) + "<span>" + esc(label) + "</span>" + (n != null ? '<span class="n">' + n + "</span>" : "") + "</a>";
    };
    $("nav-body").innerHTML = "<h3>導覽</h3>" + item("#/", "首頁", "home", null, false, true) + item("#/table", "應用對帳表", "list", APPS.length, false, true) +
      "<h3>分類</h3>" + NAV_CATS.map(function (c) { var k = c[0], cat = CATS[k] || {}; return item("#/" + k, k + " " + (cat.label || k), c[1], APPS.filter(function (a) { return a.cat === k; }).length, false, true, cat.color); }).join("") +
      "<h3>常用</h3>" + item("#/llm/models", "地端 LLM 模型", "wrench", null, /^#\/llm/.test(h)) + item("#/vox/status", "VoxLink（聲鏈）", "mic", null, /^#\/vox/.test(h)) + item("#/course/home", "歷年課程", "book", null, /^#\/course/.test(h)) + item("#/note/home", "知識蒸餾", "sparkle", null, /^#\/note/.test(h)) + item("#/m3d/home", "3D 建模", "cube", null, /^#\/m3d/.test(h)) + item("#/me/keys", "我的帳號與金鑰", "user", null, /^#\/me/.test(h)) +
      "<h3>管理</h3>" + item("#/admin/apps", "共用後台", "server", null, /^#\/admin/.test(h)) +
      "<h3>對帳</h3>" + item("#/table?gap=1", "待補欄位的應用", "alert", null, false, true);
  }
  function openNav() { document.body.classList.add("nav-open"); $("nav-toggle").setAttribute("aria-expanded", "true"); }
  function closeNav() { document.body.classList.remove("nav-open"); $("nav-toggle").setAttribute("aria-expanded", "false"); }
  $("nav-toggle").onclick = openNav; $("nav-close").onclick = closeNav; $("scrim").onclick = closeNav;
  $("nav-body").addEventListener("click", function (e) { if (e.target.closest("a")) closeNav(); });

  function appHref(id) {
    if (id === "TOOL-01") return "#/llm/models";
    if (id === "TOOL-02") return "#/vox/status"; if (id === "LEARNING-01") return "#/note/home"; if (id === "LEARNING-03") return "#/course/home";
    var a = byId[id]; if (a && a.cat === "TOOL") return "#/tool/" + id;
    return "#/admin/app/" + id;
  }

  // ── 對話頁：照 OpenCode 工作階段的樣子（Portal 的對話頁與 OpenCode 桌面版用同一套）──
  var PROJECTS = [
    { n: "OMNIS", pinned: true, open: true, path: "工作區 /srv/work/omnis（實驗室主機）", sess: ["空白計畫書草稿", "整理期末報告大綱", "解釋這張圖表"] },
    { n: "SDGS 卡牌", pinned: true, open: false, path: "工作區 /srv/work/sdgs", sess: ["卡牌文案改寫"] },
    { n: "STATAI", pinned: false, open: false, path: "工作區 /srv/work/statai", sess: [] },
    { n: "VoxLink", pinned: false, open: false, path: "工作區 /srv/work/voxlink", sess: [] },
    { n: "一般（不綁專案）", pinned: false, open: false, path: "只聊天，不碰檔案", sess: ["中小企業導入 AI 的四段大綱"] }
  ];
  var PROJ = null, ocPanel = "", agentMode = "Build", ocCollapsed = window.innerWidth < 860;
  function sortProjects() { PROJECTS.sort(function (a, b) { return (b.pinned ? 1 : 0) - (a.pinned ? 1 : 0); }); }
  function ocMark() { return '<svg class="mark" viewBox="0 0 40 40" aria-hidden="true"><use href="#omnis-mark"/></svg>'; }
  function ocSide(sub) {
    return '<aside class="oc-side"><a class="side-btn new" href="#/llm/chat/pick">' + icon("plus") + '<span class="lbl">新增工作階段</span><span class="kbd">Ctrl T</span></a>' +
      '<button class="side-btn" data-act="find-sess">' + icon("search") + '<span class="lbl">搜尋工作階段</span></button>' +
      '<div class="oc-sec">專案 ' + icon("down") + '<span style="margin-left:auto">置頂的排前面</span></div>' +
      PROJECTS.map(function (p) {
        return '<div class="oc-proj' + (p.pinned ? " pinned" : "") + '" data-proj="' + esc(p.n) + '"><span class="tri">' + (p.open ? "▾" : "▸") + "</span>" + icon("folder") + "<span>" + esc(p.n) + '</span><button class="pin" data-pin="' + esc(p.n) + '" title="' + (p.pinned ? "取消置頂" : "置頂") + '">' + icon("pin") + "</button></div>" +
          (p.open ? p.sess.map(function (t, k) { return '<a class="oc-sess' + (k === 0 && p === PROJ && (sub === "demo" || sub === "working") ? " on" : "") + '" href="#/llm/chat/demo">' + icon("pencil") + esc(t) + "</a>"; }).join("") : "");
      }).join("") +
      '<div class="oc-user"><span class="av">示</span><div><b>示範使用者</b><small>碩士生・SDGS 組</small></div><button class="icon-btn" data-act="logout" title="登出">' + icon("logout") + "</button></div></aside>";
  }
  function ocComposer(state) {
    var m = MODELS[chatModel];
    var ph = state === "new" ? "想問什麼都可以，/ 可使用命令，@ 可加入上下文…" : "新增後續訊息，輸入 / 使用命令，輸入 @ 加入上下文…";
    var slash = /\/chat\/slash$/.test(location.hash);
    return '<div class="composer">' + popMenu("slash", CMDS, slash) + popMenu("atm", FILES, false) + '<label class="sr" for="cin">輸入訊息</label><textarea id="cin" rows="2" placeholder="' + ph + '">' + (slash ? "/" : "") + '</textarea>' +
      '<div class="c-row"><button class="ic-btn" data-act="attach" title="附加檔案、圖片，或用 @ 加入上下文">' + icon("plus") + "</button>" +
      '<div class="model-menu"><button data-act="agent" aria-haspopup="true" aria-expanded="false">' + esc(agentMode) + icon("down") + '</button><div class="menu left" id="amenu" hidden><button data-agent="Build"><b>Build</b><small>可以改檔案、執行指令（改之前會先問）</small></button><button data-agent="Plan"><b>Plan</b><small>只讀、先規劃，不動任何檔案</small></button></div></div>' +
      '<a class="oc-model" href="#/llm/chat/model">實驗室 / 地端 · ' + esc(m.name) + " · 免費" + icon("down") + '</a><a class="oc-model" href="#/llm/chat/tools">' + icon("wrench") + '工具 ' + TOOLS.filter(function (t) { return t[4]; }).length + '</a><span class="sp"></span>' +
      (state === "working" ? '<button class="send stop" data-act="stop" title="停止">' + icon("stop") + "</button>" : '<button class="send" data-act="send" title="送出">' + icon("send") + "</button>") + "</div></div>";
  }
  function ocEmpty(hasProj) {
    return '<div class="oc-scroll"><div class="oc-wm">OMNIS<small>地端 LLM・工作階段</small></div><div class="oc-comp">' + ocComposer("new") +
      '<div class="oc-meta"><a class="chip" href="#/llm/chat/pick">' + icon("folder") + (hasProj ? "<b>" + esc(PROJ.n) + "</b>" : '<b style="color:var(--warn)">先選專案</b>') + icon("down") + '</a><span class="path">' + (hasProj ? esc(PROJ.path) : "對話紀錄、檔案與權限都跟著專案走") + "</span></div>" +
      '<div class="chat-foot">對話存在你的帳號底下的這個專案；伺服器不拿去訓練。</div></div></div>';
  }
  function ocThread(state) {
    if (!PROJ) PROJ = PROJECTS[0];
    var head = '<div class="oc-head">' + icon("folder") + "<span>" + esc(PROJ.n) + "</span><span>/</span><b>空白計畫書草稿</b>" +
      '<button class="icon-btn sm" data-act="more" title="重新命名、分享、刪除">' + icon("more") + '</button><div class="menu left oc-smenu" id="smenu" hidden>' + SESS_MENU.map(function (r) { return '<button data-note="' + esc(r[0] + "：" + r[1] + "（線上版功能）") + '"><b>' + r[0] + "</b><small>" + r[1] + "</small></button>"; }).join("") + '</div><span class="sp"></span>' +
      '<button class="icon-btn sm" data-act="find" title="在這個工作階段裡搜尋">' + icon("search") + '</button><span class="perm">' + icon("shield") + "<span>權限：一般（改檔案前先問）</span></span>" +
      '<button class="icon-btn sm" data-act="split" title="右側面板：檔案與工具紀錄">' + icon("split") + "</button></div>";
    var u = '<div class="oc-u">你好，請幫我寫一份空白計畫書草稿，格式 Markdown，放到這個專案的資料夾。</div>';
    var body = state === "working"
      ? '<div class="oc-working"><i></i>工作中・' + esc(MODELS[chatModel].name) + "・正在寫檔案</div>"
      : '<div class="oc-a"><div class="tools">使用了 2 個工具：執行、寫入</div><p>已經在專案資料夾建立 <code>計畫書草稿.md</code>，分成六段：計畫目標、背景與必要性、執行計畫、資源需求、風險分析、預期效益。</p><p>要轉成 Word 或 PDF，用專案裡的「匯出」，或叫我再做一版 docx。</p><p class="muted">已建立檔案：<a href="#" data-note="線上版會開啟這個檔案">/srv/work/omnis/計畫書草稿.md</a></p><div class="acts"><button data-act="copy" title="複製回覆">' + icon("copy") + '</button><button data-act="regen" title="重新產生">' + icon("retry") + "</button></div></div>";
    return head + '<div class="oc-scroll"><div class="oc-thread">' + u + body + '</div></div><div class="oc-comp bottom">' + ocComposer(state === "working" ? "working" : "done") + "</div>";
  }
  function ocPickModal() {
    return '<div class="oc-modal"><div class="oc-dlg"><div class="dh">' + icon("folder") + '<b style="color:var(--ink)">選擇這個工作階段要用的專案</b></div>' +
      '<p class="dp">一定要選專案才能開始：對話紀錄、檔案與權限都跟著專案走。置頂的專案排最前面，也可以在左側用圖釘置頂。</p>' +
      PROJECTS.map(function (p) { return '<div tabindex="0" role="button" class="row' + (p === PROJ ? " on" : "") + '" data-pickproj="' + esc(p.n) + '"><span class="chk">' + (p === PROJ ? icon("check") : "") + "</span>" + icon("folder") + esc(p.n) + (p.pinned ? '<span class="pill plain" style="margin-left:6px">置頂</span>' : "") + '<span class="muted">' + (p.sess.length ? p.sess.length + " 個工作階段" : "還沒有工作階段") + "</span></div>"; }).join("") +
      '<div class="df"><button class="btn" data-act="newproj">' + icon("plus") + '新增專案</button><span style="flex:1"></span><a class="btn" href="#/llm/chat">取消</a>' + (PROJ ? '<a class="btn primary" href="#/llm/chat/ready">用這個專案開始</a>' : '<button class="btn primary" disabled>先選一個專案</button>') + '</div></div></div>';
  }
  function ocModelModal() {
    var rows = [["自動選擇：依你的任務挑", "看圖用 Gemma，其他用 Qwen", 2], ["地端 · Qwen3 14B · 免費", "實驗室", 0], ["地端 · Gemma 4 12B · 免費", "實驗室", 1], ["地端 · Qwen3 Coder · 免費", "實驗室・評估中", -1], ["地端 · bge-m3", "實驗室・只做嵌入，不能對話", -1]];
    var row = function (r) { return '<div class="row' + (r[2] === chatModel ? " on" : "") + '"' + (r[2] >= 0 ? ' data-model="' + r[2] + '"' : ' data-note="這個模型還不能對話"') + '><span class="chk">' + (r[2] === chatModel ? icon("check") : "") + "</span>" + esc(r[0]) + '<span class="muted">' + esc(r[1]) + (r[2] === chatModel ? "・預設 ›" : "") + "</span></div>"; };
    return '<div class="oc-modal"><div class="oc-dlg"><div class="dh">' + icon("search") + '<input placeholder="搜尋模型" aria-label="搜尋模型"><button class="icon-btn sm" data-note="加入自訂模型是管理者的事，到後台「主機與模型」">' + icon("plus") + "</button></div>" +
      '<div class="dg">建議</div>' + rows.slice(0, 1).map(row).join("") + '<div class="dg">自己指定</div>' + rows.slice(1).map(row).join("") +
      '<div class="df"><span class="muted" style="flex:1">只有實驗室的模型，沒有雲端。要加模型請負責人到後台「主機與模型」。</span><a class="btn" href="#/llm/chat">關閉</a></div></div>' +
      '<div class="oc-sub"><div class="sh">深入思考程度</div><div class="o">預設<span style="margin-left:auto">✓</span></div><div class="o">Low</div><div class="o">Medium</div><div class="o">High</div><div class="o">加入我的最愛<span class="kbd" style="margin-left:auto">Ctrl F</span></div><span class="meta">實驗室 · 16K 上下文<br>文字　圖片　工具</span></div></div>';
  }
  // OpenCode 原生指令全部保留
  var CMDS = [["/new", "開新的工作階段"], ["/sessions", "切換或續接工作階段"], ["/models", "換模型"], ["/agents", "換 Agent（Build、Plan、自訂）"], ["/init", "掃描專案並產生 AGENTS.md"], ["/review", "檢查目前的變更"], ["/compact", "壓縮上下文，騰出空間"], ["/undo", "復原上一則訊息與檔案變更"], ["/redo", "重做"], ["/share", "分享這個工作階段"], ["/export", "匯出成 Markdown"], ["/mcp", "查看與開關 MCP 工具"], ["/skills", "載入 Skill"], ["/themes", "換佈景主題"], ["/help", "全部指令與快捷鍵"]];
  var FILES = [["AGENTS.md", "專案規則"], ["計畫書草稿.md", "新增"], ["README.md", ""], ["docs/需求.md", ""], ["src/index.html", ""]];
  function popMenu(id, rows, show) { return '<div class="menu left oc-pop" id="' + id + '"' + (show ? "" : " hidden") + ">" + rows.map(function (r) { return '<button data-ins="' + esc(r[0]) + '"><b>' + esc(r[0]) + "</b><small>" + esc(r[1]) + "</small></button>"; }).join("") + "</div>"; }
  function ocRight() {
    var T = [["diff", "變更"], ["files", "檔案"], ["term", "終端機"], ["ctx", "狀態"]], b;
    if (ocPanel === "files") b = FILES.map(function (f) { return '<div class="row">' + icon("doc") + esc(f[0]) + '<span class="muted" style="margin-left:auto">' + f[1] + "</span></div>"; }).join("");
    else if (ocPanel === "term") b = '<pre class="oc-term">$ ls\nAGENTS.md  README.md  docs  src  計畫書草稿.md\n$ git status --short\n?? 計畫書草稿.md\n$ <span>▍</span></pre>';
    else if (ocPanel === "ctx") b = '<dl class="kv" style="padding:12px 14px;margin:0"><dt>上下文</dt><dd>5.2K / 16K（32%）</dd><dt>模型</dt><dd>' + esc(MODELS[chatModel].name) + '</dd><dt>MCP</dt><dd>omnis-tools <span class="pill ok">已連線</span></dd><dt>LSP</dt><dd>markdown <span class="pill ok">執行中</span></dd><dt>權限</dt><dd>讀取允許；寫檔與指令先問；git push 禁止</dd></dl>';
    else b = '<div class="row"><b>計畫書草稿.md</b><span class="pill ok" style="margin-left:auto">+6</span></div><pre class="oc-diff">+ # 計畫書草稿\n+ ## 一、計畫目標\n+ ## 二、背景與必要性\n+ ## 三、執行計畫\n+ ## 四、資源需求\n+ ## 五、風險分析與預期效益</pre><div style="display:flex;gap:8px;padding:0 14px"><button class="btn sm primary" data-note="線上版會保留這些變更。">保留</button><button class="btn sm" data-note="線上版會還原到改之前。">復原</button></div>';
    return '<aside class="oc-right"><div class="oc-rt">' + T.map(function (t) { return '<button data-panel="' + t[0] + '" aria-pressed="' + (ocPanel === t[0]) + '">' + t[1] + "</button>"; }).join("") + '<button class="icon-btn sm" style="margin-left:auto" data-act="split" title="關閉面板">×</button></div>' + b + "</aside>";
  }
  var SESS_MENU = [["重新命名", "改這個工作階段的名稱"], ["從這裡分岔", "複製一份，往另一個方向試"], ["分享", "給同專案的人看"], ["匯出", "存成 Markdown"], ["封存", "從清單收起來，之後找得回"], ["刪除", "刪掉後無法復原"]];
  function ocPage(sub) {
    crumbs([["首頁", "#/"], ["地端 LLM 模型", "#/llm/models"], ["工作階段", ""]]);
    if (sub === "splash") return '<div class="oc oc-center"><div class="oc-splash">' + ocMark() + '<b>OMNIS</b><span class="muted">地端 LLM・工作階段</span><div class="oc-prog"><i></i></div><small>連線到實驗室主機…</small></div></div>';
    if (sub === "login") return '<div class="oc oc-center"><div class="oc-login"><div class="oc-brand">' + ocMark() + '<b>OMNIS</b><i></i><span class="sub">實驗室地端 LLM</span></div><h2>用實驗室帳號登入</h2><p>登入後就能開工作階段。會開啟瀏覽器，用你平常登入實驗室系統的帳號；第一次用的人要先請負責人把你加進名單。</p><a class="oc-dark" style="display:grid;place-items:center;text-decoration:none" href="#/llm/chat/splash">用實驗室帳號登入</a><small style="text-align:center;margin-top:30px">有問題請聯絡負責人</small></div></div>';
    if (!PROJ && (sub === "ready" || sub === "model" || sub === "tools" || sub === "slash")) PROJ = PROJECTS[0];
    if (sub === "panel" && !ocPanel) ocPanel = "diff";
    var main = sub === "pick" ? ocEmpty(!!PROJ) + ocPickModal() : sub === "tools" ? ocEmpty(true) + ocToolsModal() : sub === "model" ? ocEmpty(true) + ocModelModal() : sub === "working" ? ocThread("working") : sub === "demo" || sub === "panel" ? ocThread("done") : ocEmpty(!!PROJ);
    return '<div class="oc' + (ocCollapsed ? " collapsed" : "") + '"><div class="oc-title"><button class="icon-btn sm" data-act="oc-side" title="顯示／收合側欄">' + icon("side") + '</button><span class="oc-tt">OMNIS 地端 LLM</span><a class="oc-back" href="#/llm/models">回 Portal 頁</a></div><div class="oc-body">' + ocSide(sub) + '<div class="oc-main">' + main + "</div>" + (ocPanel && (sub === "demo" || sub === "panel" || sub === "working") ? ocRight() : "") + "</div></div>";
  }

  // ── 3D 舞台：正投影，拖曳或方向鍵可以轉；不會自己轉 ────────────────
  var SCENE = null, CALM = matchMedia("(prefers-reduced-motion: reduce)").matches;
  function shade(hex, f) { var n = parseInt(hex.slice(1), 16), c = [n >> 16, n >> 8 & 255, n & 255].map(function (v) { return Math.round(f > 1 ? v + (255 - v) * (f - 1) : v * f); }); return "rgb(" + c + ")"; }
  function stage(id, h, cap, label, hint) {
    return '<div class="stage" style="--h:' + h + 'px"><canvas id="' + id + '" tabindex="0" role="img" aria-label="' + esc(label) + '"></canvas><div class="cap">' + cap + '</div><div class="hint">' + (hint || "拖曳可以轉，點下去看內容") + "</div></div>";
  }
  function startScene(id, o) {
    // o: {yaw, pitch, boxes:[{x,y,z,w,h,d,c,g,tip,href}], balls:[{x,y,z,r,c,t,id,tip}], lines:[[a,b]], labels:[{x,y,z,t,al}], pad:[l,t,r,b], pick(id), sel}
    if (SCENE) SCENE.stop(); SCENE = null;
    var cv = $(id); if (!cv) return;
    var ctx = cv.getContext("2d"), yaw = o.yaw, pitch = o.pitch, born = performance.now(), raf = 0, hits = [], down = null, hov = null, dead = false;
    function frame(now) {
      raf = 0; if (dead || !cv.isConnected) return;
      var grow = CALM ? 1 : Math.min(1, (now - born) / 900), ease = 1 - Math.pow(1 - grow, 3);
      var W = cv.clientWidth, H = cv.clientHeight; if (!W) return; var dpr = Math.min(devicePixelRatio || 1, 2);
      if (cv.width !== Math.round(W * dpr)) cv.width = Math.round(W * dpr); if (cv.height !== Math.round(H * dpr)) cv.height = Math.round(H * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
      var sa = Math.sin(yaw), ca = Math.cos(yaw), sb = Math.sin(pitch), cb = Math.cos(pitch);
      var pr = function (x, y, z) { var X = x * ca - z * sa, Z = x * sa + z * ca; return [X, -(y * cb + Z * sb), Z]; };
      var lo = [1e9, 1e9], hi = [-1e9, -1e9], eat = function (p) { for (var k = 0; k < 2; k++) { lo[k] = Math.min(lo[k], p[k]); hi[k] = Math.max(hi[k], p[k]); } };
      (o.boxes || []).forEach(function (b) { [0, 1].forEach(function (i) { [0, 1].forEach(function (j) { eat(pr(b.x + i * b.w, b.y + b.h, b.z + j * b.d)); eat(pr(b.x + i * b.w, b.y, b.z + j * b.d)); }); }); });
      (o.balls || []).forEach(function (b) { eat(pr(b.x, b.y, b.z)); });
      var pad = W < 620 ? o.padS || o.pad : o.pad, s = Math.min((W - pad[0] - pad[2]) / (hi[0] - lo[0]), (H - pad[1] - pad[3]) / (hi[1] - lo[1]));
      var ox = pad[0] + (W - pad[0] - pad[2] - (hi[0] - lo[0]) * s) / 2 - lo[0] * s, oy = pad[1] + (H - pad[1] - pad[3] - (hi[1] - lo[1]) * s) / 2 - lo[1] * s;
      var P = function (x, y, z) { var p = pr(x, y, z); return [ox + p[0] * s, oy + p[1] * s, p[2]]; };
      hits = [];
      var poly = function (pts, fill, b, line) { ctx.beginPath(); pts.forEach(function (p, i) { ctx[i ? "lineTo" : "moveTo"](p[0], p[1]); }); ctx.closePath(); if (fill) { ctx.fillStyle = fill; ctx.fill(); } if (line) { ctx.strokeStyle = line; ctx.lineWidth = 1; ctx.stroke(); } if (b && (b.href || b.tip)) hits.push({ p: pts, b: b }); };
      (o.boxes || []).map(function (b) { return [pr(b.x + b.w / 2, 0, b.z + b.d / 2)[2], b]; }).sort(function (m, n) { return n[0] - m[0] || m[1].y - n[1].y; }).forEach(function (e) {
        var b = e[1], k = Math.max(0, Math.min(1, ease * 1.6 - (b.x - (o.x0 || 0)) / (o.span || 20) * .6)), y0 = b.y * k, y1 = (b.y + b.h) * k, x1 = b.x + b.w, z1 = b.z + b.d, on = hov && hov.g === b.g && b.g != null;
        var c = on ? shade(b.c, 1.25) : b.c;
        var q = function (x, y, z) { return P(x, y, z); };
        if (b.flat) { poly([q(b.x, 0, b.z), q(x1, 0, b.z), q(x1, 0, z1), q(b.x, 0, z1)], b.c, b, b.line); return; }
        var side = function (nx, nz, pts) { if (nx * sa + nz * ca < -.001) poly(pts, shade(c, nz ? .84 : .7), b); };
        side(0, -1, [q(b.x, y0, b.z), q(x1, y0, b.z), q(x1, y1, b.z), q(b.x, y1, b.z)]);
        side(0, 1, [q(b.x, y0, z1), q(x1, y0, z1), q(x1, y1, z1), q(b.x, y1, z1)]);
        side(-1, 0, [q(b.x, y0, b.z), q(b.x, y0, z1), q(b.x, y1, z1), q(b.x, y1, b.z)]);
        side(1, 0, [q(x1, y0, b.z), q(x1, y0, z1), q(x1, y1, z1), q(x1, y1, b.z)]);
        poly([q(b.x, y1, b.z), q(x1, y1, b.z), q(x1, y1, z1), q(b.x, y1, z1)], shade(c, 1.12), b);
      });
      var at = {};
      (o.balls || []).forEach(function (b) { var p = P(b.x * ease, b.y * ease, b.z * ease); at[b.id] = p; });
      var near = function (a) { return !o.sel || a === o.sel || (o.lines || []).some(function (l) { return l[0] === o.sel && l[1] === a || l[1] === o.sel && l[0] === a; }); };
      (o.lines || []).forEach(function (l) { var a = at[l[0]], b = at[l[1]], hot = o.sel && (l[0] === o.sel || l[1] === o.sel); ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.strokeStyle = hot ? "#0E7C86" : "#C3CCD6"; ctx.lineWidth = hot ? 2.2 : 1; ctx.stroke(); });
      var font = getComputedStyle(document.documentElement).fontFamily;
      (o.balls || []).slice().sort(function (a, b) { return at[b.id][2] - at[a.id][2]; }).forEach(function (b) {
        var p = at[b.id], f = 1 - p[2] * .012, r = b.r * f * (W < 620 ? .75 : 1), dim = !near(b.id);
        ctx.globalAlpha = dim ? .35 : 1; var g = ctx.createRadialGradient(p[0] - r * .35, p[1] - r * .4, r * .1, p[0], p[1], r); g.addColorStop(0, shade(b.c, 1.55)); g.addColorStop(1, b.c);
        ctx.beginPath(); ctx.arc(p[0], p[1], r, 0, 7); ctx.fillStyle = g; ctx.fill();
        if (b.id === o.sel) { ctx.lineWidth = 3; ctx.strokeStyle = "#1A222C"; ctx.stroke(); }
        if (b.big || b.id === o.sel || W > 620) { ctx.font = (b.big ? "600 14px " : "13px ") + font; ctx.textAlign = "center"; ctx.lineWidth = 4; ctx.strokeStyle = "rgba(246,248,250,.92)"; ctx.strokeText(b.t, p[0], p[1] + r + 15); ctx.fillStyle = "#1A222C"; ctx.fillText(b.t, p[0], p[1] + r + 15); }
        ctx.globalAlpha = 1; hits.push({ c: p, r: Math.max(r, 20), b: b });
      });
      (o.labels || []).forEach(function (l) { if (l.wide && W < 620) return; var p = P(l.x, l.y || 0, l.z); ctx.font = (l.b ? "600 13px " : "12px ") + font; ctx.textAlign = l.al || "center"; ctx.fillStyle = l.b ? "#1A222C" : "#5B6673"; ctx.fillText(l.t, p[0], p[1] + (l.dy || 0)); });
      if (grow < 1) ask();
    }
    function ask() { if (!raf && !dead) raf = requestAnimationFrame(frame); }
    function find(e) {
      var r = cv.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
      for (var i = hits.length - 1; i >= 0; i--) {
        var h = hits[i]; if (h.c) { if (Math.hypot(h.c[0] - x, h.c[1] - y) <= h.r) return h.b; continue; }
        for (var a = 0, b = h.p.length - 1, inn = false; a < h.p.length; b = a++) { var p = h.p[a], q = h.p[b]; if (p[1] > y !== q[1] > y && x < (q[0] - p[0]) * (y - p[1]) / (q[1] - p[1]) + p[0]) inn = !inn; } if (inn) return h.b;
      }
      return null;
    }
    var y0 = o.yaw;
    var turn = function (dx, dy) { yaw = o.free ? yaw + dx : Math.max(y0 - .55, Math.min(y0 + .55, yaw + dx)); pitch = Math.max(.22, Math.min(1.25, pitch + dy)); ask(); };
    cv.onpointerdown = function (e) { down = { x: e.clientX, y: e.clientY, m: 0 }; cv.setPointerCapture(e.pointerId); };
    cv.onpointermove = function (e) {
      if (down) { var dx = e.clientX - down.x, dy = e.clientY - down.y; down.m += Math.abs(dx) + Math.abs(dy); down.x = e.clientX; down.y = e.clientY; cv.classList.add("drag"); turn(dx * .008, dy * .006); cv.removeAttribute("data-tip"); return; }
      var b = find(e); if (b !== hov) { hov = b; cv.classList.toggle("hit", !!(b && (b.href || b.id))); if (b && b.tip) cv.setAttribute("data-tip", b.tip); else cv.removeAttribute("data-tip"); ask(); }
    };
    cv.onpointerup = function (e) { var d = down; down = null; cv.classList.remove("drag"); if (d && d.m < 6) { var b = find(e); if (b && b.href) location.hash = b.href; else if (b && b.id && o.pick) o.pick(b.id); } };
    cv.onpointercancel = function () { down = null; }; cv.onpointerleave = function () { hov = null; cv.removeAttribute("data-tip"); ask(); };
    cv.onkeydown = function (e) { var k = { ArrowLeft: [-.1, 0], ArrowRight: [.1, 0], ArrowUp: [0, -.07], ArrowDown: [0, .07] }[e.key]; if (k) { e.preventDefault(); turn(k[0], k[1]); } };
    var ro = new ResizeObserver(ask); ro.observe(cv);
    SCENE = { stop: function () { dead = true; ro.disconnect(); cancelAnimationFrame(raf); }, set: function (k, v) { o[k] = v; ask(); } };
    ask();
  }

  // ── 系統內頁首：名稱、分頁、離開 ─────────────────────────────
  function sysHead(name, ico, base, tabs, cur, back) {
    return '<div class="sys-head"><span class="nm">' + icon(ico) + esc(name) + '</span><nav class="tabs" aria-label="' + esc(name) + ' 分頁">' + tabs.map(function (x) { return '<a href="' + base + "/" + x[0] + '"' + (x[0] === cur ? ' aria-current="page"' : "") + ">" + esc(x[1]) + "</a>"; }).join("") + '</nav><a class="back" href="' + back[1] + '">' + esc(back[0]) + "</a></div>";
  }
  function portalBack(cat) { return '" data-portal="#/' + cat; }
  IC.play = '<path d="M7 4.5v15l12-7.5z" fill="currentColor" stroke="none"/>'; IC.pause = '<path d="M8 5v14M16 5v14" stroke-width="3.4"/>';
  IC.img = '<rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="8.5" cy="10" r="1.6"/><path d="m4 18 5.5-5 4 3.5 3-2.5 4 4"/>'; IC.user = '<circle cx="12" cy="8" r="4"/><path d="M4 21c1-4.5 4-6.5 8-6.5s7 2 8 6.5"/>';
  IC.trash = '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>'; IC.sparkle = '<path d="M12 3l2 6.5L20.5 12 14 14.5 12 21l-2-6.5L3.5 12 10 9.5z"/>'; IC.link = '<path d="M10 14a4 4 0 0 0 6 .4l3-3a4 4 0 0 0-5.700-5.700L12 7M14 10a4 4 0 0 0-6-.4l-3 3a4 4 0 0 0 5.700 5.700L12 17"/>';

  // ── 登入與金鑰 ─────────────────────────────────────────────
  var LG = { way: "eeclass", keep: true };
  function keyParts(who, app, use, tail) { return '<span>omnis<small>固定開頭</small></span><span class="hot">' + esc(who) + '<small>誰</small></span><span class="hot">' + esc(app) + '<small>哪個應用</small></span><span class="hot">' + esc(use) + "<small>用在哪裡</small></span><span>" + tail + "<small>亂碼</small></span>"; }
  function loginPage(st) {
    crumbs([["首頁", "#/"], ["登入", ""]]);
    var off = st === "offline", inv = st === "invite" || LG.way === "invite" && !st;
    var al = off ? '<div class="alert w">' + icon("alert") + "<div><b>EEClass 現在連不上，仍然可以登入</b><br>曾經登入過的人，用同一組 EEClass 帳號密碼就能進來。第一次來的人要等 EEClass 恢復。</div></div>" : st === "wrong" ? '<div class="alert b" role="alert">' + icon("alert") + "<div><b>帳號或密碼不對</b><br>請用你平常登入 EEClass 的那一組。再錯 4 次會暫停 15 分鐘。</div></div>" : st === "pending" ? '<div class="alert w">' + icon("clock") + "<div><b>帳號正確，等負責人核准</b><br>已通知負責人。核准後直接用同一組帳密登入，不必重新申請。</div></div>" : "";
    var f = '<h1>登入 OMNIS</h1><p class="muted" style="margin:0">登入一次，實驗室所有應用都能用。</p><div class="seg" role="group" aria-label="登入方式"><button data-way="eeclass" aria-pressed="' + !inv + '">EEClass 帳號</button><button data-way="invite" aria-pressed="' + inv + '">受邀帳號</button></div>' + al +
      '<label class="fld"><span>' + (inv ? "受邀時設定的帳號" : "EEClass 帳號") + '</span><input class="inp" id="lg-u" autocomplete="username"' + (st === "wrong" || st === "pending" ? ' value="demo-student"' : "") + '></label><label class="fld"><span>密碼</span><input class="inp" type="password" autocomplete="current-password"' + (st === "wrong" ? ' aria-invalid="true"' : "") + "></label>" +
      '<label class="ck"><input type="checkbox" data-act="keep"' + (LG.keep ? " checked" : "") + '><span>在這台電腦保持登入<br><small class="muted" id="keepnote">' + keepNote() + "</small></span></label>" +
      (inv ? '<p class="keep">這組密碼是你自己設的，系統只存加鹽雜湊，沒有人看得到。</p>' : '<p class="keep"><b>登入後會加密保存你的 EEClass 帳號密碼</b>，用來同步課程，以及在 EEClass 掛掉時讓你登入。隨時可以在「我的帳號」刪除。不想被保存，請改用受邀帳號。</p>') +
      '<button class="btn primary" style="width:100%;height:46px;justify-content:center;margin-top:14px;font-size:16px" data-act="login">登入</button>';
    var b = '<div style="display:flex;align-items:center;gap:8px;font-weight:700">' + icon("check") + "登入成功，金鑰已經發給你</div><p style=\"margin:0\">這一把所有應用都能用，網頁會自動帶上。接 OpenCode 或自己的程式時才需要複製。</p>" +
      '<div class="kbox mono">omnis_<em>demo</em>_<em>all</em>_<em>login</em>_7f3a••••••••••9c21</div><div class="row2"><button class="btn" data-note="已複製金鑰（示範）。">' + icon("copy") + '複製</button><a class="btn ghost" href="#/me/keys">看我的金鑰</a></div><small>完整的金鑰只出現這一次。沒記下來也沒關係，撤銷再發一把就好。</small><span style="flex:1"></span>' +
      '<a class="btn" style="height:46px;justify-content:center" href="#/" data-portal="#/">進入 OMNIS</a>';
    var sw = [["", "正常"], ["wrong", "打錯密碼"], ["offline", "EEClass 掛掉"], ["pending", "第一次來"], ["done", "登入成功"]];
    return '<div class="lg"><div class="lg-l"><div class="flip' + (st === "done" ? " back" : "") + '" id="flip"><div class="flip-in"><form class="face front" onsubmit="return false">' + f + '</form><div class="face rear">' + b + "</div></div></div>" +
      '<div class="demo-sw">看不同情況：' + sw.map(function (x) { return '<a class="btn sm" href="#/login' + (x[0] ? "/" + x[0] : "") + '"' + ((st || "") === x[0] ? ' aria-current="page" style="border-color:var(--accent);color:var(--accent)"' : "") + ">" + x[1] + "</a>"; }).join("") + "</div></div>" +
      '<div class="lg-r"><h2>登入一次，之後在自己的電腦上<br>就不用再登入。</h2><ul><li>' + icon("clock") + "<div><b>有在用就一直保持</b><span>連續 30 天沒來，才需要再輸入一次密碼。</span></div></li><li>" + icon("key") + "<div><b>金鑰自動發，不用去申請</b><span>一把通用。名稱會寫明是誰、哪個應用、用在哪裡。</span></div></li><li>" + icon("shield") + "<div><b>EEClass 掛掉也進得來</b><span>改用實驗室自己的白名單驗證，權限不變。</span></div></li></ul></div></div>";
  }
  function keepNote() { return LG.keep ? "有在用就自動延長，30 天沒來才需要再登入" : "12 小時後自動登出，適合公用電腦"; }
  var NK = { app: "llm", use: "opencode-nb" };
  var KAPPS = [["all", "全部應用"], ["llm", "地端 LLM"], ["vox", "VoxLink"], ["note", "NoteDistill"], ["course", "歷年課程"], ["ocr", "OCR"], ["eeclass", "EEClass"], ["statai", "STATAI"], ["market", "研究報告"], ["sched", "排程"]];
  function keyPreview() { var ok = /^[a-z][a-z0-9-]{0,19}$/.test(NK.use); return '<div class="kname">' + keyParts("demo", NK.app, NK.use || "…", "32 碼") + '</div><p class="muted" style="margin:8px 0 0;' + (ok ? "" : "color:var(--danger)") + '">' + (ok ? "看到這個名字，就知道是 demo 在 " + esc(NK.use) + " 上用" + KAPPS.filter(function (a) { return a[0] === NK.app; })[0][1] + "。" : "用途只能是小寫英文、數字和 -，開頭要是英文，最多 20 個字。") + "</p>"; }
  function mePage() {
    crumbs([["首頁", "#/"], ["我的帳號與金鑰", ""]]);
    var keys = [["omnis_demo_all_login", "8f21", "所有應用", "這台電腦", "剛剛", "有在用就延長", 1], ["omnis_demo_llm_opencode-nb", "c07d", "地端 LLM", "筆電的 OpenCode", "2 小時前", "剩 164 天", 0], ["omnis_demo_vox_phone", "51be", "VoxLink", "手機錄音", "昨天 16:52", "剩 12 天", 2]];
    return '<div class="a-head"><h1>我的帳號與金鑰</h1><span class="sp"></span><a class="btn" href="#/login">' + icon("logout") + '登出</a></div><div class="two"><div class="col"><div class="card"><h2>我的金鑰</h2><div class="tbl-x"><table class="table"><thead><tr><th>名稱</th><th>能用</th><th>用在</th><th>上次使用</th><th>到期</th><th></th></tr></thead><tbody>' +
      keys.map(function (k) { return '<tr><td><span class="mono">' + k[0] + '</span><br><small class="muted">最後 4 碼 ' + k[1] + "</small></td><td>" + k[2] + "</td><td>" + k[3] + "</td><td>" + k[4] + "</td><td>" + (k[6] === 2 ? '<span class="pill dev">' + k[5] + "</span>" : k[5]) + '</td><td style="text-align:right">' + (k[6] === 1 ? '<span class="pill ok">目前登入</span>' : '<button class="btn sm" data-note="撤銷後，用這把金鑰的裝置會立刻不能用；其他裝置不受影響。">撤銷</button>') + "</td></tr>"; }).join("") +
      '</tbody></table></div></div><div class="card"><h2>再發一把</h2><p class="muted" style="margin:0 0 12px">一個裝置一把。弄丟時只要撤銷那一把。</p><div class="grid g2"><label class="fld"><span>能用哪個應用</span><select class="sel" id="nk-app">' + KAPPS.map(function (a) { return '<option value="' + a[0] + '"' + (a[0] === NK.app ? " selected" : "") + ">" + a[1] + "</option>"; }).join("") + '</select></label><label class="fld"><span>用在哪裡</span><input class="inp" id="nk-use" value="' + esc(NK.use) + '" maxlength="24" autocomplete="off"></label></div><div id="nk-pv" aria-live="polite">' + keyPreview() + '</div><button class="btn primary" style="margin-top:14px" data-note="線上版會發出金鑰，完整內容只出現一次。">發金鑰</button></div></div>' +
      '<div class="col"><div class="card"><h2>我的帳號</h2><dl class="kv" style="grid-template-columns:84px minmax(0,1fr)"><dt>代號</dt><dd>demo</dd><dt>角色</dt><dd>成員</dd><dt>登入方式</dt><dd>EEClass <span class="pill ok">已驗證</span></dd><dt>保持登入</dt><dd>到 1 月 15 日，有在用會自動延長</dd></dl><button class="btn" style="margin-top:12px" data-note="其他裝置會立刻登出，這台不受影響。">登出其他裝置</button></div>' +
      '<div class="card"><h2>保存的 EEClass 帳密</h2><dl class="kv" style="grid-template-columns:84px minmax(0,1fr)"><dt>狀態</dt><dd><span class="pill ok">加密保存</span></dd><dt>用途</dt><dd>同步課程、EEClass 掛掉時登入</dd><dt>上次使用</dt><dd>今天 06:10，同步課程</dd></dl><p class="muted">任何人都看不到內容，包括管理者。</p><button class="btn" style="color:var(--danger)" data-note="刪除後就不能自動同步課程，EEClass 掛掉時也不能登入。線上版會先請你確認。">' + icon("trash") + "刪除保存的帳密</button></div></div></div>";
  }

  // ── VoxLink 紀錄：照現行頁面，只拿掉轉錄佇列 ─────────────────────
  var RV = { open: { "115-1": 1, "115-1企業電腦網路": 1 }, a: {}, t: {}, q: "", course: "", st: "" };
  var RECS = [[24, "115-1", "企業電腦網路", 15, "2026-12-15 14:02", "OSPF 多區域設計", "transcribing", 9930, 0], [22, "115-1", "企業電腦網路", 14, "2026-12-08 14:01", "OSPF 與路由收斂", "completed", 9660, 1], [18, "115-1", "企業電腦網路", 13, "2026-12-01 14:03", "距離向量路由", "completed", 9480, 1], [15, "115-1", "企業電腦網路", 12, "2026-11-24 14:00", "子網路切割", "needs_review", 9720, 0],
    [23, "115-1", "電腦網路安全", 14, "2026-12-11 14:04", "TLS 交握", "completed", 9300, 0], [19, "115-1", "電腦網路安全", 13, "2026-12-04 14:02", "公開金鑰基礎建設", "completed", 9120, 1], [17, "115-1", "管理資訊系統", 13, "2026-11-30 09:10", "ERP 導入案例", "completed", 10200, 0], [14, "115-1", "管理資訊系統", 12, "2026-11-23 09:08", "", "failed", 8400, 0], [6, "114-2", "資料庫系統", 8, "2026-04-14 14:00", "正規化", "completed", 9000, 1], [5, "114-2", "資料庫系統", 7, "2026-04-07 14:00", "交易與鎖", "completed", 8940, 1]];
  var RST = { transcribing: ["dev", "轉錄中"], completed: ["ok", "已完成"], needs_review: ["dev", "待確認"], failed: ["bad", "失敗"] };
  function hms(s) { return Math.floor(s / 3600) + ":" + ("0" + Math.floor(s % 3600 / 60)).slice(-2) + ":" + ("0" + Math.floor(s % 60)).slice(-2); }
  function recBody() {
    var f = RV.q || RV.course || RV.st, rows = RECS.filter(function (r) { return (!RV.q || (r[2] + r[5] + r[4]).toLowerCase().indexOf(RV.q.toLowerCase()) >= 0) && (!RV.course || r[2] === RV.course) && (!RV.st || r[6] === RV.st); }), h = "", terms = [];
    rows.forEach(function (r) { if (terms.indexOf(r[1]) < 0) terms.push(r[1]); });
    var box = function (kind, rs) { var ok = rs.filter(function (r) { return r[6] !== "failed" || kind !== "t"; }); return ok.length && ok.every(function (r) { return RV.a[r[0]]; }); };
    var grp = function (cls, key, name, note, rs) { var op = f || RV.open[key]; return '<tr class="' + cls + '"><td><input type="checkbox" aria-label="選取「' + name + '」全部錄音" data-rall="' + rs.map(function (r) { return r[0]; }) + '"' + (box("a", rs) ? " checked" : "") + '></td><td colspan="9"><button class="tg" data-rg="' + key + '" aria-expanded="' + !!op + '">' + icon("down") + name + "</button><small>" + note + "</small></td></tr>"; };
    terms.forEach(function (t) {
      var tr = rows.filter(function (r) { return r[1] === t; }), cs = []; tr.forEach(function (r) { if (cs.indexOf(r[2]) < 0) cs.push(r[2]); });
      h += grp("g1", t, t + " 學期", cs.length + " 門課，" + tr.length + " 筆", tr); if (!f && !RV.open[t]) return;
      cs.forEach(function (c) {
        var rs = tr.filter(function (r) { return r[2] === c; }), bad = rs.filter(function (r) { return r[6] === "failed"; }).length, rev = rs.filter(function (r) { return r[6] === "needs_review"; }).length;
        h += grp("g2", t + c, c, rs.length + " 堂，最近 " + rs[0][4].slice(5, 10).replace("-", "/") + (rev ? "，" + rev + " 筆待確認" : "") + (bad ? "，" + bad + " 筆失敗" : ""), rs); if (!f && !RV.open[t + c]) return;
        rs.forEach(function (r) {
          var i = r[0], has = r[6] === "completed" || r[6] === "needs_review", s = RST[r[6]];
          h += '<tr class="' + (RV.a[i] || RV.t[i] ? "sel" : "") + '"><td><input type="checkbox" aria-label="選取整筆" data-rall="' + i + '"' + (RV.a[i] && (RV.t[i] || !has) ? " checked" : "") + "></td><td>" + r[4].slice(5).replace("-", "/") + '</td><td class="mono">' + r[4].slice(0, 10).replace(/-/g, "") + "_" + r[2] + "_W" + r[3] + "</td><td>第 " + r[3] + " 週" + (r[5] ? '<br><span class="muted">' + r[5] + "</span>" : "") + '</td><td><span class="pill ' + s[0] + '">' + s[1] + "</span></td><td>" + hms(r[7]) + '</td><td><input type="checkbox" aria-label="要錄音" data-ra="' + i + '"' + (RV.a[i] ? " checked" : "") + '></td><td><span class="row2" style="flex-wrap:nowrap"><input type="checkbox" aria-label="要逐字稿" data-rt="' + i + '"' + (RV.t[i] ? " checked" : "") + (has ? "" : " disabled") + '><select class="sel sm" aria-label="逐字稿格式"' + (has ? "" : " disabled") + "><option>Markdown</option><option>TXT</option><option>SRT</option><option>VTT</option></select></span></td><td>" + (r[8] ? '<a href="#/note/week">看筆記</a>' : has ? '<button class="btn sm" data-note="已交給 NoteDistill，今晚處理（示範）。">送出</button>' : '<span class="muted">還不能送</span>') + '</td><td style="white-space:nowrap">' + (r[6] === "failed" ? '<button class="btn sm" data-note="重新排進轉錄（示範）。">重試</button>' : has ? '<a class="btn sm" href="#/course/week">' + (r[6] === "needs_review" ? "確認" : "開啟") + "</a>" : "") + '<button class="icon-btn sm" style="display:inline-grid;vertical-align:middle" title="刪除" aria-label="刪除" data-note="刪除會同時移除錄音與所有逐字稿版本，無法復原。線上版會先請你確認。">' + icon("trash") + "</button></td></tr>";
        });
      });
    });
    return h || '<tr><td colspan="10"><div class="empty">沒有符合的錄音。換個關鍵字，或清掉篩選。</div></td></tr>';
  }
  function recCount() { var n = Object.keys(RV.a).length + Object.keys(RV.t).length; return [n, n > 1 ? "下載所選（" + n + " 個檔，打包 ZIP）" : "下載所選"]; }
  function vxRecords() {
    var n = recCount();
    return '<div class="card"><div class="row2" style="margin-bottom:12px"><h2 style="margin:0">錄音與逐字稿</h2><span class="muted">' + RECS.length + ' 筆，只顯示你的紀錄</span></div><div class="row2" role="search"><input class="inp" style="flex:1 1 240px;width:auto" id="rv-q" type="search" placeholder="搜尋檔名、課程或主題" aria-label="搜尋檔名、課程或主題" value="' + esc(RV.q) + '"><select class="sel" style="width:auto" id="rv-c" aria-label="課程"><option value="">全部課程</option>' + ["企業電腦網路", "電腦網路安全", "管理資訊系統", "資料庫系統"].map(function (c) { return "<option" + (RV.course === c ? " selected" : "") + ">" + c + "</option>"; }).join("") + '</select><select class="sel" style="width:auto" id="rv-s" aria-label="狀態"><option value="">全部狀態</option>' + Object.keys(RST).map(function (k) { return '<option value="' + k + '"' + (RV.st === k ? " selected" : "") + ">" + RST[k][1] + "</option>"; }).join("") + '</select></div><div class="row2" style="margin:12px 0"><button class="btn primary" id="rv-dl"' + (n[0] ? "" : " disabled") + ' data-note="線上版會下載勾選的檔案。">' + n[1] + '</button><button class="btn" data-act="rv-all">全部展開</button></div><div class="tbl-x"><table class="table rv" style="min-width:1080px"><thead><tr><th></th><th>錄音時間</th><th>檔名</th><th>堂次與主題</th><th>狀態</th><th>長度</th><th>錄音</th><th>逐字稿與格式</th><th>知識蒸餾</th><th></th></tr></thead><tbody id="rv-b">' + recBody() + "</tbody></table></div></div>";
  }
  function rvPaint() { $("rv-b").innerHTML = recBody(); var n = recCount(); $("rv-dl").disabled = !n[0]; $("rv-dl").textContent = n[1]; }

  // ── 歷年課程 ───────────────────────────────────────────────
  var KD = [["錄音", "#257de0"], ["逐字稿", "#008f73"], ["教材", "#c98500"], ["筆記", "#6a4ce2"]];
  var CTABS = [["home", "學期總覽"], ["week", "單週整合"], ["upload", "上傳筆記"], ["search", "搜尋"]];
  var TERMS = { // 每個字元是一週：f=四樣齊 3=缺筆記 2=只有錄音與逐字稿 m=只有教材 0=沒有 x=考試 .=還沒到
    "115-1": { now: 15, rows: [["企業電腦網路", "mf3f3f3fx3ffff2..x"], ["電腦網路安全", "mf33f3f3x333f3...x"], ["管理資訊系統", "m3m3333mx33m30...x"]] },
    "114-2": { now: 18, rows: [["資料庫系統", "mfffffffxfff3ff3fx"], ["統計學", "m333m33fx3m33f33mx"], ["專案管理", "m2m22m2mx2m2m2m2mx"]] },
    "114-1": { now: 18, rows: [["研究方法", "mm3mmm3mxm3mmm3mmx"], ["機器學習", "mfff3fffxff3ffff3x"]] }
  };
  var CK = { f: [1, 1, 1, 1], 3: [1, 1, 1, 0], 2: [1, 1, 0, 0], m: [0, 0, 1, 0], 0: [0, 0, 0, 0] }, CT = { term: "115-1", view: "3d" };
  function cellTip(c, w, k) { return c + " 第 " + w + " 週：" + (k === "x" ? "考試週" : k === "." ? "還沒上課" : KD.map(function (d, i) { return d[0] + (CK[k][i] ? "有" : "缺"); }).join("、")); }
  function kdLegend() { return KD.map(function (d) { return '<span class="kd" style="--k:' + d[1] + '"><i></i>' + d[0] + "</span>"; }).join(""); }
  function have(k) { return CK[k] ? CK[k].reduce(function (a, b) { return a + b; }, 0) : 0; }
  function courseHome() {
    var t = TERMS[CT.term], done = 0, tot = 0, rec = 0;
    t.rows.forEach(function (r) { r[1].split("").forEach(function (k) { if (!CK[k]) return; done += have(k); tot += 4; rec += CK[k][0]; }); });
    var sel = '<div class="seg" role="group" aria-label="學期">' + Object.keys(TERMS).map(function (k) { return '<button data-term="' + k + '" aria-pressed="' + (k === CT.term) + '">' + k + "</button>"; }).join("") + '</div><div class="seg" role="group" aria-label="檢視方式"><button data-cview="3d" aria-pressed="' + (CT.view === "3d") + '">立體</button><button data-cview="table" aria-pressed="' + (CT.view === "table") + '">表格</button></div>';
    var main = CT.view === "3d" ? stage("cstage", 470, kdLegend(), CT.term + " 學期每門課每週收到的資料，立體圖；切到表格可以看同一份數字", innerWidth < 620 ? "最近 8 週，全部請看表格" : "一根柱子是一週，缺哪一色就是缺哪一樣。拖曳可以轉") :
      '<div class="card"><div class="tbl-x"><table class="hm"><thead><tr><th class="c">課程</th>' + Array.from({ length: 18 }, function (_, i) { return "<th>" + (i + 1) + "</th>"; }).join("") + "</tr></thead><tbody>" + t.rows.map(function (r) { return '<tr><th class="c" scope="row"><a href="#/course/c">' + r[0] + "</a></th>" + r[1].split("").map(function (k, i) { var tp = cellTip(r[0], i + 1, k); return "<td>" + (k === "." ? '<span class="x fu" data-tip="' + tp + '">·</span>' : k === "x" ? '<span class="x ex" data-tip="' + tp + '">考</span>' : '<a class="s' + have(k) + '" href="#/course/week" data-tip="' + tp + '" aria-label="' + tp + '">' + have(k) + "</a>") + "</td>"; }).join("") + "</tr>"; }).join("") + '</tbody></table></div><p class="muted" style="margin:10px 0 0">格子裡的數字是那一週收到幾樣，滿分 4：錄音、逐字稿、教材、筆記。</p></div>';
    var todo = CT.term === "115-1" ? [["企業電腦網路 第 15 週", "缺教材、筆記。逐字稿還在轉錄", "#6a4ce2"], ["電腦網路安全 第 14 週", "缺筆記。蒸餾排在今晚", "#6a4ce2"], ["管理資訊系統 第 14 週", "四樣都沒有。這週有上課嗎？", "#B3261E"]] : CT.term === "114-2" ? [["專案管理", "整學期沒有一週是齊的", "#B3261E"], ["統計學 第 11 週", "只有教材", "#257de0"]] : [["研究方法", "大多只有教材，錄音只有 4 堂", "#B3261E"]];
    return '<div class="a-head" style="flex-wrap:wrap"><h1>' + CT.term + " 學期</h1><span class=\"sp\"></span>" + sel + '</div><div class="stats"><div class="stat"><div class="k">課程</div><div class="v">' + t.rows.length + ' <small>門</small></div></div><div class="stat"><div class="k">資料完整度</div><div class="v">' + Math.round(done / tot * 100) + '<small>%</small></div><div class="bar" style="margin:8px 0 0"><i style="width:' + done / tot * 100 + '%"></i></div></div><div class="stat"><div class="k">有錄音的堂數</div><div class="v">' + rec + ' <small>堂</small></div></div><div class="stat"><div class="k">還缺</div><div class="v warn">' + (tot - done) + " <small>份</small></div></div></div>" +
      main + '<div class="two" style="margin-top:14px"><div class="card"><h2>先補這幾週</h2><ul class="miss">' + todo.map(function (m) { return '<li><i style="width:10px;height:10px;border-radius:3px;flex:none;background:' + m[2] + '"></i><div class="g"><b>' + m[0] + '</b><span class="muted">' + m[1] + '</span></div><a class="btn sm" href="#/course/upload">補上</a></li>'; }).join("") + '</ul></div><div class="card"><h2>加入自己的筆記</h2><p class="muted" style="margin:0 0 12px">手寫照片、PDF、錄音、文字都可以。系統會先猜是哪門課第幾週，你確認就好。</p><a class="btn primary" href="#/course/upload">' + icon("upload") + "上傳筆記</a></div></div>";
  }
  function courseScene() {
    var t = TERMS[CT.term], B = [], L = [], n = t.rows.length, slim = innerWidth < 620, from = slim ? Math.max(0, t.now - 8) : 0, to = slim ? from + 8 : 18, gz = slim ? 2.6 : 2.1;
    t.rows.forEach(function (r, c) {
      var z = (n - 1 - c) * gz;
      r[1].split("").forEach(function (k, i) {
        var tip = cellTip(r[0], i + 1, k), g = c + "-" + i, x = (i - from) * 1.25, cur = i + 1 === t.now && CT.term === "115-1";
        if (i < from || i >= to) return;
        B.push({ x: x, y: 0, z: z, w: 1, h: 0, d: 1.2, flat: 1, c: k === "x" ? "#FBF0E2" : k === "." ? "#F3F5F8" : "#E6EBF0", line: k === "x" ? "#E3B77F" : "#D3DAE2", tip: tip, href: CK[k] && "#/course/week" });
        if (CK[k]) { var y = 0; CK[k].forEach(function (on, j) { if (!on) return; B.push({ x: x + .08, y: y, z: z + .12, w: .84, h: .52, d: .96, c: KD[j][1], g: g, tip: tip, href: "#/course/week" }); y += .56; }); }
        if (c === n - 1) L.push({ x: x + .5, z: z - .35, t: cur ? "本週" : String(i + 1), b: cur, dy: 12 });
      });
      L.push({ x: -.35, z: z + .5, t: r[0], b: 1, al: "right", dy: 4 });
    });
    startScene("cstage", { yaw: -.32, pitch: slim ? .78 : .62, boxes: B, labels: L, span: slim ? 10 : 23, pad: [118, 56, 26, 44], padS: [90, 60, 12, 44] });
  }
  function courseOne() {
    var r = TERMS["115-1"].rows[0], topic = { 11: "路由基本概念", 12: "子網路切割", 13: "距離向量路由", 14: "OSPF 與路由收斂", 15: "OSPF 多區域設計" };
    return '<div class="a-head" style="flex-wrap:wrap"><h1>企業電腦網路</h1><span class="muted">115-1，每週二 14:00 到 16:50</span><span class="sp"></span><button class="btn" data-note="線上版會打包這門課的全部資料。">' + icon("dl") + '整門課打包</button></div><div class="card"><table class="table"><thead><tr><th>週次</th><th>主題</th>' + KD.map(function (d) { return "<th>" + d[0] + "</th>"; }).join("") + "<th></th></tr></thead><tbody>" +
      [15, 14, 13, 12, 11].map(function (w) { var k = CK[r[1][w - 1]]; return "<tr><td>第 " + w + " 週</td><td>" + topic[w] + "</td>" + KD.map(function (d, i) { return '<td><span class="kd' + (k[i] ? "" : " off") + '" style="--k:' + d[1] + '"><i></i>' + (k[i] ? ["2 小時 " + (38 + w % 5) + " 分", w === 15 ? "轉錄中" : "可閱讀", "1 份", "已定稿"][i] : "還沒有") + "</span></td>"; }).join("") + '<td style="text-align:right"><a class="btn sm" href="#/course/week">開啟</a></td></tr>'; }).join("") + "</tbody></table></div>";
  }
  // 單週：錄音、逐字稿、教材、筆記依時間對齊
  var WK = { t: 1868, play: false }, WT = null, WLEN = 9660;
  var TXT = [[754, "OSPF 是鏈路狀態協定。每台路由器手上都有整個區域的地圖，再自己用 Dijkstra 算最短路徑。"], [1868, "Hello 封包在乙太網路上預設每 10 秒送一次，40 秒沒收到，就當這個鄰居不見了。"], [3500, "一個乙太網段上會選出 DR 和 BDR。其他路由器只跟這兩台建立完整的鄰接關係，交換量才不會爆掉。"], [5085, "區域 0 是骨幹，其他區域都要接到它。這題考試會考，畫圖題。"], [6730, "Cost 是參考頻寬除以介面頻寬。預設參考頻寬是 100 Mbps，所以 100M 和 1G 算出來都是 1，記得要改。"], [7530, "剛剛說的失聯時間，抓 30 秒左右就會斷。"], [8405, "作業四下週二交，用模擬器做三個區域，要附收斂前後的路由表。"]];
  var LANE = [["逐字稿", "#008f73", TXT.map(function (x) { return [x[0], 420, x[1]]; })], ["教材", "#c98500", [[120, 1500, "w14.pdf 第 1 到 11 頁"], [1700, 1500, "w14.pdf 第 12 到 20 頁"], [3400, 1500, "w14.pdf 第 21 到 29 頁"], [5000, 1500, "w14.pdf 第 30 到 38 頁"], [6600, 1700, "w14.pdf 第 39 到 46 頁"]]], ["我的筆記", "#6a4ce2", [[3590, 130, "手機拍的板書：DR 與 BDR"], [5130, 130, "手寫：三個區域的圖"], [8420, 130, "文字：作業四的要求"]]]];
  function nowLine(t) { var i = 0; TXT.forEach(function (x, k) { if (x[0] <= t) i = k; }); return i; }
  function boardSvg() { return '<svg class="photo" viewBox="0 0 300 170" role="img" aria-label="手寫筆記：區域 1 與區域 2 都接到骨幹區域 0"><g fill="none" stroke="#33415C" stroke-width="2"><ellipse cx="150" cy="74" rx="42" ry="28"/><ellipse cx="56" cy="128" rx="36" ry="24"/><ellipse cx="244" cy="128" rx="36" ry="24"/><path d="M84 112l32-19M216 112l-32-19"/></g><g fill="#33415C" font-size="15" font-family="inherit" text-anchor="middle"><text x="150" y="79">區域 0</text><text x="56" y="133">區域 1</text><text x="244" y="133">區域 2</text></g><text x="150" y="30" fill="#B3261E" font-size="14" text-anchor="middle">骨幹！考試會畫圖</text><path d="M96 37h108" stroke="#B3261E" stroke-width="2"/></svg>'; }
  function slideAt(t) { var r = LANE[1][2][0]; LANE[1][2].forEach(function (s) { if (s[0] <= t) r = s; }); return r[2]; }
  function courseWeek() {
    var i = nowLine(WK.t), pc = function (v) { return v / WLEN * 100 + "%"; };
    return '<div class="a-head" style="flex-wrap:wrap"><h1>企業電腦網路 第 14 週</h1><span class="muted">2026/12/08，OSPF 與路由收斂</span><span class="sp"></span><a class="btn" href="#/course/upload">' + icon("upload") + '加入筆記</a><a class="btn primary" href="#/note/week">' + icon("sparkle") + '看蒸餾筆記</a></div>' +
      '<div class="card"><div class="player"><button class="pb" data-act="play" aria-label="播放或暫停" id="pb">' + icon(WK.play ? "pause" : "play") + '</button><div class="tm" style="white-space:nowrap"><span id="wk-t">' + hms(WK.t) + '</span> <small class="muted">/ ' + hms(WLEN) + '</small></div><p id="wk-now" style="margin:0;flex:1 1 220px;min-width:0">' + TXT[i][1] + '</p></div><div class="wk-tl">' +
      LANE.map(function (l) { return '<div class="ln"><span>' + l[0] + '</span><div class="tr" style="--k:' + l[1] + '">' + l[2].map(function (s) { return '<button style="left:' + pc(s[0]) + ";width:" + pc(s[1]) + '" data-seek="' + s[0] + '" data-tip="' + hms(s[0]) + " " + s[2] + '" aria-label="跳到 ' + hms(s[0]) + "，" + s[2] + '"></button>'; }).join("") + "</div></div>"; }).join("") +
      '<div class="wk-ax"><span>0:00</span><span>0:40</span><span>1:20</span><span>2:00</span><span>2:41</span></div><div style="position:absolute;left:84px;right:0;top:4px;bottom:24px;pointer-events:none"><div class="hd" id="wk-hd" style="bottom:0;left:' + pc(WK.t) + '"></div></div></div></div>' +
      '<div class="two" style="margin-top:14px"><div class="card"><div class="row2" style="margin-bottom:10px"><h2 style="margin:0">逐字稿</h2><span class="sp"></span><a class="btn sm" href="#/vox/records">' + icon("dl") + '下載</a></div><div class="trs" id="wk-tr">' + TXT.map(function (x, k) { return '<button data-seek="' + x[0] + '" class="' + (k === i ? "on" : "") + '"><time>' + hms(x[0]) + "</time><span>" + x[1] + "</span></button>"; }).join("") + '</div></div><div class="col"><div class="card"><h2>這一段的教材</h2><p style="margin:0 0 10px" id="wk-sl">' + slideAt(WK.t) + '</p><button class="btn sm" data-note="線上版會開啟講義到那一頁。">' + icon("doc") + '打開講義</button></div><div class="card"><h2>我的筆記</h2>' + boardSvg() + '<p class="muted" style="margin:8px 0 0">上課時拍的，對到「區域 0 是骨幹」<button class="ref" style="margin-left:6px" data-seek="5085">1:24:45</button></p></div></div></div>';
  }
  function seek(t) {
    WK.t = t; if (!$("wk-t")) return; var i = nowLine(t);
    $("wk-t").textContent = hms(t); $("wk-hd").style.left = t / WLEN * 100 + "%"; $("wk-now").textContent = TXT[i][1]; $("wk-sl").textContent = slideAt(t);
    Array.prototype.forEach.call($("wk-tr").children, function (b, k) { b.classList.toggle("on", k === i); });
  }
  function play(on) { clearInterval(WT); WK.play = on; if ($("pb")) $("pb").innerHTML = icon(on ? "pause" : "play"); if (on) WT = setInterval(function () { if (!$("wk-t") || WK.t >= WLEN) return play(false); seek(Math.min(WLEN, WK.t + 1)); }, 1000); }
  var UPF = [["IMG_2041.jpg", "img", "#6a4ce2", "照片，3.1 MB", "企業電腦網路 第 14 週", "拍攝時間在上課時段內", "ok", "已歸位"], ["OSPF整理.pdf", "doc", "#c98500", "PDF，1.8 MB", "企業電腦網路 第 14 週", "內文提到 OSPF、區域 0", "dev", "請確認"], ["課後討論.m4a", "mic", "#257de0", "錄音，24 MB", "電腦網路安全 第 14 週", "錄音時間接近 12/11 下課", "dev", "請確認"], ["隨手記.md", "pencil", "#008f73", "文字，2 KB", "", "猜不出來，請選一門課", "bad", "要你選"]];
  function courseUpload() {
    var opt = ["企業電腦網路 第 14 週", "企業電腦網路 第 15 週", "電腦網路安全 第 14 週", "管理資訊系統 第 13 週"];
    return '<div class="a-head"><h1>上傳筆記</h1></div><div class="two"><div class="col"><div class="drop" style="padding:34px 20px"><p style="margin:0 0 12px;font-size:17px;color:var(--ink)">把檔案拖進來，可以一次很多個</p><button class="btn primary" data-note="複製版不會上傳檔案。">' + icon("upload") + '選擇檔案</button> <button class="btn" data-note="手機上會直接打開相機。">' + icon("img") + '拍照</button><p class="muted" style="margin:12px 0 0">照片、PDF、錄音、Markdown、文字檔。每個最大 200 MB。</p></div><div class="card"><h2>這次加入的 4 個檔案</h2>' +
      UPF.map(function (f, i) { return '<div class="fl"><span class="ty" style="--k:' + f[2] + '">' + icon(f[1]) + "</span><div><b>" + f[0] + '</b><span class="muted">' + f[3] + '</span></div><div style="width:100%"><select class="sel sm" style="width:100%" aria-label="' + f[0] + ' 放到哪一週" data-upsel="' + i + '"><option value="">選課程與週次</option>' + opt.map(function (o) { return "<option" + (o === f[4] ? " selected" : "") + ">" + o + "</option>"; }).join("") + '</select><small class="muted">' + f[5] + '</small></div><span id="up-st' + i + '"><span class="pill ' + f[6] + '">' + f[7] + '</span></span><button class="btn sm" data-upok="' + i + '"' + (f[6] === "ok" ? " disabled" : "") + ">確認</button></div>"; }).join("") +
      '</div></div><div class="col"><div class="card"><h2>放進去之後</h2><ul class="miss"><li>' + icon("img") + '<div class="g"><b>照片與掃描檔</b><span class="muted">轉成文字，之後搜尋得到</span></div></li><li>' + icon("mic") + '<div class="g"><b>錄音</b><span class="muted">交給 VoxLink 轉成逐字稿</span></div></li><li>' + icon("sparkle") + '<div class="g"><b>蒸餾筆記</b><span class="muted">今晚把新內容合併進那一週</span></div></li></ul></div><div class="card"><h2>誰看得到</h2><p style="margin:0;color:var(--ink-2)">只有你。照片裡的拍攝地點會先刪掉，檔案不會離開實驗室。</p></div></div></div>';
  }
  var SQ = "區域 0";
  var SR = [["企業電腦網路 第 14 週", "逐字稿 1:24:45", "#008f73", "區域 0 是骨幹，其他區域都要接到它。這題考試會考，畫圖題。"], ["企業電腦網路 第 14 週", "我的筆記", "#6a4ce2", "手寫：骨幹！考試會畫圖。區域 1、區域 2 都接到區域 0。"], ["企業電腦網路 第 14 週", "講義第 31 頁", "#c98500", "OSPF 所有非骨幹區域必須直接或透過虛擬連結連到區域 0。"], ["企業電腦網路 第 15 週", "講義第 4 頁", "#c98500", "OSPF 多區域設計：區域 0 內不放使用者網段。"], ["資料庫系統 第 7 週", "逐字稿 0:48:10", "#008f73", "鎖住一整個區域會讓後面的交易都在等。"]];
  function searchBody() { var q = SQ.trim(), r = SR.filter(function (x) { return q && (x[0] + x[3]).toLowerCase().indexOf(q.toLowerCase()) >= 0; }); return '<p class="muted" style="margin:0 0 12px">' + (q ? "跨 3 個學期找到 " + r.length + " 處" : "輸入關鍵字，逐字稿、講義、筆記一起找") + "</p>" + (r.length ? r.map(function (x) { return '<a class="hitx" href="#/course/week"><span class="row2"><b>' + x[0] + '</b><span class="kd" style="--k:' + x[2] + '"><i></i>' + x[1] + "</span></span><p>" + esc(x[3]).split(esc(q)).join("<mark>" + esc(q) + "</mark>") + "</p></a>"; }).join("") : q ? '<div class="empty">沒有找到「' + esc(q) + "」。試試「OSPF」、「考試」或「區域」。</div>" : ""); }
  function courseSearch() { return '<div class="a-head"><h1>老師哪一週講過這個？</h1></div><div class="card"><input class="inp" id="sq" style="height:50px;font-size:18px" type="search" value="' + esc(SQ) + '" aria-label="搜尋所有課程"><div id="sr" style="margin-top:16px" aria-live="polite">' + searchBody() + "</div></div>"; }
  function coursePage(sub) {
    crumbs([["首頁", "#/"], ["學習", "#/LEARNING"], ["歷年課程", ""]]);
    return sysHead("歷年課程", "book", "#/course", CTABS, sub === "c" ? "home" : sub || "home", ["回學習分類", "#/LEARNING"]) + (sub === "c" ? courseOne() : sub === "week" ? courseWeek() : sub === "upload" ? courseUpload() : sub === "search" ? courseSearch() : courseHome());
  }

  // ── 知識蒸餾 ───────────────────────────────────────────────
  var NTABS = [["home", "總覽"], ["week", "單週筆記"], ["progress", "蒸餾進度"], ["map", "知識圖"], ["settings", "設定"]];
  var PTS = [[0, "OSPF 的每台路由器都有整個區域的地圖，各自用 Dijkstra 算最短路徑。", ""], [1, "乙太網路上 Hello 預設每 10 秒一次，40 秒沒收到就判定鄰居失聯。", "講者前後說法不同：2:05:30 說約 30 秒。講義第 12 頁寫 40 秒。"], [2, "同一個乙太網段會選出 DR 與 BDR，其他路由器只跟它們建立完整鄰接，減少交換量。", ""], [3, "區域 0 是骨幹，其他區域都要接到它。", ""], [4, "Cost 是參考頻寬除以介面頻寬。預設參考頻寬 100 Mbps，所以 100M 和 1G 都是 1，需要調高。", ""]], NP = { on: 1, edit: {} };
  function noteHome() {
    var r = [["企業電腦網路 第 14 週", "OSPF 與路由收斂", 5, "dev", "等你看過", "1 處要確認"], ["電腦網路安全 第 13 週", "公開金鑰基礎建設", 9, "ok", "已定稿", "你改過 2 條"], ["企業電腦網路 第 13 週", "距離向量路由", 7, "ok", "已定稿", ""], ["電腦網路安全 第 14 週", "TLS 交握", "", "", "今晚處理", "00:40 開始"], ["管理資訊系統 第 13 週", "ERP 導入案例", "", "", "今晚處理", "01:20 開始"]];
    return '<div class="a-head"><h1>這週的筆記</h1><span class="sp"></span><a class="btn primary" href="#/course/upload">' + icon("plus") + '加入來源</a></div><div class="grid g2"><a class="card" style="color:inherit;text-decoration:none;border-color:#B5DADD;background:var(--accent-soft)" href="#/note/week"><h2 style="margin:0 0 4px">有 1 份在等你看</h2><p style="margin:0;color:var(--ink-2)">企業電腦網路第 14 週，5 個重點，1 處說法不一致。大約 3 分鐘看完。</p></a><a class="card" style="color:inherit;text-decoration:none" href="#/note/progress"><h2 style="margin:0 0 4px">現在在做 1 份</h2><p style="margin:0;color:var(--ink-2)">企業電腦網路第 15 週，做到第 7 段，共 12 段。</p></a></div><div class="card" style="margin-top:14px"><table class="table"><thead><tr><th>課程</th><th>主題</th><th class="num">重點</th><th>狀態</th><th></th></tr></thead><tbody>' +
      r.map(function (x) { return '<tr><td><a href="#/note/week">' + x[0] + "</a></td><td>" + x[1] + '</td><td class="num">' + x[2] + '</td><td><span class="pill ' + x[3] + '">' + x[4] + '</span></td><td class="muted">' + x[5] + "</td></tr>"; }).join("") + "</tbody></table></div>" +
      '<div class="card"><h2>課堂上提到的期限</h2><ul class="miss"><li><span class="pill dev">12/15</span><div class="g"><b>企業電腦網路 作業四</b><span class="muted">三個區域的模擬，附收斂前後的路由表</span></div><button class="ref" data-goto="8405">第 14 週 2:20:05</button></li><li><span class="pill dev">12/22</span><div class="g"><b>企業電腦網路 期末考</b><span class="muted">區域 0 的畫圖題會考</span></div><button class="ref" data-goto="5085">第 14 週 1:24:45</button></li></ul></div>';
  }
  function notePts() {
    return PTS.map(function (p, i) { return '<div class="pt' + (i === NP.on ? " on" : "") + '"><p id="np-' + i + '"' + (NP.edit[i] ? ' contenteditable="true" role="textbox" aria-label="編輯重點" style="outline:2px solid var(--accent);outline-offset:4px;border-radius:4px"' : "") + ">" + esc(p[1]) + '</p><button class="ref' + (i === NP.on ? " on" : "") + '" data-pt="' + i + '" aria-label="看來源 ' + hms(TXT[p[0]][0]) + '">' + hms(TXT[p[0]][0]) + '</button><div class="mt">' + (p[2] ? '<span class="pill dev">要你確認</span><span style="color:#7A400A">' + p[2] + "</span>" : "") + '<button class="btn sm" data-edit="' + i + '">' + (NP.edit[i] ? "改好了" : "修改") + "</button>" + (NP.edit[i] === 0 ? "<span>你改過，重新蒸餾時會保留</span>" : "") + "</div></div>"; }).join("");
  }
  function noteSrc() { var p = PTS[NP.on], t = TXT[p[0]]; return '<h2>來源</h2><div class="player"><button class="pb" data-goto="' + t[0] + '" aria-label="到單週整合頁播放">' + icon("play") + '</button><div><div class="tm">' + hms(t[0]) + '</div><span class="muted">第 14 週錄音</span></div></div><p style="background:var(--surface-2);border-radius:8px;padding:12px 14px;margin:0;line-height:1.8">' + t[1] + "</p>" + (p[2] ? '<p style="background:var(--warn-soft);border-radius:8px;padding:12px 14px;margin:10px 0 0;line-height:1.8"><b>2:05:30</b><br>' + TXT[5][1] + '</p><div class="row2" style="margin-top:10px"><button class="btn sm primary" data-settle="1">以 40 秒為準</button><button class="btn sm" data-settle="1">兩種都留</button></div>' : ""); }
  function noteWeek() {
    return '<div class="a-head" style="flex-wrap:wrap"><h1>企業電腦網路 第 14 週</h1><span class="pill dev" id="np-st">等你看過</span><span class="sp"></span><select class="sel" style="width:auto;height:36px" aria-label="版本"><option>第 2 版，今天 01:12</option><option>第 1 版，12/09</option></select><button class="btn" data-note="線上版會下載 Markdown。">' + icon("dl") + '下載</button><button class="btn primary" data-act="np-done">看完了，定稿</button></div>' +
      '<div class="two"><div class="col"><div class="card"><p style="margin:0;font-size:17px;line-height:1.8">這堂課講 OSPF 怎麼讓每台路由器各自算出最短路徑，以及用 DR、區域 0 把交換量壓下來。考試會考區域圖，作業四要做三個區域。</p></div><div class="card"><h2>重點</h2><div id="np">' + notePts() + '</div></div><div class="card"><h2>作業與考試</h2><ul class="miss"><li><span class="pill dev">12/15</span><div class="g"><b>作業四：三個區域的模擬</b><span class="muted">附收斂前後的路由表</span></div><button class="ref" data-goto="8405">2:20:05</button></li><li><span class="pill bad">考試</span><div class="g"><b>區域 0 的畫圖題</b></div><button class="ref" data-goto="5085">1:24:45</button></li></ul></div></div><div class="col"><div class="card" id="np-src" aria-live="polite">' + noteSrc() + '</div><div class="card"><h2>用了哪些資料</h2><ul class="miss"><li><div class="g"><b>逐字稿 第 2 版</b><span class="muted">VoxLink，2 小時 41 分</span></div></li><li><div class="g"><b>w14.pdf</b><span class="muted">46 頁</span></div></li><li><div class="g"><b>手寫筆記 2 張</b><span class="muted">12/08 上傳</span></div></li></ul></div></div></div>';
  }
  function noteProgress() {
    var F = [["收件", "逐字稿、教材", "d"], ["切段", "切成 12 段", "d"], ["抽重點", "第 7 段，共 12 段", "n"], ["合併", "把重複的併成一條", ""], ["核對", "沒有來源的不寫進去", ""]], sg = "ddrdddn.....";
    return '<div class="a-head"><h1>企業電腦網路 第 15 週</h1><span class="pill ok">處理中</span></div><div class="card"><div class="flow">' + F.map(function (f) { return '<div class="' + f[2] + '"><b>' + f[0] + "</b>" + f[1] + "</div>"; }).join("") + '</div><div style="margin-top:22px"><div class="row2"><b>抽重點：12 段</b><span class="sp"></span><span class="muted">平均一段 38 秒，大約還要 3 分 48 秒</span></div><div class="segs" role="img" aria-label="12 段中完成 6 段，第 7 段處理中，第 3 段重做過一次">' + sg.split("").map(function (c, i) { return '<i class="' + (c === "." ? "" : c) + '" data-tip="第 ' + (i + 1) + " 段：" + ({ d: "完成", r: "重做一次後完成，第一次有一條對不到來源", n: "處理中", ".": "還沒輪到" })[c] + '">' + (i + 1) + "</i>"; }).join("") + '</div><div class="legend"><span><i style="background:var(--ok)"></i>完成</span><span><i style="background:var(--c4)"></i>重做過</span><span><i style="background:var(--accent)"></i>處理中</span><span><i style="background:#DDE2E8"></i>還沒輪到</span></div></div></div>' +
      '<div class="two" style="margin-top:14px"><div class="card"><h2>今晚的順序</h2><table class="table"><thead><tr><th>預計</th><th>課程</th><th>長度</th><th>要多久</th></tr></thead><tbody>' + [["00:40", "電腦網路安全 第 14 週", "2 小時 35 分", "約 9 分"], ["01:20", "管理資訊系統 第 13 週", "2 小時 50 分", "約 10 分"]].map(function (r) { return "<tr><td>" + r.join("</td><td>") + "</td></tr>"; }).join("") + '</tbody></table></div><div class="card"><h2>顯示卡忙的時候</h2><p style="margin:0;color:var(--ink-2)">有人在對話、生圖或上課保留時段，蒸餾會停下來等。之後從停下的那一段接著做，不會重來。</p></div></div>';
  }
  var KN = [["ospf", "OSPF", 0, 1.2, 0, 24, 1], ["area0", "區域 0", 4.2, 2.6, -2.4, 17], ["dr", "DR 與 BDR", -4, 2.8, -2.2, 17], ["hello", "Hello", -4.6, -.8, 2.2, 14], ["cost", "Cost", 3.8, -1.2, 3, 15], ["dijk", "Dijkstra", .4, 4.4, 2.2, 15], ["lsa", "LSA", .2, -1.6, -4.2, 15], ["conv", "路由收斂", -1.2, -3.2, 1.4, 19, 1], ["rip", "RIP", -6.2, -3.2, -1.4, 14], ["dv", "距離向量", -8.4, -1.4, 1.6, 17, 1], ["abr", "ABR", 7.6, 1, -1, 14], ["sum", "路由彙整", 8.4, -2.2, 1.6, 14], ["sub", "子網路切割", 5.2, -4, -2.2, 18, 1]];
  var KW = { ospf: 14, area0: 14, dr: 14, hello: 14, cost: 14, dijk: 14, lsa: 14, conv: 13, rip: 13, dv: 13, abr: 15, sum: 15, sub: 12 }, KC = { 12: "#c98500", 13: "#257de0", 14: "#0E7C86", 15: "#6a4ce2" };
  var KL = [["ospf", "area0"], ["ospf", "dr"], ["ospf", "hello"], ["ospf", "cost"], ["ospf", "dijk"], ["ospf", "lsa"], ["ospf", "conv"], ["conv", "rip"], ["conv", "dv"], ["rip", "dv"], ["area0", "abr"], ["abr", "sum"], ["sum", "sub"], ["area0", "lsa"], ["dr", "lsa"]];
  var KT = { ospf: "鏈路狀態路由協定。每台路由器有整個區域的地圖。", area0: "骨幹區域，其他區域都要接到它。考試會畫圖。", dr: "乙太網段上的代表路由器，減少交換量。", hello: "每 10 秒一次，40 秒沒收到就失聯。", cost: "參考頻寬除以介面頻寬。", dijk: "算最短路徑的方法。", lsa: "路由器互相交換的鏈路狀態資料。", conv: "網路變動後，所有路由器重新取得一致。", rip: "用跳數當距離，最多 15 跳。", dv: "只知道鄰居說的距離，收斂較慢。", abr: "連接骨幹與其他區域的路由器。", sum: "把多個網段合成一條公告。", sub: "把一個網段切成幾個小的。" }, KSEL = "ospf";
  function knName(id) { return KN.filter(function (k) { return k[0] === id; })[0][1]; }
  function knSide() { var rel = KL.filter(function (l) { return l.indexOf(KSEL) >= 0; }).map(function (l) { return l[0] === KSEL ? l[1] : l[0]; }); return "<h2>" + knName(KSEL) + '</h2><p style="margin:0 0 10px;color:var(--ink-2);line-height:1.8">' + KT[KSEL] + '</p><p class="muted" style="margin:0 0 6px">第 ' + KW[KSEL] + ' 週講過，相關的有：</p><div class="rel">' + rel.map(function (r) { return '<button class="btn sm" data-kn="' + r + '">' + knName(r) + "</button>"; }).join("") + '</div><a class="btn primary" style="margin-top:14px" href="#/note/week">看那一週的筆記</a>'; }
  function noteMap() { return '<div class="a-head"><h1>企業電腦網路：概念怎麼連在一起</h1></div><div class="two">' + stage("kstage", 540, [12, 13, 14, 15].map(function (w) { return '<span class="kd" style="--k:' + KC[w] + '"><i style="border-radius:50%"></i>第 ' + w + " 週</span>"; }).join(""), "概念關係立體圖，右側清單有相同內容", "拖曳可以轉，點一個概念看說明") + '<div class="col"><div class="card" id="kn-side" aria-live="polite">' + knSide() + '</div><div class="card"><h2>全部概念</h2><div class="rel">' + KN.map(function (k) { return '<button class="btn sm" data-kn="' + k[0] + '">' + k[1] + "</button>"; }).join("") + "</div></div></div></div>"; }
  function pickKn(id) { KSEL = id; if ($("kn-side")) $("kn-side").innerHTML = knSide(); if (SCENE) SCENE.set("sel", id); }
  function mapScene() { startScene("kstage", { yaw: .5, pitch: .42, free: 1, sel: KSEL, pick: pickKn, pad: [60, 70, 60, 54], padS: [34, 70, 34, 44], lines: KL, balls: KN.map(function (k) { return { id: k[0], t: k[1], x: k[2], y: k[3], z: k[4], r: k[5], big: k[6], c: KC[KW[k[0]]], tip: KT[k[0]] }; }) }); }
  function noteSettings() {
    var g = function (n, o, s) { return '<fieldset style="border:0;padding:0;margin:0 0 18px"><legend style="font-weight:600;padding:0;margin-bottom:8px">' + n + "</legend>" + o.map(function (x, i) { return '<label class="ck" style="margin-bottom:8px"><input type="radio" name="' + s + '"' + (i === 1 ? " checked" : "") + "><span>" + x[0] + '<br><small class="muted">' + x[1] + "</small></span></label>"; }).join("") + "</fieldset>"; };
    return '<div class="a-head"><h1>設定</h1></div><div class="grid g2"><div class="card">' + g("筆記長短", [["精簡", "約 300 字，只留考試與作業相關"], ["一頁", "600 到 900 字，建議"], ["完整", "約 1,500 字，保留例子"]], "len") + g("什麼時候做", [["只有我按才做", "不會自動處理"], ["每天半夜", "00:00 到 07:00，避開備份時間"], ["定稿後馬上排隊", "白天可能要等比較久"]], "when") + '</div><div class="card"><h2>固定規則</h2><ul class="miss"><li>' + icon("link") + '<div class="g"><b>沒有來源的句子不寫進筆記</b></div></li><li>' + icon("pencil") + '<div class="g"><b>你改過的段落不會被蓋掉</b></div></li><li>' + icon("retry") + '<div class="g"><b>逐字稿更新就重做</b><span class="muted">舊版留著，可以切回去看</span></div></li><li>' + icon("shield") + '<div class="g"><b>只用實驗室的模型</b><span class="muted">內容不會送到外面</span></div></li></ul></div></div>';
  }
  function notePage(sub) {
    crumbs([["首頁", "#/"], ["學習", "#/LEARNING"], ["知識蒸餾", ""]]);
    return sysHead("知識蒸餾", "sparkle", "#/note", NTABS, sub || "home", ["回學習分類", "#/LEARNING"]) + (sub === "week" ? noteWeek() : sub === "progress" ? noteProgress() : sub === "map" ? noteMap() : sub === "settings" ? noteSettings() : noteHome());
  }

  // ── 後台：成員與權限、工具箱 ────────────────────────────────
  function adminAccess() {
    var M = [["demo-admin", "示範管理者", "管理者", "EEClass", "剛剛", "ok", "使用中", 3], ["demo", "示範學生", "成員", "EEClass", "2 小時前", "ok", "使用中", 3], ["demo-ta", "示範助教", "成員", "EEClass", "昨天", "ok", "使用中", 1], ["demo-guest", "示範業師", "訪客", "受邀", "12/02", "ok", "使用中", 1], ["demo-old", "示範校友", "成員", "EEClass", "6/30", "", "停用", 0]];
    return adminShell("access", "成員與權限", '<button class="btn primary" data-note="線上版會產生一次性的邀請連結。">' + icon("plus") + "邀請成員</button>",
      '<div class="stats"><div class="stat"><div class="k">使用中的成員</div><div class="v">4</div></div><div class="stat"><div class="k">等你核准</div><div class="v warn" id="apv-n">2</div></div><div class="stat"><div class="k">有效金鑰</div><div class="v">8</div><div class="d">1 把 14 天內到期</div></div><div class="stat"><div class="k">EEClass 登入</div><div class="v ok">正常</div><div class="d">掛掉時自動改用地端名單</div></div></div>' +
      '<div class="card" style="border-color:#E3B77F"><h2>等你核准</h2><div id="apv">' + [["demo-new1", "示範新生甲", "EEClass 驗證成功，今天 10:12"], ["demo-new2", "示範新生乙", "EEClass 驗證成功，昨天 21:40"]].map(function (x) { return '<div class="dl-row" style="flex-wrap:wrap"><div class="grow"><b>' + x[1] + '</b><span class="muted">' + x[0] + "，" + x[2] + '</span></div><select class="sel sm" aria-label="角色"><option>成員</option><option>訪客</option></select><button class="btn sm primary" data-apv="1">核准</button><button class="btn sm" data-apv="0">拒絕</button></div>'; }).join("") + "</div></div>" +
      '<div class="card"><div class="row2" style="margin-bottom:8px"><h2 style="margin:0">地端白名單</h2><span class="muted">每次 EEClass 登入成功就自動更新</span></div><table class="table"><thead><tr><th>代號</th><th>姓名</th><th>角色</th><th>登入方式</th><th>上次登入</th><th class="num">金鑰</th><th>狀態</th><th></th></tr></thead><tbody>' + M.map(function (m) { return '<tr><td class="mono">' + m[0] + "</td><td>" + m[1] + "</td><td>" + m[2] + "</td><td>" + m[3] + "</td><td>" + m[4] + '</td><td class="num">' + m[7] + '</td><td><span class="pill ' + m[5] + '">' + m[6] + '</span></td><td style="text-align:right"><button class="btn sm" data-note="' + (m[5] ? "停用後，這個人的登入和全部金鑰立刻失效，保存的帳密一起刪除。" : "恢復後要重新登入，舊金鑰不會復活。") + '">' + (m[5] ? "停用" : "恢復") + "</button></td></tr>"; }).join("") + '</tbody></table><p class="muted" style="margin:12px 0 0">EEClass 帳號密碼全部加密保存，這裡看不到內容，也沒有匯出。</p></div>' +
      '<div class="grid g2" style="margin-top:14px"><div class="card"><h2>角色能做什麼</h2><table class="table"><thead><tr><th>能做</th><th>訪客</th><th>成員</th><th>管理者</th></tr></thead><tbody>' + [["讀公開專案", 1, 1, 1], ["讀自己的專案", 0, 1, 1], ["改檔案（每次先問）", 0, 1, 1], ["跑檢查指令（每次先問）", 0, 1, 1], ["連網、管理成員與工具", 0, 0, 1]].map(function (r) { return "<tr><td>" + r[0] + "</td>" + r.slice(1).map(function (v) { return "<td>" + (v ? '<span style="color:var(--ok)">可以</span>' : '<span class="muted">不行</span>') + "</td>"; }).join("") + "</tr>"; }).join("") + '</tbody></table></div><div class="card"><h2>最近的紀錄</h2><ul class="miss">' + [["10:12", "demo-new1 第一次用 EEClass 登入，等核准"], ["09:58", "demo 發了金鑰 omnis_demo_llm_opencode-nb"], ["06:10", "課程同步用了 demo 保存的 EEClass 帳密"], ["昨天 22:31", "demo-ta 從新的裝置登入"]].map(function (a) { return '<li><span class="muted" style="min-width:84px">' + a[0] + '</span><div class="g" style="overflow-wrap:anywhere">' + a[1] + "</div></li>"; }).join("") + "</ul></div></div>");
  }
  var TOOLS = [["MCP", "omnis", "查實驗室的應用、文件與排程", "已連線，5 個工具", 1], ["MCP", "eeclass-live", "讀自己的課程與公告", "連不上，每 30 秒再試", 1, 1], ["外掛", "zh-tw", "存檔前把簡體換成台灣用語", "運作中", 1], ["Skill", "omnis-notes", "把逐字稿整理成筆記", "輸入 /omnis-notes 使用", 1], ["Skill", "omnis-review", "檢查這次的變更", "輸入 /omnis-review 使用", 1]];
  function toolRows() { return TOOLS.map(function (t, i) { return '<div class="row"><span class="pill plain" style="min-width:56px;justify-content:center">' + t[0] + '</span><div style="flex:1;min-width:0"><b>' + t[1] + '</b><br><small style="color:' + (t[4] && t[5] ? "var(--danger)" : "var(--ink-3)") + '">' + t[2] + "。" + (t[4] ? t[3] : "已關閉") + '</small></div><button class="sw" role="switch" aria-checked="' + !!t[4] + '" aria-label="' + t[1] + '" data-sw="' + i + '"></button></div>'; }).join(""); }
  function ocToolsModal() { return '<div class="oc-modal"><div class="oc-dlg"><div class="dh">' + icon("wrench") + '<b style="color:var(--ink)">這個專案可以用的工具</b></div><div class="tbx">' + toolRows() + '</div><div class="df"><span class="muted" style="flex:1">工具不會改變你的權限，要寫檔或執行時仍然先問你。</span><a class="btn primary" href="#/llm/chat/ready">完成</a></div></div></div>'; }
  function adminTools() {
    return adminShell("tools", "工具箱", "", '<div class="stats"><div class="stat"><div class="k">MCP 連線</div><div class="v">1 <small>/ 2</small></div></div><div class="stat"><div class="k">Skills</div><div class="v">2</div></div><div class="stat"><div class="k">外掛</div><div class="v">1</div></div><div class="stat"><div class="k">寫錯沒載入的</div><div class="v ok">0</div></div></div><div class="alert w">' + icon("alert") + "<div><b>eeclass-live 連不上</b><br>其他工具不受影響。每 30 秒會自動再試，恢復後不用重開。</div></div>" + '<div class="card" style="padding:6px 4px"><div class="oc-dlg" style="width:100%;box-shadow:none;border-radius:0"><div class="tbx" style="max-height:none">' + toolRows() + '</div></div></div><p class="muted">這裡關掉，全部的人都不能用。個人要開關，在對話頁的「工具」。</p>');
  }

  // ── 路由 ───────────────────────────────────────────────

  // ── 3D 建模（LEARNING-08）─────────────────────────────────
  // 圖是 2026-12-24 在 Blender 5.3 試跑算出來的。驗收頁的數字是那次試跑量到的；其他頁的數字是示範。
  IC.cube = '<path d="M12 3 4 7.5v9L12 21l8-4.500v-9z"/><path d="M4 7.5 12 12l8-4.500M12 12v9"/>';
  var M3TABS = [["home", "總覽"], ["new", "新增人像"], ["job", "處理進度"], ["one", "單一模型"], ["check", "驗收並排"]], M3 = { kind: "all", view: "turn", at: 0, frames: 24, src: "few", use: "自動", body: "全身", live: "live", more: false }, M3IMG = (/\/source\//.test(location.pathname) ? "../../../" : "../../") + "docs/圖/";   // 設計檔在 designs/omnis-ui/，原始碼多一層
  var M3STEPS = ["補角度", "挑畫面", "相機位置", "去背", "錨點", "訓練", "裁切", "分段", "比分", "算圖", "疊圖", "成果頁"];   // 跟 專案/Modeling3D/run.py 的十二步同名、同順序
  function m3Frame(i) { return M3IMG + "3d/turn/turn_" + ("00" + i).slice(-3) + ".jpg"; }
  var M3LIST = [
    ["人像：示範（替身）", "寫實人像", "高斯潑濺", "3d/standin.jpg", 2, "還沒有真的人像，先用替身占位", "#/m3d/one", "dev", "等驗收"],
    ["人像周圍的場景", "寫實人像", "場景", "3d/scene.jpg", 1, "一句話產生：展示台、木桌、花瓶、書", "#/m3d/one", "ok", "已完成"],
    ["試跑模型", "寫實人像", "高斯潑濺", "3d/pair-2.jpg", 1, "一張玩具照片補成 28 個角度，訓練 2,000 步，確認整條流程接得起來", "#/m3d/check", "dev", "等驗收"],
    ["色板測試", "寫實人像", "高斯潑濺", "3d/patches.jpg", 1, "顏色已知的測試檔，拿來量 Blender 算得準不準", "#/m3d/check", "ok", "已完成"],
    ["OMNIS 系統架構場景", "OMNIS", "腳本產生", "架構/場景.jpg", 2, "伺服器、顯示卡、路由器的沙盤，改腳本就能重算", "#/m3d/one", "ok", "已完成"]
  ];
  function m3Home() {
    var kinds = ["all", "高斯潑濺", "場景", "腳本產生"], list = M3LIST.filter(function (m) { return M3.kind === "all" || m[2] === M3.kind; });
    var seg = '<div class="seg" role="group" aria-label="種類">' + kinds.map(function (k) { return '<button data-m3kind="' + k + '" aria-pressed="' + (k === M3.kind) + '">' + (k === "all" ? "全部" : k) + "</button>"; }).join("") + "</div>";
    return '<div class="a-head" style="flex-wrap:wrap"><h1>3D 建模</h1><span class="sp"></span>' + seg + '<a class="btn" href="#/m3d/home">' + icon("upload") + '上傳模型</a><a class="btn primary" href="#/m3d/new">' + icon("plus") + "新增人像</a></div>" +
      '<div class="stats"><div class="stat"><div class="k">專案</div><div class="v">2 <small>個</small></div></div><div class="stat"><div class="k">模型</div><div class="v">' + M3LIST.length + ' <small>個</small></div></div><div class="stat"><div class="k">版本</div><div class="v">7 <small>版</small></div></div><div class="stat"><div class="k">用掉空間</div><div class="v">1.8 <small>GB</small></div><div class="d">照片和影片佔 1.5 GB</div></div></div>' +
      '<div class="card"><h2>正在處理</h2><ul class="miss"><li><div class="g"><b>人像：示範 第 3 版</b><span class="muted">訓練到第 12,400 步，共 30,000 步。正在借用顯卡</span><div class="steps" style="margin-top:8px">' + M3STEPS.map(function (s, i) { return '<span class="' + (i < 5 ? "done" : i === 5 ? "now" : "") + '">' + s + "</span>"; }).join("") + '</div><div class="bar" style="margin:10px 0 0"><i style="width:41%"></i></div></div><a class="btn sm" href="#/m3d/job">看進度</a></li></ul></div>' +
      '<div class="m3-grid" style="margin-top:14px">' + list.map(function (m) {
        return '<a class="m3-card" href="' + m[6] + '"><img src="' + M3IMG + m[3] + '" alt="' + esc(m[0]) + ' 的預覽圖" loading="lazy"><div class="b"><b>' + esc(m[0]) + '</b><span class="muted">' + esc(m[5]) + '</span><div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:4px"><span class="pill plain">' + m[1] + '</span><span class="pill plain">' + m[2] + '</span><span class="pill plain">' + m[4] + ' 版</span><span class="pill ' + m[7] + '">' + m[8] + "</span></div></div></a>";
      }).join("") + (M3.kind === "all" ? '<a class="m3-card new" href="#/m3d/new">' + icon("plus") + "<b>新增人像</b><span class=\"muted\" style=\"text-align:center;padding:0 18px\">一張照片、幾張照片、繞著人拍的照片或影片都可以。會先檢查，再排隊借顯卡</span></a>" : "") + "</div>";
  }
  // 新增人像。來源是哪一種由放進來的檔案決定，也可以自己指定；這裡用網址換四批示範檔案（#/m3d/new、/one、/orbit、/video）
  var M3SRC = {
    few: { head: "這次放進來的 3 張照片", kind: "照片", n: 3, size: "4032 × 3024", files: [["正面.jpg", 0], ["側面.jpg", 6], ["背面.jpg", 12]], says: "3 張照片，不到 20 張，所以當成「照片」：先補出一圈畫面，再重建。" },
    one: { head: "這次放進來的 1 張照片", kind: "照片", n: 1, size: "4032 × 3024", files: [["正面.jpg", 0]], says: "1 張照片，所以當成「照片」：先補出一圈畫面，再重建。" },
    orbit: { head: "這次放進來的 64 張照片", kind: "繞拍", n: 64, rest: 57, size: "4032 × 3024", files: [0, 3, 6, 9, 12, 15, 18].map(function (f, k) { return ["IMG_" + (2101 + k * 9) + ".jpg", f]; }), says: "64 張照片，有 20 張以上，所以當成「繞拍」：直接從畫面重建，不用補角度。" },
    video: { head: "這次放進來的 1 支影片", kind: "影片", n: 1, size: "3840 × 2160，1 分 12 秒", files: [["繞一圈.mp4", 0]], says: "一支影片，當成「繞拍」：先挑出最清楚的畫面，再重建。" }
  };
  function m3Flow(kind, body, n) {   // 每一步會做什麼；第二格空的就是這次不用，第三格寫原因
    var photo = kind === "照片", full = body === "全身";
    return [
      ["補角度", photo ? "請生成工具從 " + n + " 張照片補出 48 張環繞畫面。借顯卡約 14 GB" : "", "來源本身就繞了一圈"],
      ["挑畫面", kind === "影片" ? "從影片挑出最清楚的 " + (full ? 240 : 120) + " 張" : photo ? "補出來的畫面全部照用" : "拿掉晃到和失焦的"],
      ["相機位置", photo ? "用生成工具給的相機，檢查繞一圈有沒有缺口" : "算出每一張是從哪裡拍的，檢查繞一圈有沒有缺口"],
      ["去背", "只留下人。借顯卡約 6 GB"],
      ["錨點", photo ? "每張真照片對到同一個取景的那一格，當成份量最重的畫面" : "", "沒有另外給真照片"],
      ["訓練", "從最高解析度開始，顯存不夠就自己降一級。借顯卡約 14 GB，55 分鐘一輪"],
      ["裁切", "把背景和地板的點拿掉"],
      ["分段", full ? "頭、胸肩、腰腹、大腿、小腿和腳：近拍夠的那幾段各訓練一個細節模型" : "", "只做半身"],
      ["比分", "留著沒拿去訓練的畫面，跟模型算的比相似度"],
      ["算圖", "特寫一張；" + (full ? "全身、上半身、臉" : "半身、臉") + "各轉一圈"],
      ["疊圖", photo ? "模型從拍照的那台相機再算一次，疊回 " + n + " 張真照片量誤差" : "繞一圈平均挑 8 張，模型從同一台相機再算一次，疊回去量誤差"],
      ["成果頁", "一頁看完：拖著轉 360 度、特寫、疊圖"]
    ];
  }
  function m3New() {
    var s = M3SRC[M3.src], video = s.kind === "影片", full = M3.body === "全身";
    var kind = M3.use === "自動" || video ? s.kind : M3.use, photo = kind === "照片";
    var bad = video && M3.use === "照片" ? "影片不能直接當成照片用。要用其中幾格，先存成圖片再放進來。" : "";
    var warn = bad ? "" : !photo && s.kind === "照片" ? (s.n < 2 ? "一張照片算不出相機位置，這樣跑會停在第 3 步。" : "直接重建時，相鄰兩張要拍到同一塊地方，才算得出相機位置。只有 " + s.n + " 張多半算不出來。")
      : photo && s.kind === "繞拍" ? s.n + " 張都交給生成工具當參考，每一張都當成份量最重的畫面。適合不同角度的生活照；繞著同一個姿勢拍的，用「繞拍」比較準。" : "";
    var says = M3.use === "自動" ? s.says : bad ? "" : photo ? "照你指定的當成「照片」：先補出一圈畫面，再重建。" : video ? s.says : "照你指定的當成「繞拍」：直接從畫面重建，不補角度。";
    var seg = function (attr, vals, cur, label) { return '<div class="seg" role="group" aria-label="' + label + '">' + vals.map(function (v) { return '<button data-' + attr + '="' + v[0] + '" aria-pressed="' + (v[0] === cur) + '">' + v[1] + "</button>"; }).join("") + "</div>"; };
    var fld = function (label, ctl, hint, tag) { tag = tag || "label"; return "<" + tag + ' class="fld"><span>' + label + "</span>" + ctl + (hint ? '<small class="muted">' + hint + "</small>" : "") + "</" + tag + ">"; };
    var inp = function (v, ph) { return '<input class="inp" value="' + v + '"' + (ph ? ' placeholder="' + ph + '"' : "") + ">"; };
    var sel = function (opts) { return '<select class="sel">' + opts.map(function (o) { return "<option>" + o + "</option>"; }).join("") + "</select>"; };
    var ck = function (label, on, hint) { return '<label class="ck"><input type="checkbox"' + (on ? " checked" : "") + "><span>" + label + (hint ? '<small class="muted" style="display:block">' + hint + "</small>" : "") + "</span></label>"; };
    var files = s.files.map(function (f) { return '<figure class="m3-file"><img src="' + m3Frame(f[1]) + '" alt="' + esc(f[0]) + ' 的縮圖" loading="lazy"><figcaption><b>' + esc(f[0]) + '</b><span class="muted">' + s.size + "</span></figcaption></figure>"; }).join("") + (s.rest ? '<div class="m3-file rest">還有 ' + s.rest + " 張</div>" : "");
    var flow = m3Flow(kind, M3.body, s.n).map(function (r) { return r[1] ? "<li><b>" + r[0] + '</b><span class="muted">' + r[1] + "</span></li>" : '<li class="skip"><b>' + r[0] + '</b><span class="muted">這次不用：' + r[2] + "</span></li>"; }).join("");
    var tips = [["同一天、同一套衣服、同一種光", "不同場合的照片，臉還能用，身體和衣服會對不起來"], ["站遠一點，用 2 倍或 3 倍鏡頭", "貼近拍，離鏡頭近的地方會被放大"], ["給原檔，不要美顏和濾鏡", "眉毛和毛孔看不看得到，由特寫的解析度決定"], ["手要露出來", "照片裡看得到的指甲，模型才會有"]];
    var adv = '<details class="card m3-more" id="m3more"' + (M3.more ? " open" : "") + '><summary><b>進階設定</b> <span class="muted">訓練、' + (photo ? "補角度、" : "") + "算圖、卡住時找誰。不動就用預設值</span></summary>" +
      '<h3>訓練</h3><div class="grid g3">' + fld("解析度上限", sel(["自動：裝不下自己降", "3840", "2880", "2160", "1920", "1440", "1080"])) + fld("訓練幾步", inp("30000")) + fld("點數上限", sel(["自動：照解析度", "600 萬", "500 萬", "400 萬", "300 萬", "200 萬", "100 萬"])) +
      (photo ? fld("真照片學幾份", inp("7"), "另外多放 1 份留著比分") : "") + (kind === "影片" ? fld("影片挑幾張畫面", inp("", "自動：全身 240、半身 120")) : "") + (full ? fld("各段細節模型訓練幾步", inp("", "自動：主模型的一半")) : "") + "</div>" +
      '<div class="grid g2">' + (full ? ck("全身另外訓練各段的細節模型", true, "關掉就只做一個模型，近看比較糊") : "") + ck("照片是用不同鏡頭或倍率拍的", false, "例如有些用 1 倍、有些用 3 倍") + "</div>" +
      (photo ? '<h3>補角度</h3><div class="grid g3">' + fld("生成工具", sel(["用裝好的那一個", "指定檔案"])) + fld("補幾張環繞畫面", inp("48")) + fld("最多做幾分鐘", inp("55"), "借顯卡一輪最多 55 分鐘") + fld("借多少顯存（MiB）", inp("14000"), "估的，要看實際用哪個生成模型") + "</div>" : "") +
      '<h3>算圖與驗收</h3><div class="grid g3">' + fld("Blender", seg("m3live", [["live", "開著視窗"], ["bg", "不開視窗"]], M3.live, "Blender 開不開視窗"), "開著視窗看得到模型被擺出來；排程用不開視窗", "div") + fld("算法", sel(["EEVEE", "Cycles"])) + fld("每張取樣幾次", inp("128"), "越多越乾淨、越慢") +
      fld("360 度轉盤每圈幾張", sel(["72", "24", "48", "120"]), "越多轉起來越順") + fld("轉盤圖寬（像素）", inp("1200")) + fld("特寫寬（像素）", inp("1600")) + (photo ? "" : fld("拿幾張來疊圖驗收", inp("8"), "繞一圈平均挑")) + fld("疊圖時算圖的長邊上限（像素）", inp("1600")) + "</div>" +
      '<div class="grid g2">' + ck("做完後模型留在 Blender 視窗裡", false, "可以自己轉著看。會一直佔著顯存，別人要用顯卡前要關掉") + ck("疊圖沒有全部過關就算失敗", false, "排程要靠結束碼判斷成不成功時打開") + "</div>" +
      '<h3>卡住的時候</h3><div class="grid g3">' + fld("找誰處理", sel(["只寫交接單", "地端模型從固定選單挑一個動作", "Claude Code 照交接單改程式、重跑"])) + fld("給 Claude Code 看什麼", sel(["交接單，加上沒過那幾張的差異圖", "只有交接單（裡面只有數字）", "整個成果資料夾"])) + fld("最多找幾次", inp("2")) +
      fld("Claude Code 用哪個模型", inp("", "不填就用它的預設")) + fld("Claude Code 最多做幾分鐘", inp("60")) + fld("顯卡被佔用時最多等幾秒", inp("900")) + "</div>" + '<div class="grid g2">' + ck("拍攝檢查沒過也跑下去", false, "") + "</div></details>";
    return '<div class="a-head" style="flex-wrap:wrap"><h1>新增人像</h1><span class="sp"></span><a class="btn" href="#/m3d/home">取消</a>' + (bad ? '<button class="btn primary" disabled>開始</button>' : '<a class="btn primary" href="#/m3d/job">開始</a>') + "</div>" +
      '<div class="two"><div class="col m3-form"><div class="drop">' + icon("upload") + '<p style="margin:8px 0 10px"><b>把照片或影片拖進來</b>，可以一次很多張</p><div class="row2" style="justify-content:center"><button class="btn primary" data-note="示範畫面。上方可以換成一張照片、幾張照片、繞拍照片、影片四種情況。">' + icon("upload") + '選擇檔案</button><button class="btn" data-note="示範畫面。手機上會直接開相機。">' + icon("img") + '拍照</button></div><p class="muted" style="margin:10px 0 0">一張照片、幾張照片、繞著人拍的照片，或一支影片。檔案和資料夾可以混著放。</p></div>' +
      '<div class="card"><h2>' + s.head + '</h2><div class="m3-files">' + files + '</div><div class="row2" style="margin-top:14px"><b>怎麼用這些</b>' + seg("m3use", [["自動", "自動"], ["照片", "當成照片"], ["繞拍", "當成繞拍"]], M3.use, "怎麼用這些") + "</div>" + (says ? '<p class="muted" style="margin:8px 0 0">' + says + "</p>" : "") + (bad ? '<p class="note warn" style="margin:10px 0 0">' + bad + "</p>" : "") + (warn ? '<p class="note warn" style="margin:10px 0 0">' + warn + "</p>" : "") + (photo && s.n === 1 && !warn ? '<p class="note" style="margin:10px 0 0">一張照片只量得到這一面。多給一張側面和一張背面，那兩面也對得到照片。</p>' : "") + "</div>" +
      '<div class="card"><h2>要做成什麼</h2><div class="grid g2">' + fld("名稱", inp("人像：示範")) + fld("範圍", seg("m3body", [["全身", "全身"], ["半身", "半身"]], M3.body, "範圍"), full ? "頭到腳。另外算上半身和臉的近看" : "頭到肩膀", "div") + fld(full ? "身高（公尺）" : "拍到的範圍多高（公尺）", inp(full ? "1.67" : "0.6"), full ? "要填才準。沒填先用 1.65" : "沒填用 0.6") + "</div></div>" + adv +
      (photo ? '<div class="card"><h2>照片怎麼拍最有用</h2><div class="grid g2 m3-tips">' + tips.map(function (t) { return "<div><b>" + t[0] + '</b><span class="muted">' + t[1] + "</span></div>"; }).join("") + "</div></div>" : "") +
      '<div class="row2"><span class="sp"></span><a class="btn" href="#/m3d/home">取消</a>' + (bad ? '<button class="btn primary" disabled>開始</button>' : '<a class="btn primary" href="#/m3d/job">開始</a>') + "</div></div>" +
      '<div class="col"><div class="card"><h2>會這樣跑</h2><ol class="m3-flow">' + flow + '</ol><p class="muted" style="margin:10px 0 0">每一步要多久，顯卡主機還沒量過。</p></div>' +
      '<div class="card"><h2>誰看得到</h2><p class="muted" style="margin:0">只有你。照片、影片和模型只放在實驗室主機，不會進公開的程式庫。</p></div></div></div>';
  }
  // 處理進度：十二步做到哪、顯卡借到沒、沒過時接下來怎麼辦。時間和顯存都是示範
  function m3Job(over) {
    var rows = [["done", "3 張照片補出 48 張環繞畫面", "6:12"], ["done", "48 張全部照用", "0:02"], ["done", "48 張都有相機位置，繞一圈最大的缺口 8°", "0:03"], ["done", "48 張畫面和 3 張真照片都去好了", "1:10"], ["done", "3 張真照片都對到同一個取景的那一格", "0:06"]].concat(over
      ? [["done", "30,000 步，解析度 2880", "46:05"], ["done", "留下 212 萬個點", "0:09"], ["done", "頭、胸肩、腰腹做了細節模型。大腿、小腿和腳近拍不夠，沒做", "31:20"], ["done", "平均 31.2 dB，最差的一張 27.9 dB", "0:20"], ["done", "特寫 1 張；全身、上半身、臉各 72 張", "9:40"], ["fail", "3 張真照片過了 2 張。側面那張的顏色一般差 4.1 階，門檻是 3.0", "1:05"], ["done", "寫好了", "0:01"]]
      : [["now", "第 12,400 步，共 30,000 步。解析度 2880：3840 裝不下，自己降了一級", "18:40"], ["", "", ""], ["", "", ""], ["", "", ""], ["", "", ""], ["", "", ""], ["", "", ""]]);
    var stat = function (k, v, d, cls) { return '<div class="stat"><div class="k">' + k + '</div><div class="v' + (cls ? " " + cls : "") + '">' + v + "</div>" + (d ? '<div class="d">' + d + "</div>" : "") + "</div>"; };
    var stats = over ? stat("做到", "12 <small>/ 12 步</small>", "每一步都跑完了") + stat("疊圖過關", "2 <small>/ 3 張</small>", "側面那張沒過", "warn") + stat("平均相似度", "31.2 <small>dB</small>", "最差的一張 27.9 dB") + stat("顯存最高", "13.1 <small>GB</small>", "這張卡有 16 GB")
      : stat("做到", "6 <small>/ 12 步</small>", "訓練") + stat("訓練", "41 <small>%</small>", "第 12,400 步，共 30,000 步") + stat("顯存最高", "13.1 <small>GB</small>", "這張卡有 16 GB") + stat("這一輪還能借", "31 <small>分</small>", "55 分鐘一輪，到了先停，再接著跑");
    var flow = M3STEPS.map(function (n, i) { var r = rows[i]; return '<li class="' + r[0] + '"><b>' + n + "</b>" + (r[1] ? '<span class="muted">' + r[1] + "</span>" : "") + (r[2] ? '<span class="t">' + r[2] + "</span>" : "") + (r[0] === "now" ? '<div class="bar"><i style="width:41%"></i></div>' : "") + "</li>"; }).join("");
    var acts = ["重跑這一步", "降低解析度", "多訓練一些", "重新去背"];
    var side = over
      ? '<div class="card"><h2>沒過的地方</h2><ul class="miss"><li><span class="pill bad">顏色</span><div class="g"><b>側面.jpg</b><span class="muted">一般差 4.1 階，門檻 3.0。臉 2.1、頭髮 3.4、衣服 6.3</span></div></li></ul><p class="muted" style="margin:10px 0 0">位置、輪廓、細節和臉上的點都過了。</p><div class="row2" style="margin-top:12px"><a class="btn" href="#/m3d/check">看差異圖</a></div></div>' +
        '<div class="card"><h2>接下來</h2><p class="muted" style="margin:0 0 12px">交接單寫好了，裡面只有數字，沒有照片。</p><div style="display:grid;gap:8px"><button class="btn" data-note="示範畫面。上線後地端模型會從固定的五個動作挑一個，流程照做。">交給地端模型挑一個動作</button><button class="btn" data-note="示範畫面。上線後會直接叫這台電腦上的 Claude Code 照交接單改程式、重跑。">交給 Claude Code 改程式重跑</button></div><h3 style="margin:16px 0 8px">或是自己選</h3><div class="row2">' + acts.map(function (a) { return '<button class="btn sm" data-note="示範畫面，不會真的重跑。">' + a + "</button>"; }).join("") + '</div><div class="fld" style="margin:14px 0 0"><span>從這一步開始重做</span><div class="row2"><select class="sel" style="flex:1" aria-label="從這一步開始重做">' + M3STEPS.map(function (n) { return "<option" + (n === "訓練" ? " selected" : "") + ">" + n + "</option>"; }).join("") + '</select><button class="btn" data-note="示範畫面，不會真的重做。">重做</button></div></div></div>'
      : '<div class="card"><h2>顯卡</h2><ul class="miss"><li><span class="pill ok">正在用</span><div class="g"><b>3D 人像：訓練</b><span class="muted">借了 14 GB</span></div></li><li><span class="pill plain">在等</span><div class="g"><b>VoxLink 轉錄 1 件</b><span class="muted">這一輪結束後先給它</span></div></li></ul><p class="muted" style="margin:10px 0 0">顯卡一次只借給一件工作。一輪最多 55 分鐘，到了先停，輪到再從停下來的地方接著跑。</p></div>' +
        '<div class="card"><h2>卡住的時候</h2><label class="fld" style="margin:0"><span>找誰處理</span><select class="sel"><option>只寫交接單</option><option>地端模型從固定選單挑一個動作</option><option>Claude Code 照交接單改程式、重跑</option></select><small class="muted">不管選哪個，都會寫一張交接單。裡面只有數字，沒有照片。</small></label></div>';
    return '<div class="a-head" style="flex-wrap:wrap"><h1>人像：示範 第 3 版</h1><span class="pill ' + (over ? 'dev">疊圖有 1 張沒過' : 'ok">訓練中') + '</span><span class="sp"></span>' + (over ? '<a class="btn" href="#/m3d/check">看驗收並排</a><a class="btn primary" href="#/m3d/one">看模型</a>' : '<button class="btn" data-note="示範畫面，不會真的停止。停下來之後再按開始，會從沒做完的那一步接著做。">' + icon("stop") + "停止</button>") + "</div>" +
      '<p class="note">示範畫面：這一頁的時間和顯存都是假的，顯卡主機還沒量過。</p><div class="stats">' + stats + "</div>" +
      '<div class="two"><div class="card"><h2>十二步</h2><ol class="m3-flow">' + flow + '</ol></div><div class="col">' + side + "</div></div>";
  }
  function m3One() {
    var views = [["turn", "轉一圈", "3d/turn/turn_" + ("00" + M3.at).slice(-3) + ".jpg"], ["close", "半身", "3d/standin.jpg"], ["full", "全景", "3d/scene.jpg"]], cur = views.filter(function (v) { return v[0] === M3.view; })[0] || views[0];
    var turn = cur[0] === "turn";
    if (turn) setTimeout(function () { for (var i = 0; i < M3.frames; i++) new Image().src = m3Frame(i); }, 0);   // 先把每一張抓好，拖的時候才不會閃
    var kv = [["專案", "寫實人像"], ["種類", "高斯潑濺"], ["輸入", "3 張照片"], ["真實尺寸", "寬 45、深 30、高 60 公分"], ["高斯數量", "約 82 萬個"], ["訓練解析度", "2160"], ["疊圖驗收", '3 張都過關　<a href="#/m3d/check">看並排</a>'], ["建立日期", "2026-12-24"]];
    var vers = [["第 2 版", "12/24", "多給一張側面照，耳朵和髮際線比較準", "196 MB", 1], ["第 1 版", "12/23", "只用一張正面照", "188 MB", 0]];
    var files = [["模型（.ply）", "196 MB"], ["轉盤圖", "2 圈，各 72 張"], ["特寫算圖", "1 張"], ["原始照片", "3 張"]];
    return '<div class="a-head" style="flex-wrap:wrap"><h1>人像：示範（替身）</h1><span class="pill dev">等驗收</span><span class="sp"></span><a class="btn" href="#/m3d/check">看驗收並排</a><button class="btn primary" data-note="示範畫面，不會真的下載。">' + icon("dl") + "下載</button></div>" +
      '<div class="m3-one"><div><div class="m3-view' + (turn ? " turn" : "") + '"><img id="m3img" src="' + M3IMG + cur[2] + '" alt="模型預覽，' + cur[1] + '" draggable="false">' + (turn ? '<span class="hint">左右拖曳可以轉一圈</span>' : "") + "</div>" +
      (turn ? '<div class="m3-turnbar"><label for="m3range">轉到</label><input id="m3range" type="range" min="0" max="' + (M3.frames - 1) + '" value="' + M3.at + '"><span id="m3deg" class="num">' + Math.round(360 * M3.at / M3.frames) + "°</span></div>" : "") +
      '<div style="display:flex;gap:10px;align-items:center;margin-top:10px;flex-wrap:wrap"><div class="seg" role="group" aria-label="視角">' + views.map(function (v) { return '<button data-m3view="' + v[0] + '" aria-pressed="' + (v[0] === cur[0]) + '">' + v[1] + "</button>"; }).join("") + '</div><span class="muted">' + (turn ? "這 24 張是 12/24 用玩具模型跑完整條流程算出來的，真的人像訓練完會換上來" : "這張是替身。真的人像訓練完會換上來") + "</span></div>" +
      '<div class="card" style="margin-top:14px"><h2>加場景</h2><p class="muted" style="margin:0 0 10px">用一句話說想要的背景和道具。模型只負責寫清單，東西由程式擺，所以不會浮空或卡在一起。</p><div style="display:flex;gap:8px"><input class="inp" style="flex:1" value="放在水泥展示台上，旁邊一張木桌，桌上有花瓶和書，暖色光" aria-label="場景描述"><button class="btn primary" data-note="示範畫面。上線後會排隊借顯卡，約一分鐘。">產生</button></div><p class="ok-line" style="margin:12px 0 0">' + icon("check") + '模型寫了 1 輪。4 樣東西都貼在表面上，沒有卡住，鏡頭沒被擋到。</p><ul class="miss" style="margin-top:8px"><li><div class="g"><b>展示台</b><span class="muted">水泥，50 × 50 × 100 公分，放在地上</span></div></li><li><div class="g"><b>木桌</b><span class="muted">110 × 60 × 75 公分，在展示台右邊 25 公分</span></div></li><li><div class="g"><b>花瓶、書</b><span class="muted">放在木桌上</span></div></li></ul></div></div>' +
      '<div><div class="card"><h2>資料</h2><dl class="kv">' + kv.map(function (r) { return "<dt>" + r[0] + "</dt><dd>" + r[1] + "</dd>"; }).join("") + '</dl></div><div class="card"><h2>版本</h2>' + vers.map(function (v) { return '<div class="dl-row"><div class="grow"><b>' + v[0] + '</b> <span class="muted">' + v[1] + "　" + v[3] + '</span><div class="muted">' + v[2] + "</div></div>" + (v[4] ? '<span class="pill ok">正式版</span>' : '<button class="btn sm" data-note="示範畫面，不會真的還原。">還原</button>') + "</div>"; }).join("") + '</div><div class="card"><h2>檔案</h2>' + files.map(function (f) { return '<div class="dl-row"><div class="grow">' + f[0] + '</div><span class="muted">' + f[1] + "</span></div>"; }).join("") + '<p class="muted" style="margin:10px 0 0">照片、影片和模型只放在實驗室主機，不會進公開的程式庫。</p></div></div></div>';
  }
  // 驗收並排：這一頁的數字和圖都是 2026-12-24 用玩具資料實際試跑量到的，不是示範
  function m3Check() {
    var pairs = [[1, "26.40", "真照片那一面"], [2, "27.01", ""], [3, "22.22", ""], [4, "19.99", ""], [5, "20.25", ""]];
    var sheet = [["照片", "0"], ["模型算的", "33.333%"], ["疊在一起", "66.667%"], ["差在哪：顏色越深差越多", "100%"]];
    var gates = [["整張偏了多少", "0.5 像素以內", "0.07 像素", "ok", "通過", ""], ["邊緣差多少", "一般 1.0 像素、最差的 5% 在 3.0 像素以內", "", "", "還沒量", "玩具沒有去背，沒有輪廓可以比"], ["顏色差多少", "一般 3 階以內（一階是 0 到 255 的 1）", "28.67 階", "bad", "沒過", "地板和背景也算進去了。真的人像會先去背"],
      ["細節留住多少", "照片的 70% 以上", "58%", "bad", "沒過", "只訓練 2,000 步，還是糊的"], ["臉上的點差多少", "一般 0.7 公釐、最差的 5% 在 1.75 公釐以內", "", "", "還沒量", "玩具沒有臉"]];
    var later = [["訓練時顯存最高用多少", "低於 15 GB", "工作單 G1"], ["訓練多久", "一輪借用的 55 分鐘以內", "試跑是玩具規模，1.2 分鐘不算數"], ["真人照片的疊圖", "上面五項都過", "工作單 G3，要負責人自己的照片"]];
    var pass = gates.every(function (r) { return r[3] === "ok"; }), redo = '<button class="btn" data-note="示範畫面。上線後會把這一版標成要重拍，並列出哪個角度不夠。">要重拍</button>';
    // 沒有全部過關時，主按鈕帶去看怎麼修；要當正式版得負責人自己按
    var acts = pass ? redo + '<button class="btn primary" data-note="示範畫面。上線後這一版會變成正式版。">' + icon("check") + "通過，設為正式版</button>" :
      '<button class="btn" data-note="示範畫面。疊圖沒有全部過關，要你自己按才會變成正式版。">還是設為正式版</button>' + redo + '<a class="btn primary" href="#/m3d/job/stopped">看怎麼修</a>';
    return '<div class="a-head" style="flex-wrap:wrap"><h1>驗收：試跑模型 第 1 版</h1><span class="sp"></span>' + acts + "</div>" +
      '<p class="note warn">這一頁是 2026-12-24 的試跑：一張 512 像素的玩具照片，用假的生成工具補成 28 個角度，內建顯示晶片訓練 2,000 步（1.2 分鐘）。目的是確認整條流程接得起來，不是成品品質。</p>' +
      '<div class="stats"><div class="stat"><div class="k">疊圖過關</div><div class="v warn">0 <small>/ 1 張</small></div><div class="d">位置對了，顏色和細節沒過</div></div><div class="stat"><div class="k">平均相似度</div><div class="v">23.17 <small>dB</small></div><div class="d">越高越像；人像目標 30 以上</div></div><div class="stat"><div class="k">最差的一張</div><div class="v warn">19.99 <small>dB</small></div><div class="d">第 4 張</div></div><div class="stat"><div class="k">真照片那一面</div><div class="v">26.40 <small>dB</small></div><div class="d">有真照片當錨點的角度</div></div></div>' +
      '<div class="card"><h2>疊圖驗收</h2><p class="muted" style="margin:0 0 12px">模型從拍照的那台相機再算一次，疊回照片上量。</p><div class="m3-4up">' + sheet.map(function (c) { return '<figure><i role="img" aria-label="' + c[0] + '" style="background-image:url(\'' + M3IMG + "3d/overlay.jpg');background-position:" + c[1] + ' 0"></i><figcaption>' + c[0] + "</figcaption></figure>"; }).join("") + "</div>" +
      '<table class="table"><thead><tr><th>要量的</th><th class="num">這次量到</th><th>結果</th><th>過關門檻</th><th></th></tr></thead><tbody>' + gates.map(function (r) { return "<tr><td>" + r[0] + '</td><td class="num">' + r[2] + '</td><td><span class="pill ' + r[3] + '">' + r[4] + "</span></td><td>" + r[1] + '</td><td class="muted">' + r[5] + "</td></tr>"; }).join("") + '</tbody></table><p class="muted" style="margin:10px 0 0">臉上的點用虹膜當尺換算成公釐。量不到虹膜時改用像素：一般 1.0、最差的 5% 在 2.5 像素以內。</p></div>' +
      '<div class="card"><h2>並排比對</h2><p class="muted" style="margin:0 0 12px">每一組左邊是原本的畫面，右邊是模型從同一個位置算出來的。這 5 張都沒有拿去訓練。</p><div class="m3-pairs">' + pairs.map(function (p) { return '<figure class="m3-pair" style="margin:0"><div class="lr"><span>原畫面</span><span>模型算的</span></div><img src="' + M3IMG + "3d/pair-" + p[0] + '.jpg" alt="第 ' + p[0] + ' 組：左邊原畫面，右邊模型算的" loading="lazy"><figcaption class="cap"><b>第 ' + p[0] + " 張</b>" + (p[2] ? '<span class="muted">' + p[2] + "</span>" : "") + '<span class="sp" style="flex:1"></span><span class="pill ' + (+p[1] < 20 ? "dev" : "plain") + '">' + p[1] + " dB</span></figcaption></figure>"; }).join("") + "</div></div>" +
      '<div class="card"><h2>拍攝檢查</h2><ul class="miss"><li><span class="pill ok">28 / 28</span><div class="g"><b>畫面全部照用</b><span class="muted">補出來的畫面不再挑</span></div></li><li><span class="pill ok">14°</span><div class="g"><b>繞一圈最大的缺口</b><span class="muted">相機高低在 10° 到 35° 之間</span></div></li></ul></div>' +
      '<div class="card"><h2>要在顯卡主機量的</h2><table class="table"><thead><tr><th>要量的</th><th>結果</th><th>過關門檻</th><th></th></tr></thead><tbody>' + later.map(function (r) { return "<tr><td>" + r[0] + '</td><td><span class="pill">還沒量</span></td><td>' + r[1] + '</td><td class="muted">' + r[2] + "</td></tr>"; }).join("") + "</tbody></table></div>";
  }
  function m3dPage(sub, x) {
    crumbs([["首頁", "#/"], ["學習", "#/LEARNING"], ["3D 建模", ""]]);
    var t = ["one", "check", "new", "job"].indexOf(sub) >= 0 ? sub : "home", src = M3SRC[x] ? x : "few";
    if (t === "new") { if (src !== M3.src) { M3.src = src; M3.use = "自動"; } if (x === "more") M3.more = true; }
    return sysHead("3D 建模", "cube", "#/m3d", M3TABS, t, ["回學習分類", "#/LEARNING"]) + (t === "one" ? m3One() : t === "check" ? m3Check() : t === "new" ? m3New() : t === "job" ? m3Job(x === "stopped") : m3Home());
  }
  function m3Turn(i) {
    var img = $("m3img"), n = M3.frames, r = $("m3range"), d = $("m3deg");
    if (!img) return;
    M3.at = ((i % n) + n) % n;
    img.src = M3IMG + "3d/turn/turn_" + ("00" + M3.at).slice(-3) + ".jpg";
    if (r) r.value = M3.at;
    if (d) d.textContent = Math.round(360 * M3.at / n) + "°";
  }
  document.addEventListener("pointerdown", function (e) {
    var v = e.target.closest(".m3-view.turn");
    if (!v) return;
    e.preventDefault();
    var x0 = e.clientX, a0 = M3.at, w = v.clientWidth || 1;
    function move(ev) { m3Turn(a0 + Math.round((ev.clientX - x0) / w * M3.frames)); }      // 拖過整個畫面的寬度，剛好轉一圈
    function up() { v.classList.remove("on"); v.removeEventListener("pointermove", move); v.removeEventListener("pointerup", up); v.removeEventListener("pointercancel", up); }
    try { v.setPointerCapture(e.pointerId); } catch (err) { /* 舊瀏覽器沒有也能拖，只是拖出框外會停 */ }
    v.classList.add("on");
    v.addEventListener("pointermove", move); v.addEventListener("pointerup", up); v.addEventListener("pointercancel", up);
  });
  document.addEventListener("input", function (e) { if (e.target.id === "m3range") m3Turn(+e.target.value); });
  document.addEventListener("click", function (e) {
    var x = e.target.closest("[data-m3kind],[data-m3view],[data-m3use],[data-m3body],[data-m3live]");
    if (!x) return;
    var d = x.dataset;
    if (d.m3kind) M3.kind = d.m3kind; else if (d.m3view) M3.view = d.m3view; else if (d.m3use) M3.use = d.m3use; else if (d.m3body) M3.body = d.m3body; else M3.live = d.m3live;
    render();
  });
  document.addEventListener("toggle", function (e) { if (e.target.id === "m3more") M3.more = e.target.open; }, true);   // 重畫時記得進階設定是開是關

  function render() {
    var h = (location.hash || "#/").replace(/^#/, ""), p = h.split("/").filter(Boolean), v = $("view"), html;
    clearInterval(upTimer);
    v.className = "wrap";
    if (!p.length) html = home();
    else if (p[0] === "llm") {
      var t = p[1] || "models", a = byId["TOOL-01"], body;
      if (t === "chat") { html = ocPage(p[2] || ""); v.className = "wrap full"; }
      else {
        body = t === "models" ? llmModels() : t === "status" ? llmStatus(p[2]) : t === "download" ? llmDownload() : llmHelp();
        html = appShell(a, "#/llm", LLM_TABS, t === "help" || t === "status" || t === "download" ? t : "models", body, { brief: "實驗室自己的語言模型：聊天、看圖，也能接到你的程式。", openHref: "#/llm/chat" });
      }
    } else if (p[0] === "vox") {
      var t2 = p[1] || "status", a2 = byId["TOOL-02"], b2;
      if (t2 === "status" || t2 === "help") {
        b2 = t2 === "status" ? vxStatus(p[2]) : vxHelp();
        html = appShell(a2, "#/vox", VX_TABS, t2, b2, { icon: "mic", brief: "上課錄音自動轉成逐字稿，依課表整理。", openHref: "#/vox/home" });
      } else {
        b2 = t2 === "home" ? vxHome() : t2 === "states" ? vxUploadStates() : t2 === "schedule" ? vxSchedule() : t2 === "records" ? vxRecords() : vxSettings();
        html = appShell(a2, "#/vox", VX_SYS, t2 === "states" ? "home" : t2, b2, { icon: "mic", inside: true, backHref: "#/vox/status" });
      }
    } else if (p[0] === "tool") html = toolPlanned(byId[p[1]] || byId["TOOL-04"]);
    else if (p[0] === "admin") {
      var s = p[1] || "apps";
      html = s === "app" ? adminApp(p[2]) : s === "resources" ? adminResources() : s === "queue" ? adminQueue() : s === "hosts" ? adminHosts() : s === "tools" ? adminTools() : s === "access" ? adminAccess() : adminApps();
    } else if (p[0] === "login") { html = loginPage(p[1] || ""); v.className = "wrap full"; }
    else if (p[0] === "me") html = mePage();
    else if (p[0] === "course") html = coursePage(p[1]);
    else if (p[0] === "note") html = notePage(p[1]);
    else if (p[0] === "m3d") html = m3dPage(p[1], p[2]);
    else html = home();
    if (SCENE) { SCENE.stop(); SCENE = null; } play(false);
    v.innerHTML = html; $("tip").style.display = "none";
    if ($("cstage")) courseScene(); if ($("kstage")) mapScene();
    renderNav(); tabShow();
    window.scrollTo(0, 0);
  }
  // 手機上分頁排不下時，目前這一個可能在畫面外；把它捲進來。排得下就什麼都不動。
  function tabShow() {
    Array.prototype.forEach.call(document.querySelectorAll('.tabs a[aria-current="page"]'), function (a) {
      var t = a.parentNode, ar = a.getBoundingClientRect(), tr = t.getBoundingClientRect();
      if (ar.right > tr.right) t.scrollLeft += ar.right - tr.right + 16; else if (ar.left < tr.left) t.scrollLeft -= tr.left - ar.left + 16;
    });
  }

  // ── 互動（全部是示範，不送資料）────────────────────────
  document.addEventListener("click", function (e) {
    var x = e.target.closest("[data-way],[data-term],[data-cview],[data-seek],[data-goto],[data-pt],[data-edit],[data-settle],[data-kn],[data-sw],[data-apv],[data-upok],[data-rg],[data-rall],[data-ra],[data-rt]"), d = x && x.dataset;
    if (!x) return;
    if (d.way) { LG.way = d.way; if (location.hash === "#/login" || location.hash === "#/login/invite") { if (location.hash === "#/login/invite" && d.way !== "invite") location.hash = "#/login"; else render(); } else location.hash = "#/login"; }
    else if (d.term) { CT.term = d.term; render(); } else if (d.cview) { CT.view = d.cview; render(); }
    else if (d.seek) seek(Number(d.seek)); else if (d.goto) { WK.t = Number(d.goto); location.hash = "#/course/week"; }
    else if (d.pt) { NP.on = Number(d.pt); $("np").innerHTML = notePts(); $("np-src").innerHTML = noteSrc(); }
    else if (d.edit) { var k = d.edit; if (NP.edit[k]) { PTS[k][1] = $("np-" + k).textContent; NP.edit[k] = 0; } else NP.edit[k] = 1; $("np").innerHTML = notePts(); if (NP.edit[k]) $("np-" + k).focus(); }
    else if (d.settle) { PTS[1][2] = ""; $("np").innerHTML = notePts(); $("np-src").innerHTML = noteSrc(); note("已記下你的決定，重新蒸餾時會保留。"); }
    else if (d.kn) pickKn(d.kn);
    else if (d.sw) { TOOLS[d.sw][4] = TOOLS[d.sw][4] ? 0 : 1; var bx = document.querySelector(".tbx"); bx.innerHTML = toolRows(); bx.querySelector('[data-sw="' + d.sw + '"]').focus(); }
    else if (d.apv) { var row = x.closest(".dl-row"), nm = row.querySelector("b").textContent; row.remove(); var n = $("apv").children.length; $("apv-n").textContent = n; if (!n) $("apv").innerHTML = '<div class="empty">沒有人在等。</div>'; note(d.apv === "1" ? "已核准" + nm + "，下次登入就能用。" : "已拒絕" + nm + "。"); }
    else if (d.upok) { var se = document.querySelector('[data-upsel="' + d.upok + '"]'); if (!se.value) { note("先選一門課和週次。"); se.focus(); return; } $("up-st" + d.upok).innerHTML = '<span class="pill ok">已歸位</span>'; x.disabled = true; }
    else if (d.rg) { if (RV.open[d.rg]) delete RV.open[d.rg]; else RV.open[d.rg] = 1; rvPaint(); }
    else if (d.ra || d.rt) { var m = d.ra ? RV.a : RV.t, id = d.ra || d.rt; if (x.checked) m[id] = 1; else delete m[id]; rvPaint(); }
    else if (d.rall) { d.rall.split(",").forEach(function (i) { var rc = RECS.filter(function (r) { return r[0] === Number(i); })[0], has = rc[6] === "completed" || rc[6] === "needs_review"; if (x.checked) { RV.a[i] = 1; if (has) RV.t[i] = 1; } else { delete RV.a[i]; delete RV.t[i]; } }); rvPaint(); }
  });
  document.addEventListener("change", function (e) {
    if (e.target.dataset.act === "keep") { LG.keep = e.target.checked; $("keepnote").textContent = keepNote(); }
    if (e.target.id === "nk-app") { NK.app = e.target.value; $("nk-pv").innerHTML = keyPreview(); }
    if (e.target.id === "rv-c") { RV.course = e.target.value; rvPaint(); } if (e.target.id === "rv-s") { RV.st = e.target.value; rvPaint(); }
  });
  document.addEventListener("input", function (e) {
    if (e.target.id === "nk-use") { NK.use = e.target.value; $("nk-pv").innerHTML = keyPreview(); }
    if (e.target.id === "rv-q") { RV.q = e.target.value; rvPaint(); } if (e.target.id === "sq") { SQ = e.target.value; $("sr").innerHTML = searchBody(); }
  });
  document.addEventListener("pointermove", function (e) {
    var f = $("flip"); if (!f || CALM || e.pointerType !== "mouse") return;
    var r = f.getBoundingClientRect(), x = (e.clientX - r.left) / r.width - .5, y = (e.clientY - r.top) / r.height - .5, far = Math.abs(x) > .8 || Math.abs(y) > .7;
    f.classList.toggle("live", !far && Date.now() - (f._t || 0) > 800); f.style.setProperty("--ry", (far ? 0 : x * 5).toFixed(2) + "deg"); f.style.setProperty("--rx", (far ? 0 : -y * 4).toFixed(2) + "deg");
  });
  document.addEventListener("click", function (e) {
    var el = e.target.closest("[data-act],[data-model],[data-model-go],[data-s],[data-open],[data-note],[data-share],[data-mode],[data-fcat],[data-fst],[data-expand],[data-pin],[data-proj],[data-pickproj],[data-agent],[data-panel],[data-ins]");
    if (!el) { var mm = $("mmenu"); if (mm && !e.target.closest(".model-menu")) mm.hidden = true; var am = $("amenu"); if (am && !e.target.closest(".model-menu")) am.hidden = true; return; }
    if (el.dataset.pin) { e.stopPropagation(); PROJECTS.forEach(function (p) { if (p.n === el.dataset.pin) p.pinned = !p.pinned; }); sortProjects(); render(); return; }
    if (el.dataset.proj) { PROJECTS.forEach(function (p) { if (p.n === el.dataset.proj) p.open = !p.open; }); render(); return; }
    if (el.dataset.pickproj) { PROJECTS.forEach(function (p) { if (p.n === el.dataset.pickproj) { PROJ = p; p.open = true; } }); render(); return; }
    if (el.dataset.panel) { ocPanel = el.dataset.panel; render(); return; }
    if (el.dataset.ins) { var tb = $("cin"); tb.value = el.dataset.ins.charAt(0) === "/" ? el.dataset.ins + " " : tb.value.replace(/@\S*$/, "") + "@" + el.dataset.ins + " "; $("slash").hidden = $("atm").hidden = true; tb.focus(); return; }
    if (el.dataset.agent) { agentMode = el.dataset.agent; render(); return; }
    if (el.dataset.fcat !== undefined) { appFilter.cat = el.dataset.fcat; render(); return; }
    if (el.dataset.fst !== undefined) { appFilter.st = el.dataset.fst; render(); return; }
    if (el.dataset.expand) { e.preventDefault(); appFilter.open[el.dataset.expand] = true; render(); return; }
    if (el.dataset.open) { e.preventDefault(); note("線上版會另開分頁進入「" + el.dataset.open + "」，複製版不開。"); return; }
    if (el.dataset.note) { e.preventDefault(); note(el.dataset.note); return; }
    if (el.dataset.modelGo) { chatModel = Number(el.dataset.modelGo); return; }
    if (el.dataset.model) { chatModel = Number(el.dataset.model); if (/\/chat\/model$/.test(location.hash)) location.hash = "#/llm/chat"; else render(); return; }
    if (el.dataset.s) { var ta = $("cin"); if (ta) { ta.value = el.dataset.s; ta.focus(); } return; }
    if (el.dataset.share) { shareWhich = el.dataset.share; Array.prototype.forEach.call(document.querySelectorAll("[data-share]"), function (b) { b.setAttribute("aria-pressed", String(b.dataset.share === shareWhich)); }); $("shareChart").innerHTML = shareBars(shareWhich); return; }
    if (el.dataset.mode) { detailMode = el.dataset.mode; render(); return; }
    var act = el.dataset.act;
    if (act === "keep") return;
    if (act === "login") { var fl = $("flip"); fl._t = Date.now(); fl.classList.remove("live"); fl.classList.add("back"); setTimeout(function () { history.replaceState(null, "", "#/login/done"); }, 800); return; }
    if (act === "play") { play(!WK.play); return; }
    if (act === "np-done") { var left = PTS.filter(function (p) { return p[2]; }).length; if (left) { note("還有 " + left + " 處說法不一致，先選好再定稿。"); return; } $("np-st").className = "pill ok"; $("np-st").textContent = "已定稿"; el.disabled = true; note("已定稿。"); return; }
    if (act === "rv-all") { RECS.forEach(function (r) { RV.open[r[1]] = 1; RV.open[r[1] + r[2]] = 1; }); rvPaint(); return; }
    if (act === "oc-side") { ocCollapsed = !ocCollapsed; var oc = document.querySelector(".oc"); if (oc) oc.classList.toggle("collapsed", ocCollapsed); return; }
    if (act === "agent") { var am2 = $("amenu"); am2.hidden = !am2.hidden; el.setAttribute("aria-expanded", String(!am2.hidden)); return; }
    if (act === "stop") { note("線上版會停止這一輪；複製版只示範。"); return; }
    if (act === "copy") { note("已複製回覆（示範）。"); return; }
    if (act === "regen") { note("線上版會用同一個提示再跑一次。"); return; }
    if (act === "more") { $("smenu").hidden = !$("smenu").hidden; return; }
    if (act === "find") { note("在這個工作階段裡找文字（線上版功能）。"); return; }
    if (act === "split") { ocPanel = ocPanel ? "" : "diff"; if (!ocPanel && /panel$/.test(location.hash)) location.hash = "#/llm/chat/demo"; else render(); return; }
    if (act === "send" && !PROJ) { location.hash = "#/llm/chat/pick"; return; }
    if (act === "find-sess") { note("搜尋所有專案裡的工作階段（線上版功能）。"); return; }
    if (act === "newproj") { note("線上版會請你輸入專案名稱並指定工作區；需要負責人核准。"); return; }
    if (act === "logout") { location.hash = "#/login"; return; }
    if (act === "side") { sideCollapsed = !sideCollapsed; var sh = document.querySelector(".chat-shell"); if (sh) sh.classList.toggle("collapsed", sideCollapsed); }
    else if (act === "menu") { var m = $("mmenu"); m.hidden = !m.hidden; el.setAttribute("aria-expanded", String(!m.hidden)); }
    else if (act === "think") { thinking = !thinking; el.setAttribute("aria-pressed", String(thinking)); }
    else if (act === "attach") note("線上版這裡可以附加檔案或圖片；複製版不上傳。");
    else if (act === "projects") note("專案：把相關對話放在一起（線上版功能，複製版只示範位置）。");
    else if (act === "key") note("我的金鑰：申請給 OpenCode 或自己程式用的金鑰（複製版不申請）。");
    else if (act === "send") note("複製版不會真的送出訊息。");
    else if (act === "rec") note("線上版按下就開始錄音；複製版不錄音。");
    else if (act === "pick" || act === "retry") runUploadDemo();
  });
  document.addEventListener("input", function (e) {
    if (e.target.id !== "cin" || !$("slash")) return;
    var v = e.target.value; $("slash").hidden = !/^\/\S*$/.test(v); $("atm").hidden = !/(^|\s)@\S*$/.test(v);
    Array.prototype.forEach.call($("slash").children, function (b) { b.hidden = b.dataset.ins.indexOf(v) !== 0; });
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { closeNav(); ["slash", "atm", "smenu", "amenu"].forEach(function (k) { if ($(k)) $(k).hidden = true; }); if (/chat\/(pick|model|tools)$/.test(location.hash)) location.hash = "#/llm/chat"; }
    if (e.key === "Enter" && e.target.matches && e.target.matches("[data-pickproj]")) e.target.click();
  });
  function runUploadDemo() {
    clearInterval(upTimer);
    upState = { stage: 0, pct: 0 };
    var paint = function () { var w = $("upwrap"); if (w) w.innerHTML = upBox(upState); else clearInterval(upTimer); };
    paint();
    upTimer = setInterval(function () {
      if (upState.stage === 0) { upState.pct += 20; if (upState.pct >= 100) { upState = { stage: 1, pos: 2 }; } }
      else if (upState.stage === 1) { if (upState.pos > 1) upState.pos--; else upState = { stage: 2 }; }
      else if (upState.stage === 2) { upState = { stage: 3 }; clearInterval(upTimer); }
      paint();
    }, 700);
    note("示範上傳流程：不會真的上傳檔案。");
  }
  // 圖表滑過提示
  document.addEventListener("mousemove", function (e) {
    var t = e.target.closest && e.target.closest("[data-tip]"), tip = $("tip");
    if (!t) { tip.style.display = "none"; return; }
    tip.textContent = t.getAttribute("data-tip"); tip.style.display = "block";
    tip.style.left = Math.min(e.clientX + 12, innerWidth - tip.offsetWidth - 8) + "px"; tip.style.top = (e.clientY + 14) + "px";
  });
  window.__omnisAct = { upload: function () { runUploadDemo(); } };
  addEventListener("hashchange", render);
  matchMedia("(max-width: 860px)").addEventListener("change", function (m) { ocCollapsed = m.matches; render(); });
  render();
})();
