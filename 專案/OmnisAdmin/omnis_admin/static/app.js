// OMNIS 整合後台前端：一頁多模組，小路由只顯示一個 section 並在打開時才載資料。
// 所有文字都經 textContent 放進畫面（不拼 HTML）；唯一例外是伺服器已轉好、已跳脫的營運筆記。
// 網址一律相對：頁面在 /admin/，"api/v1/..." 會解析成 /admin/api/v1/...。
(function () {
  "use strict";

  // ── 小工具 ──────────────────────────────────────────────────────
  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? "" : String(v));
    }
    for (const kid of kids.flat(Infinity)) {
      if (kid === null || kid === undefined || kid === false) continue;
      el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    }
    return el;
  }
  const $ = (id) => document.getElementById(id);
  const fill = (el, ...kids) => { el.replaceChildren(...kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false)); };
  const num = (v, unit = "") => (v === null || v === undefined || v === "" ? "—" : `${Number(v).toLocaleString("zh-TW")}${unit}`);
  const dash = (v) => (v === null || v === undefined || v === "" ? "—" : String(v));

  function fmtTime(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (isNaN(d)) return String(iso);
    return d.toLocaleString("zh-TW", { hour12: false, month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" });
  }
  function fmtSecs(s) {
    if (s === null || s === undefined) return "—";
    s = Math.round(Number(s));
    if (s < 60) return `${s} 秒`;
    if (s < 3600) return `${Math.floor(s / 60)} 分 ${s % 60} 秒`;
    return `${Math.floor(s / 3600)} 時 ${Math.floor((s % 3600) / 60)} 分`;
  }

  // ── 提示訊息（版型取自通用後台模板的 toast；CSS 放在 app.css，符合 CSP）──
  function toast(text, kind = "info") {
    const host = $("toasts");
    while (host.children.length >= 4) host.firstElementChild.remove();
    const icons = { success: "✓", info: "i", warn: "!", error: "✕" };
    const el = h("div", { class: `toast ${kind}`, role: kind === "error" ? "alert" : null },
      h("span", { class: "toast-ico", "aria-hidden": "true", text: icons[kind] || "i" }),
      h("span", { class: "toast-txt", text }),
      h("button", { class: "toast-x", type: "button", "aria-label": "關閉訊息", text: "×", onclick: () => el.remove() }));
    host.append(el);
    setTimeout(() => el.remove(), kind === "error" ? 6000 : 4500);
  }

  // ── API ─────────────────────────────────────────────────────────
  let me = null;
  async function api(path, opts = {}) {
    const headers = { Accept: "application/json", ...(opts.headers || {}) };
    if (opts.method && opts.method !== "GET" && me) headers["X-CSRF-Token"] = me.csrf;
    const res = await fetch(path, { credentials: "same-origin", cache: "no-store", ...opts, headers });
    if (res.status === 401) {
      location.replace("login");
      throw new Error("需要登入");
    }
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.detail || `HTTP ${res.status}`);
    return body;
  }

  // ── 狀態字典 ─────────────────────────────────────────────────────
  const STATUS = { ok: ["正常", "green"], warn: ["注意", "amber"], down: ["離線", "red"], unknown: ["未知", ""] };
  const ERRORS = {
    timeout: "逾時（超過 3 秒沒回應）",
    connect_error: "連不上",
    not_configured: "未設定",
    not_found: "設定檔不存在",
    invalid: "設定檔格式錯誤",
    unauthorized: "讀取金鑰未設定或錯誤",
    bad_json: "回應格式錯誤",
    too_large: "回應過大",
    slow: "回應慢（超過 2 秒）",
    stale_job: "有工作租約逾時（可能 worker 當掉）",
    no_worker: "有工作排隊，但沒有 worker 在線",
    gate_status_missing: "仲裁器尚未部署 /gate/status",
    ollama_unreachable: "仲裁器連不到 Ollama",
    lease_heartbeat_late: "租約心跳逾時",
    queue_slow: "顯卡申請排隊超過 10 分鐘",
    vram_unknown: "讀不到剩餘顯存",
  };
  function errText(code) {
    if (!code) return "";
    if (ERRORS[code]) return ERRORS[code];
    const m = /^http_(\d+)$/.exec(code);
    return m ? `HTTP ${m[1]}` : code;
  }
  function badge(status) {
    const [label, color] = STATUS[status] || STATUS.unknown;
    return h("span", { class: `tag ${color}`, text: label });
  }
  function itemMeta(it) {
    return h("span", { class: "muted tiny" }, `來源 ${it.source}・檢查 ${fmtTime(it.checked_at)}`);
  }
  function errorLine(it) {
    return it.error_code ? h("p", { class: `err-line ${it.status}` }, errText(it.error_code)) : null;
  }
  function table(cols, rows, empty) {
    if (!rows.length) return h("p", { class: "muted small", text: empty || "沒有資料" });
    return h("div", { class: "table-wrap" },
      h("table", { class: "cards" },
        h("thead", {}, h("tr", {}, cols.map((c) => h("th", { scope: "col", text: c[0] })))),
        h("tbody", {}, rows.map((r) => h("tr", {}, cols.map((c) => {
          const v = c[1](r);
          return h("td", { "data-label": c[0] }, v instanceof Node ? v : dash(v));
        }))))));
  }
  function kv(pairs) {
    return h("dl", { class: "kv" }, pairs.map(([k, v]) => [h("dt", { text: k }), h("dd", {}, v instanceof Node ? v : dash(v))]));
  }
  function stamp(section, iso) {
    section.querySelectorAll("[data-stamp]").forEach((el) => { el.textContent = iso ? `資料時間 ${fmtTime(iso)}` : ""; });
  }

  // ── 模組 ─────────────────────────────────────────────────────────
  const MODULES = {
    overview: { title: "總覽", group: "overview", load: loadOverview, live: true },
    services: { title: "專案與服務", group: "service", load: loadServices, live: true },
    compute: { title: "算力與佇列", group: "compute", load: loadCompute, live: true },
    schedule: { title: "排程與通知", group: "compute", load: null },
    voxlink: { title: "VoxLink 作業", group: "compute", load: loadVoxlink, live: true },
    skills: { title: "Skill / MCP", group: "govern", load: null },
    system: { title: "容器與系統", group: "service", load: null },
    ops: { title: "主機與營運", group: "service", load: loadOps },
    access: { title: "權限與稽核", group: "govern", load: loadAccess },
  };
  // 已接線的模組（總覽「接線完整度」用；照實寫）
  const WIRED = { overview: true, services: true, compute: true, voxlink: true, ops: true, access: true };

  const UNWIRED = {
    schedule: {
      plan: ["SYSTEM-05 工作清單：EEClass 同步、每日報告、備份與轉錄時段", "保留時段（例如上課時 GPU 讓給即時轉錄）與衝突檢查", "通知送達紀錄（成功、失敗、重試）"],
      need: ["各主機排程的唯讀來源 API（cron、Windows 工作排程器、容器內排程）", "通知管道的送達回報", "變更操作前先完成 RBAC 與雙重確認"],
    },
    skills: {
      plan: ["Skill / MCP 來源、版本、權限審核", "相容測試結果、發佈與撤回紀錄"],
      need: ["SYSTEM-04 註冊市集的資料來源", "審核流程與角色定義"],
    },
    system: {
      plan: ["容器清單、重啟次數與最近事件", "錯誤日誌摘要（遮罩 token 與個資）", "重啟等控制操作經最小權限 Agent 執行，不由瀏覽器直接下 shell"],
      need: ["VM 上的唯讀容器狀態 Agent（不掛 docker.sock 進這個後台）", "日誌遮罩規則", "RBAC、原因欄、雙重確認與 request ID 回報"],
    },
  };

  let current = null;
  let lastLoaded = 0;

  function route() {
    const name = (location.hash.match(/^#\/([a-z]+)/) || [])[1];
    return MODULES[name] ? name : "overview";
  }

  function setModule(name) {
    current = name;
    for (const key of Object.keys(MODULES)) $(`mod-${key}`).hidden = key !== name;
    document.querySelectorAll(".subnav a").forEach((a) => a.setAttribute("aria-current", a.dataset.module === name ? "page" : "false"));
    document.querySelectorAll(".menus [data-group]").forEach((el) => el.classList.toggle("active", el.dataset.group === MODULES[name].group));
    document.title = `${MODULES[name].title}｜OMNIS 整合後台`;
    const active = document.querySelector(`.subnav a[data-module="${name}"]`);
    if (active) active.scrollIntoView({ block: "nearest", inline: "nearest" });
    closeMenus();
    load();
  }

  async function load() {
    const mod = MODULES[current];
    if (!mod.load) return;
    lastLoaded = Date.now();
    const section = $(`mod-${current}`);
    section.setAttribute("aria-busy", "true");
    try {
      await mod.load(section);
    } catch (e) {
      if (e.message !== "需要登入") toast(`載入失敗：${e.message}`, "error");
    } finally {
      section.removeAttribute("aria-busy");
    }
  }

  // ── 總覽 ─────────────────────────────────────────────────────────
  async function loadOverview(section) {
    const [sum, cfg] = await Promise.all([api("api/v1/status/summary"), api("api/v1/config")]);
    stamp(section, sum.now);
    const c = sum.counts;
    const apps = window.OMNIS_APPS || [];
    fill($("ovTiles"),
      tile("需要注意", c.warn + c.down, "注意＋離線（即時）", c.warn + c.down ? "amber" : ""),
      tile("離線", c.down, "連不上或 5xx", c.down ? "red" : ""),
      tile("未知／未設定", c.unknown, "沒有資料來源"),
      tile("登錄應用", apps.length, "apps.js 登錄數（非即時健康）"));

    const bad = sum.items.filter((i) => i.status !== "ok");
    fill($("ovAttention"), bad.length
      ? bad.map((i) => h("div", { class: "list-row" },
          badge(i.status),
          h("div", { class: "list-main" }, h("strong", { text: i.name }), h("span", { text: errText(i.error_code) || "—" }), itemMeta(i))))
      : h("p", { class: "muted small", text: `目前 ${sum.items.length} 個即時項目都正常。` }));

    const byId = Object.fromEntries(sum.items.map((i) => [i.id, i]));
    const vx = byId.voxlink, gate = byId["gpu-gate"], img = byId.imagegen;
    const work = [];
    if (vx && vx.data && vx.data.health && vx.data.workers) {
      work.push(["VoxLink 轉錄", `執行中 ${vx.data.running.length}・排隊 ${vx.data.waiting_total}・即時 ${vx.data.live}`, vx]);
    } else work.push(["VoxLink 轉錄", "無資料", vx]);
    if (gate && gate.status !== "unknown" && gate.data && "llm_waiting" in gate.data) {
      const lease = gate.data.lease ? `租約：${gate.data.lease.job}` : "顯卡空閒";
      work.push(["GPU 仲裁器", `${lease}・大任務排隊 ${gate.data.pending.length}・LLM 等待 ${num(gate.data.llm_waiting)}`, gate]);
    } else work.push(["GPU 仲裁器", "無資料", gate]);
    if (img && img.data && "queued" in img.data) {
      work.push(["地端生圖", `狀態 ${dash(img.data.state)}・排隊 ${num(img.data.queued)}・執行中 ${num(img.data.running)}`, img]);
    } else work.push(["地端生圖", "無資料", img]);
    fill($("ovWork"), work.map(([name, text, it]) => h("div", { class: "list-row" },
      it ? badge(it.status) : badge("unknown"),
      h("div", { class: "list-main" }, h("strong", { text: name }), h("span", { text }), it ? itemMeta(it) : null))));

    fill($("ovModules"), h("div", { class: "chips" }, Object.entries(MODULES).map(([k, m]) =>
      h("a", { class: `chip ${WIRED[k] ? "wired" : ""}`, href: `#/${k}` }, m.title, h("small", { text: WIRED[k] ? "已接線" : "尚未接線" })))));
    fill($("ovConfig"), configList(cfg));
  }

  function tile(label, value, note, color) {
    return h("div", { class: `stat ${color || ""}` }, h("label", { text: label }), h("strong", { text: num(value) }), h("span", { text: note }));
  }
  function configList(cfg) {
    return h("div", { class: "cfg-list" }, cfg.items.map((i) => h("div", { class: "cfg-row" },
      h("span", { text: i.label }),
      h("span", { class: "cfg-val" },
        h("span", { class: `tag ${i.configured ? "green" : "amber"}`, text: i.configured ? "已設定" : "未設定" }),
        i.detail ? h("small", { class: "muted", text: errText(i.detail) }) : null))));
  }

  // ── 專案與服務 ───────────────────────────────────────────────────
  let probesByApp = {};
  async function loadServices(section) {
    renderRegistry();        // 登錄表是本地資料，先畫；探針結果回來再補「即時健康」欄
    const svc = await api("api/v1/status/services");
    stamp(section, svc.now);
    $("svcFile").textContent = svc.file === "ok" ? `探針 ${svc.count} 項` : `探針清單：${errText(svc.file)}`;
    probesByApp = {};
    for (const it of svc.items) if (it.data.app_id) probesByApp[it.data.app_id] = it;
    fill($("svcProbes"), svc.file !== "ok" && !svc.items.length
      ? h("p", { class: "muted small", text: `沒有探針可跑（${errText(svc.file)}）。在伺服器的 services.json 填入內部網址後就會出現。` })
      : table([
          ["服務", (r) => h("span", {}, h("strong", { text: r.name }), h("br"), h("small", { class: "muted", text: r.id }))],
          ["狀態", (r) => badge(r.status)],
          ["說明", (r) => errText(r.error_code) || "符合預期"],
          ["HTTP", (r) => r.data.http_status],
          ["延遲", (r) => (r.data.latency_ms === undefined ? "—" : `${r.data.latency_ms} ms`)],
          ["應用", (r) => r.data.app_id],
          ["檢查時間", (r) => fmtTime(r.checked_at)],
        ], svc.items));
    renderRegistry();
  }

  function initRegistryFilters() {
    const cats = window.OMNIS_CATEGORIES || {};
    const sel = $("regCat");
    for (const [k, c] of Object.entries(cats)) sel.append(h("option", { value: k, text: `${c.label}（${k}）` }));
    sel.addEventListener("change", renderRegistry);
    $("regQuery").addEventListener("input", renderRegistry);
  }

  function renderRegistry() {
    const apps = window.OMNIS_APPS || [];
    const cats = window.OMNIS_CATEGORIES || {};
    const cat = $("regCat").value;
    const q = $("regQuery").value.trim().toLowerCase();
    const rows = apps.filter((a) => (!cat || a.cat === cat) &&
      (!q || [a.id, a.name, a.brief, ...(a.tags || [])].join(" ").toLowerCase().includes(q)));
    const regColor = { "運作中": "green", "開發中": "blue", "規劃中": "", "停用": "red" };
    fill($("regTable"), table([
      ["ID", (a) => a.id],
      ["名稱", (a) => h("span", {}, h("strong", { text: a.name }), a.confidential ? h("span", { class: "tag red ml", text: "機密" }) : null,
        h("br"), h("small", { class: "muted", text: a.brief || "" }))],
      ["分類", (a) => (cats[a.cat] ? cats[a.cat].label : a.cat)],
      ["登錄狀態", (a) => h("span", { class: `tag ${regColor[a.status || "規劃中"] || ""}`, text: a.status || "規劃中" })],
      ["依賴", (a) => (a.deps && a.deps.length ? a.deps.join("、") : "—")],
      ["即時健康", (a) => (probesByApp[a.id] ? badge(probesByApp[a.id].status) : h("span", { class: "muted small", text: "未設探針" }))],
    ], rows, "沒有符合的應用"));
  }

  // ── 算力與佇列 ───────────────────────────────────────────────────
  async function loadCompute(section) {
    const res = await api("api/v1/status/compute");
    stamp(section, res.now);
    const by = Object.fromEntries(res.items.map((i) => [i.id, i]));
    fill($("computePanels"), gatePanel(by["gpu-gate"]), imagegenPanel(by.imagegen), voxQueuePanel(by.voxlink));
  }

  function panel(title, it, ...body) {
    return h("div", { class: "panel" },
      h("div", { class: "panel-head" }, h("h2", { text: title }), it ? badge(it.status) : null),
      it ? errorLine(it) : null, ...body, it ? h("div", { class: "meta-foot" }, itemMeta(it)) : null);
  }

  function gatePanel(it) {
    const d = it.data || {};
    if (!("llm_waiting" in d)) return panel("GPU 仲裁器", it, h("p", { class: "muted small", text: "沒有資料。" }));
    return panel("GPU 仲裁器", it,
      kv([
        ["目前租約", d.lease ? `${d.lease.job}（${num(d.lease.need_mib, " MiB")}，已用 ${fmtSecs(d.lease.held_s)}）` : "無（LLM 可直接生成）"],
        ["租約心跳", d.lease ? `${fmtSecs(d.lease.beat_age_s)}前` : "—"],
        ["LLM 生成中", num(d.llm_inflight)],
        ["LLM 排隊", num(d.llm_waiting)],
        ["已載入模型", d.ollama_loaded === null ? "讀不到" : (d.ollama_loaded.length ? d.ollama_loaded.join("、") : "無")],
        ["剩餘顯存", d.vram_free_mib === null ? "讀不到" : num(d.vram_free_mib, " MiB")],
      ]),
      h("h3", { class: "sub", text: "大任務排隊" }),
      table([["工作", (p) => p.job], ["需要", (p) => num(p.need_mib, " MiB")], ["已等", (p) => fmtSecs(p.waited_s)]],
        d.pending, "沒有排隊的大任務"));
  }

  function imagegenPanel(it) {
    const d = it.data || {};
    const states = { idle: "閒置", waiting_gpu: "等顯卡", running: "生圖中" };
    if (!("queued" in d)) return panel("地端生圖", it, h("p", { class: "muted small", text: "沒有資料。" }));
    return panel("地端生圖", it, kv([
      ["狀態", states[d.state] || d.state],
      ["排隊", num(d.queued)],
      ["執行中", num(d.running)],
      ["最近完成（記憶體內）", num(d.done_recent)],
    ]));
  }

  function voxQueuePanel(it) {
    const d = it.data || {};
    if (!d.workers) return panel("VoxLink 轉錄佇列", it, h("p", { class: "muted small", text: d.health ? "服務在線，但讀不到佇列。" : "沒有資料。" }));
    const online = d.workers.filter((w) => w.online).length;
    return panel("VoxLink 轉錄佇列", it,
      kv([["執行中", num(d.running.length)], ["排隊", num(d.waiting_total)], ["即時轉錄", num(d.live)],
        ["Worker 在線", `${online} / ${d.workers.length}`]]),
      h("p", { class: "small" }, h("a", { href: "#/voxlink", text: "看 VoxLink 作業明細 →" })));
  }

  // ── VoxLink 作業 ─────────────────────────────────────────────────
  async function loadVoxlink(section) {
    const res = await api("api/v1/status/voxlink");
    stamp(section, res.now);
    const it = res.items[0];
    const d = it.data || {};
    const statusNames = { queued: "排隊", transcribing: "轉錄中", completed: "完成", needs_review: "待校對", failed: "失敗", uploaded: "已上傳" };
    const parts = [
      h("div", { class: "grid two" },
        panel("服務狀態", it, kv([
          ["健康檢查", d.health ? "正常" : "失敗"],
          ["讀取金鑰", d.token_configured ? "已設定" : "未設定"],
          ["課表快照", d.schedule ? `${fmtTime(d.schedule.imported_at)}・${num(d.schedule.event_count)} 堂` : "—"],
        ])),
        h("div", { class: "panel" }, h("div", { class: "panel-head" }, h("h2", { text: "各狀態筆數" })),
          d.counts && Object.keys(d.counts).length
            ? h("div", { class: "chips" }, Object.entries(d.counts).map(([k, v]) => h("span", { class: "chip" }, statusNames[k] || k, h("small", { text: num(v) }))))
            : h("p", { class: "muted small", text: "沒有資料" }))),
    ];
    if (d.workers) {
      parts.push(
        h("div", { class: "panel mt" }, h("div", { class: "panel-head" }, h("h2", { text: "Worker 心跳" })),
          table([
            ["Worker", (w) => w.worker_id],
            ["在線", (w) => h("span", { class: `tag ${w.online ? "green" : "red"}`, text: w.online ? "在線" : "離線" })],
            ["狀態", (w) => w.state],
            ["心跳", (w) => `${fmtSecs(w.seen_s)}前`],
            ["原因", (w) => w.reason],
            ["裝置", (w) => w.device],
          ], d.workers, "沒有 worker 回報過心跳")),
        h("div", { class: "panel mt" }, h("div", { class: "panel-head" }, h("h2", { text: "執行中" })),
          table([
            ["工作", (r) => h("span", {}, h("strong", { text: r.filename || r.task_id }), h("br"), h("small", { class: "muted", text: r.course_name || "" }))],
            ["進度", (r) => progress(r.progress)],
            ["Worker", (r) => r.worker_id],
            ["開始", (r) => fmtTime(r.started_at)],
            ["第幾次", (r) => r.attempt],
            ["租約", (r) => (r.stale ? h("span", { class: "tag red", text: "逾時" }) : "正常")],
          ], d.running, "沒有正在轉錄的工作")),
        h("div", { class: "panel mt" }, h("div", { class: "panel-head" }, h("h2", { text: `排隊（${num(d.waiting_total)}）` }),
          d.waiting_total > d.waiting.length ? h("span", { class: "muted small", text: `只列前 ${d.waiting.length} 筆` }) : null),
          table([
            ["順位", (r) => r.position],
            ["工作", (r) => h("span", {}, h("strong", { text: r.filename || r.task_id }), h("br"), h("small", { class: "muted", text: r.course_name || "" }))],
            ["第幾次", (r) => r.attempt],
            ["建立", (r) => fmtTime(r.created_at)],
            ["上次錯誤", (r) => r.last_error],
          ], d.waiting, "沒有排隊的工作")),
        h("div", { class: "panel mt" }, h("div", { class: "panel-head" }, h("h2", { text: "最近結束" })),
          table([
            ["工作", (r) => h("span", {}, h("strong", { text: r.filename || r.task_id }), h("br"), h("small", { class: "muted", text: r.course_name || "" }))],
            ["結果", (r) => h("span", { class: `tag ${r.status === "failed" ? "red" : r.status === "completed" ? "green" : "amber"}`, text: statusNames[r.status] || r.status })],
            ["時間", (r) => fmtTime(r.finished_at)],
            ["錯誤", (r) => r.error],
          ], d.recent, "沒有資料")));
    }
    fill($("vxBody"), parts);
  }

  function progress(p) {
    if (!p || !p.total_s) return "—";
    const pct = Math.max(0, Math.min(100, Math.round((p.done_s / p.total_s) * 100)));
    const bar = h("i");
    bar.style.width = `${pct}%`;     // CSSOM 設定不受 CSP 擋
    return h("span", { class: "progress-cell" }, h("span", { class: "progress" }, bar), h("small", { text: `${pct}%` }));
  }

  // ── 主機與營運 ───────────────────────────────────────────────────
  async function loadOps() {
    const res = await api("api/v1/notes");
    const box = $("opsNotes");
    $("opsStamp").textContent = res.updated_at ? `檔案更新 ${fmtTime(res.updated_at)}` : "";
    if (res.status !== "ok") {
      const why = { not_configured: "伺服器沒有設定 OMNIS_ADMIN_NOTES（營運筆記的掛載路徑）。", unreadable: "營運筆記讀不到（檔案不存在或沒有權限）。", too_large: "營運筆記超過 1 MB，不顯示。" };
      fill(box, h("p", { class: "muted", text: why[res.status] || res.status }));
      return;
    }
    // 伺服器用 markdown-it（html=False）轉好：原始 HTML 已跳脫、危險連結已擋；CSP 也不准內嵌腳本
    box.innerHTML = res.html;
    box.querySelectorAll("a[href^='http']").forEach((a) => { a.target = "_blank"; a.rel = "noopener noreferrer"; });
  }

  // ── 權限與稽核 ───────────────────────────────────────────────────
  async function loadAccess() {
    const [who, log] = await Promise.all([api("api/v1/me"), api("api/v1/audit?limit=100")]);
    fill($("accIdentity"), kv([
      ["帳號", who.actor], ["角色", who.role === "admin" ? "管理者" : who.role],
      ["閒置到期", fmtTime(who.idle_expires_at)], ["最晚到期", fmtTime(who.expires_at)],
    ]));
    const results = { ok: "成功", fail: "失敗", rate_limited: "被限流", csrf_rejected: "CSRF 拒絕", fail_not_configured: "失敗（未設密碼）" };
    fill($("accAudit"), table([
      ["時間", (r) => fmtTime(r.ts)],
      ["操作者", (r) => r.actor],
      ["動作", (r) => r.action],
      ["目標", (r) => r.target],
      ["結果", (r) => {
        const ok = r.result === "ok" || /^2\d\d$/.test(r.result);
        return h("span", { class: `tag ${ok ? "green" : "red"}`, text: results[r.result] || r.result });
      }],
      ["IP", (r) => r.ip],
      ["Request ID", (r) => h("code", { text: r.request_id })],
    ], log.items, "還沒有稽核紀錄"));
  }

  // ── 尚未接線的模組：照實寫，不放假數字 ──────────────────────────────
  function renderUnwired() {
    document.querySelectorAll("[data-unwired]").forEach((el) => {
      const u = UNWIRED[el.dataset.unwired];
      fill(el, h("div", { class: "panel unwired-panel" },
        h("div", { class: "panel-head" }, h("h2", { text: "尚未接線" }), h("span", { class: "tag amber", text: "沒有即時資料" })),
        h("p", { class: "muted small", text: "這個模組還沒有資料來源，畫面上不顯示任何數字。接線順序見 專案/OmnisAdmin/README.md。" }),
        h("div", { class: "grid two" },
          h("div", {}, h("h3", { class: "sub", text: "規劃內容" }), h("ul", { class: "plain" }, u.plan.map((t) => h("li", { text: t })))),
          h("div", {}, h("h3", { class: "sub", text: "接線前需要" }), h("ul", { class: "plain" }, u.need.map((t) => h("li", { text: t })))))));
    });
  }

  // ── 選單（分組 mega menu：點擊或滑過打開，Esc 關閉）──────────────────
  function closeMenus(except) {
    document.querySelectorAll(".menu").forEach((m) => {
      if (m === except) return;
      m.querySelector(".menu-btn").setAttribute("aria-expanded", "false");
      m.querySelector(".mega").hidden = true;
    });
  }
  function initMenus() {
    document.querySelectorAll(".menu").forEach((m) => {
      const btn = m.querySelector(".menu-btn");
      const mega = m.querySelector(".mega");
      let timer = null;
      const open = () => { closeMenus(m); btn.setAttribute("aria-expanded", "true"); mega.hidden = false; };
      btn.addEventListener("click", () => (mega.hidden ? open() : closeMenus()));
      m.addEventListener("mouseenter", () => { clearTimeout(timer); timer = setTimeout(open, 120); });
      m.addEventListener("mouseleave", () => { clearTimeout(timer); timer = setTimeout(() => closeMenus(), 200); });
    });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeMenus(); });
    document.addEventListener("click", (e) => { if (!e.target.closest(".menu")) closeMenus(); });
  }

  // ── 啟動 ─────────────────────────────────────────────────────────
  async function init() {
    initMenus();
    initRegistryFilters();
    renderUnwired();
    document.querySelectorAll("[data-refresh]").forEach((b) => b.addEventListener("click", load));
    $("logoutBtn").addEventListener("click", async () => {
      try {
        await api("api/v1/logout", { method: "POST" });
      } catch (e) { /* 已過期也一樣回登入頁 */ }
      location.replace("login");
    });
    me = await api("api/v1/me");
    $("actorName").textContent = me.actor;
    $("avatar").textContent = (me.actor || "A").slice(0, 1).toUpperCase();
    window.addEventListener("hashchange", () => setModule(route()));
    setModule(route());
    // 即時模組每 15 秒更新一次（伺服器端也快取 15 秒）；分頁在背景就不打
    setInterval(() => {
      if (!document.hidden && MODULES[current].live && Date.now() - lastLoaded > 14000) load();
    }, 5000);
  }

  init().catch((e) => { if (e.message !== "需要登入") toast(`啟動失敗：${e.message}`, "error"); });
})();
