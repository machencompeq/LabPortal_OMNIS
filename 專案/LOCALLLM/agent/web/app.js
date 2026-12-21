/* OMNIS 地端 LLM 的對話頁。純 JavaScript，不需要建置。
   所有來自伺服器或模型的文字都先經過 esc()，再放進畫面。 */
(() => {
  "use strict";
  const $ = (s, root = document) => root.querySelector(s);
  const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const PATHS = {
    menu: "M4 6h16M4 12h16M4 18h16", plus: "M12 5v14M5 12h14", up: "M12 19V5M6 11l6-6 6 6", stop: "M7 7h10v10H7z", x: "M6 6l12 12M18 6L6 18",
    folder: "M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z", pin: "M9 4h6l-1 6 3 3H7l3-3zM12 13v7",
    tool: "M14.5 6.5a4 4 0 0 0-5 5L4 17l3 3 5.5-5.5a4 4 0 0 0 5-5l-2.5 2.5-2.5-2.5z", key: "M15 9a4 4 0 1 0-3.9 4L13 15h2v2h2v2h3v-3l-5.1-5.1", image: "M4 5h16v14H4zM4 16l5-5 4 4 2-2 5 5M15 9h.01", out: "M10 5H5v14h5M14 8l4 4-4 4M18 12H9",
    globe: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18", more: "M5 12h.01M12 12h.01M19 12h.01", chart: "M5 20V10M12 20V4M19 20v-7",
  };
  const icon = (n) => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${PATHS[n]}"/></svg>`;
  const EFFECT = { read: ["只讀", "ok"], propose: ["提案", ""], write: ["會改檔，要核准", "warn"], exec: ["跑指令，要核准", "warn"], network: ["連外，要核准", "warn"], web: ["連網，只讀公開網頁", "ok"] };
  const pill = (text, kind = "") => `<span class="pill ${kind}">${esc(text)}</span>`;

  const S = { me: null, projects: [], agents: [], models: [], online: true, sessions: [], box: null, project: "", session: "", agent: "ask", model: "auto",
              tasks: [], images: [], live: null, web: false, find: "", folded: innerWidth < 820, draft: "" };

  async function api(path, opt = {}) {
    const r = await fetch("api/" + path, { method: opt.method || "GET", headers: opt.body ? { "Content-Type": "application/json" } : {}, body: opt.body && JSON.stringify(opt.body) });
    const data = r.status === 204 ? {} : await r.json().catch(() => ({}));
    if (r.status === 401 && path !== "login") { S.me = null; close(); login(); throw new Error("請重新登入"); }
    if (!r.ok) throw new Error(data.error?.message || (r.status === 422 ? "欄位格式不對" : `伺服器回應 ${r.status}`));
    return data;
  }
  let toastTimer;
  function toast(text) { const t = $("#toast"); t.textContent = text; t.hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => (t.hidden = true), 3500); }
  const guard = (fn) => async (...a) => { try { return await fn(...a); } catch (e) { toast(e.message); } };

  // ── 登入 ─────────────────────────────────────────────
  function login(err = "") {
    stopLive();
    $("#app").innerHTML = `<form class="login"><h1>OMNIS</h1><p>貼上你的 OMNIS 金鑰登入。還沒有的話，請負責人把你加進名單。</p>
      <label>金鑰<input type="password" name="key" autocomplete="current-password" required autofocus placeholder="omnis_…"></label>
      <label class="check"><input type="checkbox" name="remember" checked> 在這台電腦保持登入，30 天沒來才需要再登入</label>
      <div class="err" role="alert">${esc(err)}</div><button class="btn main">登入</button>
      <p class="muted">公用電腦不要勾「記住我」。金鑰不會存在瀏覽器裡。</p></form>`;
    $(".login").onsubmit = async (e) => {
      e.preventDefault();
      const f = new FormData(e.target);
      try { await api("login", { method: "POST", body: { key: f.get("key"), remember: !!f.get("remember") } }); await boot(); }
      catch (x) { login(x.message); }
    };
  }

  // ── 主畫面 ───────────────────────────────────────────
  async function boot() {
    S.me = await api("me");
    const [projects, agents, models, sessions, box] = await Promise.all(["projects", "agents", "models", "sessions", "tools"].map((p) => api(p)));
    Object.assign(S, { projects, agents, sessions, box, models: models.models, online: models.online });
    const want = location.hash.slice(1);
    const ses = sessions.find((s) => s.id === want);
    if (ses) return openSession(ses.id);
    S.project = projects.find((p) => p.pinned)?.name || "";
    draw();
  }

  const canWeb = () => !!S.projects.find((p) => p.name === S.project)?.web;
  const webOn = () => S.web && canWeb();

  function sideHTML() {
    const rows = S.projects.map((p) => {
      const on = p.name === S.project;
      const list = on ? S.sessions.filter((s) => s.project === p.name && s.title.toLowerCase().includes(S.find.trim().toLowerCase())).slice(0, 30).map((s) =>
        `<button class="sess ${s.id === S.session ? "on" : ""}" data-do="session" data-v="${esc(s.id)}" title="${esc(s.title)}"><span>${esc(s.title)}</span></button>`).join("") : "";
      return `<div class="proj ${on ? "on" : ""}"><button class="name" data-do="project" data-v="${esc(p.name)}">${icon("folder")}<span>${esc(p.name)}</span>${p.industry ? pill("產學") : ""}</button>
        <button class="icon pin" data-do="pin" data-v="${esc(p.name)}" aria-pressed="${p.pinned}" aria-label="置頂 ${esc(p.name)}">${icon("pin")}</button></div>${list}`;
    }).join("");
    return `<nav class="side" aria-label="專案與工作階段">
      <button class="nav" data-do="new">${icon("plus")}新增工作階段</button>
      <input class="find" id="find" type="search" aria-label="搜尋工作階段" placeholder="搜尋工作階段" value="${esc(S.find)}">
      <button class="nav" data-do="toolbox">${icon("tool")}工具箱</button>
      <button class="nav" data-do="keys">${icon("key")}我的金鑰</button>
      <button class="nav" data-do="usage">${icon("chart")}用量</button>
      <div class="sec">專案</div><div class="list">${rows || '<p class="muted">還沒有你能用的專案，請負責人在 projects.json 加上。</p>'}</div>
      <div class="me"><span class="av">${esc(S.me.name[0] || "?")}</span><div><b>${esc(S.me.name)}</b><br><span class="muted">${esc(S.me.handle)}，等級 ${esc(S.me.level)}</span></div><span class="sp"></span>
      <button class="icon" data-do="logout" aria-label="登出" title="登出">${icon("out")}</button></div></nav>`;
  }

  function draw() {
    const agent = S.agents.find((a) => a.id === S.agent) || S.agents[0];
    const opt = (v, text, now, off) => `<option value="${esc(v)}" ${v === now ? "selected" : ""} ${off ? "disabled" : ""}>${esc(text)}</option>`;
    const models = opt("auto", "自動選模型", S.model) + S.models.map((m) =>
      opt(m.id, m.label + (m.ready === false ? "（還沒裝）" : ""), S.model, m.ready === false) + (m.vision ? "" : opt(m.id + "-think", m.label + "，深思", S.model, m.ready === false))).join("");
    $("#app").innerHTML = `<div class="shell ${S.folded ? "folded" : ""}">
      <header class="bar"><button class="icon" data-do="fold" aria-label="顯示或收合側欄">${icon("menu")}</button><b>OMNIS</b><span class="muted">${esc(S.project || "還沒選專案")}</span>${S.session ? `<button class="icon" data-do="more" aria-label="改名、匯出、刪除這個工作階段" title="改名、匯出、刪除">${icon("more")}</button>` : ""}<span class="sp"></span>
        ${S.online ? "" : pill("連不到模型服務", "bad")}<a href="/">回 Portal</a></header>
      <div class="body">${sideHTML()}<main class="main"><div class="scroll"><div class="thread" id="thread"></div></div>
        <form class="compose" id="compose"><div class="pop" id="pop" hidden></div><div class="box"><div class="thumbs" id="thumbs"></div>
          <textarea id="text" rows="1" aria-label="訊息" placeholder="問什麼都可以，打 / 選 Skill，可以貼圖片"></textarea>
          <div class="tools"><button type="button" class="icon" data-do="image" aria-label="加圖片" title="加圖片">${icon("image")}</button><input type="file" id="file" accept="image/png,image/jpeg,image/webp" multiple hidden>
            <select id="agent" aria-label="Agent" title="${esc(agent?.description)}">${S.agents.map((a) => opt(a.id, a.name, S.agent)).join("")}</select>
            <select id="model" aria-label="模型">${models}</select>
            <button type="button" class="toggle" data-do="web" aria-pressed="${webOn()}" ${canWeb() ? "" : "disabled"} title="${esc(canWeb() ? `打開後可以查公開網頁（${S.box.web_source}）。搜尋的關鍵字會送到外面。` : S.project ? "這個專案沒有開放連網" : "先選專案")}">${icon("globe")}連網</button><span class="sp"></span>
            <button class="icon send" id="send" aria-label="送出"></button></div></div></form></main></div></div>`;
    const t = $("#text");
    t.value = S.draft;
    t.oninput = () => { S.draft = t.value; grow(); slash(); };
    t.onkeydown = keys;
    t.onpaste = (e) => { const f = [...e.clipboardData.files]; if (f.length) { e.preventDefault(); addImages(f); } };
    $("#file").onchange = (e) => addImages([...e.target.files]);
    $("#agent").onchange = (e) => { S.agent = e.target.value; e.target.title = S.agents.find((a) => a.id === S.agent).description; };
    $("#model").onchange = (e) => (S.model = e.target.value);
    $("#find").oninput = (e) => { S.find = e.target.value; const at = e.target.selectionStart; S.draft = t.value; draw(); const f = $("#find"); f.focus(); f.setSelectionRange(at, at); };
    $("#compose").onsubmit = (e) => { e.preventDefault(); busy() ? cancel() : send(); };
    thread(true); thumbs(); grow();
    if (innerWidth > 820) t.focus();
  }
  function grow() { const t = $("#text"); if (t) { t.style.height = "auto"; t.style.height = t.scrollHeight + "px"; } }
  const last = () => S.tasks[S.tasks.length - 1];
  const busy = () => ["queued", "running"].includes(last()?.status);

  // ── 對話內容 ─────────────────────────────────────────
  function inline(t) {
    return esc(t).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>");
  }
  function markdown(src) {
    const out = [];
    let list = "", para = [];
    const flush = () => { if (para.length) out.push(`<p>${para.join("<br>")}</p>`); para = []; if (list) out.push(`</${list}>`); list = ""; };
    String(src).split(/(```[\s\S]*?(?:```|$))/).forEach((part) => {
      if (part.startsWith("```")) { flush(); out.push(`<pre><code>${esc(part.replace(/^```[^\n]*\n?/, "").replace(/```$/, ""))}</code></pre>`); return; }
      part.split("\n").forEach((line) => {
        const h = line.match(/^#{1,6} (.*)/), li = line.match(/^\s*(?:([-*])|(\d+)\.) (.*)/);
        if (h) { flush(); out.push(`<h3>${inline(h[1])}</h3>`); }
        else if (li) {
          const kind = li[1] ? "ul" : "ol";
          if (list !== kind) { flush(); out.push(kind === "ol" ? `<ol start="${Number(li[2])}">` : "<ul>"); list = kind; }
          out.push(`<li>${inline(li[3])}</li>`);
        } else if (!line.trim()) flush();
        else { if (list) flush(); para.push(inline(line)); }
      });
    });
    flush();
    return out.join("");
  }
  const NAMES = { web_search: "搜尋網路", web_fetch: "讀網頁" };
  const short = (args) => { const v = args?.path || args?.query || args?.url || args?.name || args?.id || args?.status || ""; return v ? `：${v}` : ""; };
  function viewHTML(v) {
    const rows = v.kind !== "diff" ? `<span>${esc(v.body)}</span>` : v.body.split("\n").filter((l) => !/^(---|\+\+\+) /.test(l)).map((l) =>
      `<span class="${l[0] === "+" ? "add" : l[0] === "-" ? "del" : l.startsWith("@@") ? "hunk" : ""}">${esc(l) || " "}</span>`).join("");
    return `<div class="view"><b>${esc(v.title)}</b><pre>${rows}</pre></div>`;
  }
  // 參考來源由程式列出真的讀過的網頁，不是模型自己寫的
  function sourcesHTML(steps) {
    const seen = new Map();
    for (const s of steps) {
      const m = s.name === "web_fetch" && s.ok && String(s.text).match(/^標題：(.*)\n網址：(https?:\/\/\S+)/);
      if (m && !seen.has(m[2])) seen.set(m[2], m[1]);
    }
    if (!seen.size) return "";
    return `<div class="sources"><b>讀過的網頁</b><ol>${[...seen].map(([url, title]) => `<li><a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(title)}</a> <span class="muted">${esc(new URL(url).hostname)}</span></li>`).join("")}</ol></div>`;
  }
  function taskHTML(t) {
    const steps = [], notes = [];
    let model = "";
    for (const e of t.events || []) {
      if (e.event === "model") model = `${e.auto ? "自動選了" : "使用"} ${S.models.find((m) => m.id === e.model)?.label || e.model}${e.think ? "，深思" : ""}。${e.auto ? e.why + "。" : ""}`;
      if (e.event === "tool_start") steps.push({ ...e, run: true });
      if (e.event === "tool_end") { const i = steps.findIndex((s) => s.id === e.id); i < 0 ? steps.push(e) : (steps[i] = e); }
      if (e.event === "nudge" || e.event === "retry") notes.push(e.text);
      if (e.event === "decision") steps.push({ name: e.decision === "approve" ? `${e.by} 核准了` : `${e.by} 拒絕了${e.note ? "：" + e.note : ""}`, plain: true });
    }
    const stepHTML = steps.map((s) => s.plain ? `<details open><summary>${esc(s.name)}</summary></details>`
      : `<details><summary>${s.run ? "執行中" : s.ok ? "完成" : `<span class="no">${s.denied ? "被擋下" : "沒成功"}</span>`} ${esc(NAMES[s.name] || s.name)}${esc(short(s.args))}</summary><pre>${esc(s.text || JSON.stringify(s.args))}</pre></details>`).join("");
    let tail = "";
    if (t.status === "queued" || (t.status === "running" && !t.partial)) tail = `<div class="note wait">${esc(t.eta_text || (t.status === "queued" ? "排隊中" : "思考中"))}</div>`;
    if (t.status === "failed" || t.status === "needs_review") tail = `<div class="note bad">${esc(t.error_hint)}</div>`;
    if (t.status === "cancelled") tail = '<div class="note">已取消。</div>';
    if (t.status === "waiting_approval") {
      const items = t.pending.items;
      tail = `<div class="ask"><h3>要你核准才會執行</h3><span class="muted">${items.map((i) => esc(`${i.tool}（${EFFECT[i.effect][0].split("，")[0]}，來源：${i.source}）`)).join("、")}</span>
        ${items.map((i) => viewHTML(i.view)).join("")}
        <div class="row"><button class="btn main" data-do="approve" data-v="${esc(t.task_id)}">核准並執行</button><input id="why" aria-label="拒絕的理由" placeholder="不同意的話，可以寫理由"><button class="btn danger" data-do="reject" data-v="${esc(t.task_id)}">拒絕</button></div></div>`;
    }
    const body = t.status === "running" ? t.partial : t.answer;
    return `<div class="user">${esc(t.input)}${t.shown?.length ? `<br><span class="muted">附了 ${t.shown.length} 張圖</span>` : ""}</div>
      <div class="bot"><div class="line">${esc(model)}${t.web ? "這次有連網。" : ""}</div>${stepHTML ? `<div class="steps">${stepHTML}</div>` : ""}${body ? markdown(body) : ""}${sourcesHTML(steps)}${tail}
      ${t.status === "done" ? `<div class="line">讀入 ${t.tokens.in} token，回答 ${t.tokens.out} token${t.denied ? `，擋下 ${t.denied} 次越權` : ""}</div>` : ""}</div>`;
  }
  function thread(jump) {
    const box = $("#thread"), sc = $(".scroll");
    if (!box) return;
    const stick = jump || sc.scrollHeight - sc.scrollTop - sc.clientHeight < 80;
    if (S.tasks.length) {
      const why = $("#why")?.value, open = new Set([...box.querySelectorAll("details")].map((d, i) => (d.open ? i : -1)));
      box.innerHTML = S.tasks.map(taskHTML).join("");
      box.querySelectorAll("details").forEach((d, i) => { if (open.has(i)) d.open = true; });
      if (why && $("#why")) $("#why").value = why;
    } else {
      const tips = { ask: ["這個專案在做什麼？", "排隊的程式寫在哪裡？"], build: ["幫我檢查最近改的檔案", "/omnis-new-tool 我想加一個工具"], ops: ["現在哪些應用能用？", "今晚有什麼排程？"] }[S.agent] || [];
      box.innerHTML = S.project ? `<div class="empty"><h2>要在「${esc(S.project)}」做什麼？</h2><p class="muted">${esc(S.agents.find((a) => a.id === S.agent)?.description)}</p><div class="tips">${tips.map((x) => `<button class="btn" data-do="tip" data-v="${esc(x)}">${esc(x)}</button>`).join("")}</div></div>`
        : '<div class="empty"><h2>先選一個專案</h2><p class="muted">對話紀錄、能讀的檔案和權限都跟著專案走。</p><div class="tips"><button class="btn main" data-do="pick">選專案</button></div></div>';
    }
    const b = $("#send");
    b.innerHTML = icon(busy() ? "stop" : "up");
    b.setAttribute("aria-label", busy() ? "停止" : "送出");
    if (stick) sc.scrollTop = sc.scrollHeight;
  }

  // ── 送出與接收 ───────────────────────────────────────
  const send = guard(async () => {
    const text = S.draft.trim();
    if (!S.project) return pick();
    if (!text) return;
    if (last()?.status === "waiting_approval") return toast("先決定上面那個動作要不要核准。");
    const shown = S.images;
    const t = await api(`agents/${S.agent}/run`, { method: "POST", body: { project: S.project, input: text, model: S.model, session: S.session, images: shown, web: webOn() } });
    S.draft = ""; S.images = [];
    const fresh = !S.session;
    S.session = t.session;
    history.replaceState(null, "", "#" + t.session);
    S.tasks.push({ ...t, events: [], partial: "", shown });
    if (fresh) S.sessions = await api("sessions");
    draw();
    follow(last());
  });
  function stopLive() { S.live?.close(); S.live = null; }
  function follow(t) {
    stopLive();
    t.events = []; t.partial = "";
    const src = (S.live = new EventSource(`api/tasks/${t.task_id}/events`));
    let due = false;
    const paint = () => { if (!due) { due = true; requestAnimationFrame(() => { due = false; if (S.tasks.includes(t)) thread(); }); } };
    src.onopen = () => { t.events = []; t.partial = ""; };          // 重新連線時伺服器會整段重播
    src.onmessage = (m) => {
      const e = JSON.parse(m.data);
      if (e.event === "end") { Object.assign(t, e.task, { partial: "" }); src.close(); return paint(); }
      if (e.event === "token") { t.partial += e.text; t.status = "running"; return paint(); }
      t.events.push(e);
      if (e.event === "running") { t.status = "running"; t.eta_text = ""; t.partial = ""; }
      if (e.event === "gpu_wait") t.eta_text = e.text;
      if (e.event === "tool_start" || e.event === "nudge") { t.partial = ""; t.eta_text = ""; }
      paint();
    };
  }
  const cancel = guard(async () => { const t = last(); Object.assign(t, await api(`tasks/${t.task_id}/cancel`, { method: "POST" }), { partial: "" }); stopLive(); thread(); });
  const decide = guard(async (id, decision) => {
    const t = S.tasks.find((x) => x.task_id === id), note = $("#why")?.value || "";
    Object.assign(t, await api(`tasks/${id}/approve`, { method: "POST", body: { decision, note: decision === "reject" ? note : "" } }));
    thread(); follow(t);
  });
  const openSession = guard(async (id) => {
    stopLive();
    const s = await api("sessions/" + id);
    Object.assign(S, { session: id, project: s.project, agent: s.agent, tasks: s.tasks, folded: innerWidth < 820 });
    history.replaceState(null, "", "#" + id);
    draw();
    if (busy()) follow(last());
  });
  function fresh(project) {
    stopLive();
    Object.assign(S, { session: "", tasks: [], project: project ?? S.project });
    history.replaceState(null, "", location.pathname);
    draw();
  }

  // ── 圖片與 / 選單 ────────────────────────────────────
  async function addImages(files) {
    for (const f of files.slice(0, 4 - S.images.length)) {
      if (!/^image\/(png|jpeg|webp)$/.test(f.type)) { toast("圖片只收 PNG、JPEG、WebP"); continue; }
      // 縮到長邊 1280，送得快，也不會吃光模型的上下文
      const bmp = await createImageBitmap(f), k = Math.min(1, 1280 / Math.max(bmp.width, bmp.height));
      const c = Object.assign(document.createElement("canvas"), { width: Math.round(bmp.width * k), height: Math.round(bmp.height * k) });
      c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
      S.images.push(c.toDataURL("image/jpeg", 0.85));
    }
    thumbs();
  }
  function thumbs() { const b = $("#thumbs"); b.hidden = !S.images.length; b.innerHTML = S.images.map((s, i) => `<button type="button" data-do="unimage" data-v="${i}" title="點一下移除"><img src="${s}" alt="第 ${i + 1} 張附圖，點一下移除"></button>`).join(""); }
  let slashAt = 0;
  function slash() {
    const p = $("#pop"), m = S.draft.match(/^\/([\w-]*)$/);
    const hit = m ? S.box.skills.filter((s) => s.enabled && s.id.includes(m[1])) : [];
    p.hidden = !hit.length;
    slashAt = Math.min(slashAt, Math.max(0, hit.length - 1));
    p.innerHTML = hit.map((s, i) => `<button type="button" class="${i === slashAt ? "on" : ""}" data-do="skill" data-v="${esc(s.id)}"><b>/${esc(s.id)}</b><span>${esc(s.description)}</span></button>`).join("");
  }
  function keys(e) {
    if (e.isComposing) return;                                    // 注音還在選字，Enter 不送出
    const p = $("#pop");
    if (!p.hidden) {
      const n = p.children.length;
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); slashAt = (slashAt + (e.key === "ArrowDown" ? 1 : n - 1)) % n; return slash(); }
      if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); return p.children[slashAt].click(); }
      if (e.key === "Escape") { p.hidden = true; return; }
    }
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); if (!busy()) send(); }
  }

  // ── 對話框 ───────────────────────────────────────────
  let back = null;
  function dialog(title, body, tabs = "") {
    back = back || document.activeElement;
    $("#modal").innerHTML = `<div class="veil"><div class="dlg" role="dialog" aria-modal="true" aria-label="${esc(title)}"><header><h2>${esc(title)}</h2><button class="icon" data-do="close" aria-label="關閉">${icon("x")}</button></header>${tabs}<div class="in">${body}</div></div></div>`;
    ($(".dlg input:not(:disabled), .dlg .in button") || $(".dlg button")).focus();
  }
  function close() { $("#modal").innerHTML = ""; back?.isConnected && back.focus(); back = null; }
  function pick() {
    dialog("選擇專案", S.projects.map((p) => `<button class="nav" data-do="project" data-v="${esc(p.name)}">${icon("folder")}<span>${esc(p.name)}</span><span class="sp"></span>${p.pinned ? pill("置頂") : ""}${p.industry ? pill("產學，不連外") : ""}${pill("最高 " + p.level_max)}</button>`).join("") || "<p>還沒有你能用的專案。</p>");
  }
  let tab = "mcp";
  function toolbox() {
    const b = S.box, lock = S.me.admin ? "" : "disabled";
    const sw = (kind, id, on, off) => `<input type="checkbox" class="switch" role="switch" data-kind="${kind}" data-id="${esc(id)}" aria-label="開關 ${esc(id)}" ${on ? "checked" : ""} ${off || lock}>`;
    const tags = (list) => (list.length ? `<div class="tags">${list.map((t) => pill(t.name || t, t.effect ? EFFECT[t.effect][1] : "")).join("")}</div>` : "");
    const item = (head, desc, more, control = "") => `<div class="item"><div><b>${head}</b><p>${esc(desc)}</p>${more}</div>${control}</div>`;
    const body = {
      mcp: () => b.mcp.map((m) => item(`${esc(m.name)} ${pill(m.state, m.state === "已連線" ? "ok" : m.state === "連不上" ? "bad" : "")}`, m.description, (m.error ? `<p class="note bad">${esc(m.error)}</p>` : "") + tags(m.tools), sw("mcp", m.name, m.enabled, m.from && "disabled"))).join("") || "<p>沒有設定 MCP 伺服器。管理者在 mcp.json 加上。</p>",
      plugin: () => b.plugins.map((p) => item(`${esc(p.name)} <span class="muted">${esc(p.version)}</span>`, p.description, (p.error ? `<p class="note bad">載入失敗：${esc(p.error)}</p>` : "") + tags([...p.tools, ...p.skills.map((s) => "Skill " + s), ...(p.hooks ? [`${p.hooks} 個掛勾`] : [])]), sw("plugin", p.name, p.enabled, p.error && "disabled"))).join("") || "<p>沒有外掛。管理者把資料夾放進 plugins。</p>",
      skill: () => b.skills.map((s) => item(`/${esc(s.id)}`, s.description, tags([s.source, `${s.risk}風險：${s.risk_why.join("、")}`, ...s.files]), sw("skill", s.id, s.enabled))).join("") + (b.skill_errors || []).map((e) => `<p class="note bad">${esc(e.id)} 沒有載入：${esc(e.error)}</p>`).join("") || "<p>沒有 Skill。</p>",
      tool: () => b.tools.map((t) => item(`<code>${esc(t.name)}</code>`, t.description, `<div class="tags">${pill(EFFECT[t.effect][0], EFFECT[t.effect][1])}${pill(t.source)}</div>`)).join(""),
    }[tab]();
    const names = { mcp: "MCP 伺服器", plugin: "外掛", skill: "Skills", tool: "全部工具" };
    dialog("工具箱", (lock && tab !== "tool" ? '<p class="muted">只有管理者能開關。</p>' : "") + body,
      `<div class="tabs" role="tablist">${Object.entries(names).map(([k, v]) => `<button role="tab" aria-selected="${k === tab}" data-do="tab" data-v="${k}">${v}</button>`).join("")}</div>`);
  }
  const day = (s) => (s ? new Date(s * 1000).toLocaleDateString("zh-TW") : "還沒用過");
  const myKeys = guard(async (made = "") => {
    const { keys: list, apps } = await api("keys");
    dialog("我的金鑰", `<p class="muted">名稱依序是：成員代號、應用、用途。登入用的那把可以用在所有應用，不必另外申請。</p>
      ${made ? `<div class="newkey"><b>新的金鑰，只顯示這一次</b><code>${esc(made)}</code><button class="btn" data-do="copy" data-v="${esc(made)}">複製</button></div>` : ""}
      <form class="form" id="mk"><label>給哪個應用<select name="app">${Object.entries(apps).map(([k, v]) => `<option value="${k}" ${k === "llm" ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
        <label>用途代號<input name="purpose" required pattern="[a-z0-9][a-z0-9\\-]{0,19}" placeholder="例如 opencode-nb" title="小寫英數與連字號，最多 20 個字"></label><button class="btn main">發新的</button></form>
      ${list.map((k) => `<div class="item"><div><code>${esc(k.label)}</code><p>${esc(k.app_name)}，等級 ${esc(k.level)}，到期 ${day(k.expires)}，上次使用 ${day(k.used)}</p></div>${k.revoked ? pill("已撤銷", "bad") : `<button class="btn danger" data-do="revoke" data-v="${esc(k.id)}">撤銷</button>`}</div>`).join("")}`);
    $("#mk").onsubmit = guard(async (e) => { e.preventDefault(); const f = new FormData(e.target); myKeys((await api("keys", { method: "POST", body: { app: f.get("app"), purpose: f.get("purpose") } })).key); });
  });

  // ── 工作階段與用量 ───────────────────────────────────
  const title = () => S.sessions.find((s) => s.id === S.session)?.title || "";
  function more() {
    dialog("這個工作階段", `<form class="form one" id="rn"><label>名稱<input name="title" required maxlength="40" value="${esc(title())}"></label><button class="btn main">改名</button></form>
      <div class="item"><div><b>匯出</b><p>把問題、答案和讀過的網頁存成 Markdown 檔。</p></div><button class="btn" data-do="export">匯出</button></div>
      <div class="item"><div><b>刪除</b><p>問題、答案和過程都會刪掉，救不回來。只留下用量數字。</p></div><button class="btn danger" data-do="drop">刪除</button></div>`);
    $("#rn").onsubmit = guard(async (e) => { e.preventDefault(); await api("sessions/" + S.session, { method: "PUT", body: { title: new FormData(e.target).get("title") } }); S.sessions = await api("sessions"); close(); draw(); });
  }
  function exportMd() {
    const text = [`# ${title()}`, `專案：${S.project}`, ...S.tasks.flatMap((t) => {
      const pages = (t.events || []).filter((e) => e.event === "tool_end" && e.name === "web_fetch" && e.ok).map((e) => String(e.text).match(/^標題：(.*)\n網址：(\S+)/)).filter(Boolean);
      return ["## 問", t.input, "## 答", t.answer || t.error_hint || "（沒有答案）", ...(pages.length ? ["讀過的網頁：\n\n" + [...new Set(pages.map((m) => `- ${m[1]}：${m[2]}`))].join("\n")] : [])];
    })].join("\n\n") + "\n";
    const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(new Blob([text], { type: "text/markdown" })), download: title().replace(/[\\/:*?"<>|]/g, "_") + ".md" });
    a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  const usage = guard(async () => {
    const { days, rows } = await api("usage"), n = (v) => Number(v || 0).toLocaleString("zh-TW");
    dialog("用量", `<p class="muted">最近 ${n(days)} 天${S.me.admin ? "，所有成員" : "，只有你自己的"}。</p>` + (rows.length ? `<div class="tw"><table><thead><tr><th>成員</th><th>次數</th><th>讀入 token</th><th>回答 token</th><th>連網</th><th>失敗</th><th>擋下越權</th></tr></thead><tbody>${rows.map((r) =>
      `<tr><td>${esc(r.owner)}</td><td>${n(r.tasks)}</td><td>${n(r.tokens_in)}</td><td>${n(r.tokens_out)}</td><td>${n(r.web)}</td><td>${n(r.failed)}</td><td>${n(r.denied)}</td></tr>`).join("")}</tbody></table></div>` : "<p>還沒有用過。</p>"));
  });

  // ── 事件 ─────────────────────────────────────────────
  const DO = {
    fold: () => { S.folded = !S.folded; $(".shell").classList.toggle("folded", S.folded); },
    new: () => fresh(), session: openSession, pick, close, more, usage, export: exportMd, toolbox: guard(async () => { S.box = await api("tools"); toolbox(); }), keys: () => myKeys(),
    project: (v) => { close(); S.folded = innerWidth < 820; fresh(v); },
    pin: guard(async (v) => { const p = S.projects.find((x) => x.name === v); await api(`projects/${encodeURIComponent(v)}/pin`, { method: "PUT", body: { pinned: !p.pinned } }); S.projects = await api("projects"); draw(); }),
    image: () => $("#file").click(), unimage: (v) => { S.images.splice(Number(v), 1); thumbs(); },
    web: (v, b) => { S.web = !S.web; b.setAttribute("aria-pressed", webOn()); $("#text").focus(); },
    drop: guard(async () => { if (!confirm(`刪除「${title()}」？刪掉救不回來。`)) return; await api("sessions/" + S.session, { method: "DELETE" }); S.sessions = await api("sessions"); close(); fresh(); }),
    tip: (v) => { S.draft = $("#text").value = v; grow(); $("#text").focus(); },
    skill: (v) => { S.draft = $("#text").value = `/${v} `; $("#pop").hidden = true; $("#text").focus(); },
    approve: (v) => decide(v, "approve"), reject: (v) => decide(v, "reject"), tab: (v) => { tab = v; toolbox(); },
    copy: guard(async (v) => { await navigator.clipboard.writeText(v); toast("已複製"); }),
    revoke: guard(async (v) => { if (!confirm("撤銷後，正在用這把金鑰的程式會立刻連不上。要撤銷嗎？")) return; await api("keys/" + v, { method: "DELETE" }); myKeys(); }),
    logout: guard(async () => { await api("logout", { method: "POST" }); Object.assign(S, { me: null, session: "", tasks: [], draft: "" }); history.replaceState(null, "", location.pathname); login(); }),
  };
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-do]");
    if (b) return DO[b.dataset.do](b.dataset.v, b);
    if (e.target.classList.contains("veil")) close();
  });
  document.addEventListener("change", guard(async (e) => {
    const { kind, id } = e.target.dataset || {};
    if (!kind) return;
    try { S.box = await api(`tools/${kind}/${encodeURIComponent(id)}`, { method: "PUT", body: { enabled: e.target.checked } }); } finally { toolbox(); }
  }));
  document.addEventListener("keydown", (e) => {
    const dlg = $(".dlg");
    if (!dlg) return;
    if (e.key === "Escape") return close();
    if (e.key !== "Tab") return;
    const all = [...dlg.querySelectorAll("button, input, select")].filter((x) => !x.disabled), a = all[0], z = all[all.length - 1];
    if (e.shiftKey && document.activeElement === a) { e.preventDefault(); z.focus(); } else if (!e.shiftKey && document.activeElement === z) { e.preventDefault(); a.focus(); }
  });

  boot().catch((e) => { if (S.me) { $("#app").innerHTML = `<p class="boot">${esc(e.message)}</p>`; } });
})();
