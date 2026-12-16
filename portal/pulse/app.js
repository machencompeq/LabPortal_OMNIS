/* Pulse：地端 LLM 子系統的前台（規格見 designs/pulse-llm-ui/，實作說明見 專案/LOCALLLM/docx/Pulse介面實作說明.md）。
   原則：有真資料才顯示數字；還沒有後台的功能寫「尚未接上」，不放假資料。?demo=1 才會顯示設計稿的示範內容。 */
(() => {
  "use strict";
  const L = window.PulseLib, { esc } = L;
  const DEMO = new URLSearchParams(location.search).has("demo") ? window.PULSE_DEMO : null;
  const $ = (s, r = document) => r.querySelector(s);
  const VOX = "/voxlink/api/v1";
  const SYSTEM = "你是實驗室的助理，用繁體中文（台灣用語）回答，先講結論。你本身不會產生圖片；使用者想生圖時，請他到 OMNIS 對話（Portal 主選單「OMNIS 對話」），打開輸入框裡的「生圖」開關，再輸入想要的畫面描述送出，由實驗室的地端生圖模型產生。";
  const NOT_YET = "尚未接上";

  /* ── 偏好：只存在這台瀏覽器。金鑰跟 Portal 對話共用同一個位置，輸入一次就好 ── */
  const KEY = "omnis.chat.TOOL-01.key";
  const mem = {};
  const get = k => { if (DEMO) return mem[k] ?? ""; try { return localStorage.getItem(k) || ""; } catch { return mem[k] || ""; } };
  const put = (k, v) => { mem[k] = v; if (DEMO) return; try { v ? localStorage.setItem(k, v) : localStorage.removeItem(k); } catch {} };

  const DEFAULT_MODEL = "qwen3:14b";
  const MODELS = [
    { id: "qwen3:14b", good: "中文對話、整理筆記、摘要" },
    { id: "gemma4:12b", good: "看圖片、投影片照片、板書", vision: true },
    { id: "gpt-oss:20b", good: "推理、英文、寫程式", off: "維修中，暫時不能選" },
  ];

  const narrow = matchMedia("(max-width:760px)");
  const S = {
    page: "", arg: "", model: "", slim: narrow.matches || get("pulse.side") === "slim",
    pop: "", svcFilter: "all", svcQuery: "", chatQuery: "", lane: "llm", schFilter: "all", draft: "",
    files: [], pics: [], runs: new Map(), used: {}, toasts: [], code: "", codeDir: "", codeOn: false, approved: false, deploy: false,
    tools: Object.fromEntries((DEMO?.tools || []).map(t => [t[0], t[3]])),
    conn: Object.fromEntries((DEMO?.connectors || []).map(c => [c[1], !!c[3]])),
    plug: Object.fromEntries((DEMO?.plugins || []).map(c => [c[1], !!c[3]])),
  };
  let convs = [], probe = { chat: null, image: null, vox: null, voxQueue: null, ids: null }, back = null;

  /* ── 對話紀錄：IndexedDB（逐字稿和圖片放 localStorage 會爆） ── */
  const db = DEMO ? null : new Promise((ok, no) => {
    const r = indexedDB.open("pulse", 1);
    r.onupgradeneeded = () => r.result.createObjectStore("convs", { keyPath: "id" });
    r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error);
  }).catch(() => null);
  const tx = async (mode, fn) => {
    const d = await db; if (!d) throw new Error("no db");
    return new Promise((ok, no) => {
      const t = d.transaction("convs", mode), q = fn(t.objectStore("convs"));
      t.oncomplete = () => ok(q.result); t.onerror = t.onabort = () => no(t.error);
    });
  };
  let warned = false;
  const saveConv = c => {
    if (DEMO) return;
    tx("readwrite", s => s.put(c)).catch(() => { if (!warned) { warned = true; toast("對話存不進這台瀏覽器", "可能是空間滿了或無痕模式，關掉分頁後這次的內容會不見"); } });
  };
  const sortConvs = () => convs.sort((a, b) => b.updated - a.updated);
  const loadConvs = async () => { convs = DEMO ? structuredClone(DEMO.convs) : await tx("readonly", s => s.getAll()).catch(() => convs); sortConvs(); };
  const conv = id => convs.find(c => c.id === id);

  /* ── 畫面更新：內容沒變就不動，重畫後把焦點還回去 ── */
  const last = new WeakMap();
  function paint(el, html) {
    if (!el || last.get(el) === html) return;
    const a = document.activeElement, d = el.contains(a) && a.dataset.do;
    const sel = d ? `[data-do="${CSS.escape(d)}"]${a.dataset.v != null ? `[data-v="${CSS.escape(a.dataset.v)}"]` : ""}` : "";
    last.set(el, html); el.innerHTML = html;
    if (sel) $(sel, el)?.focus({ preventScroll: true });
  }
  const ico = (d, n = 18, w = 1.8) => `<svg aria-hidden="true" width="${n}" height="${n}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"><path d="${d}"/></svg>`;
  const I = {
    side: "M6.5 4h11a3 3 0 013 3v10a3 3 0 01-3 3h-11a3 3 0 01-3-3V7a3 3 0 013-3zM9.5 4v16", plus: "M12 5v14M5 12h14",
    down: "M6 9l6 6 6-6", right: "M9 6l6 6-6 6", updown: "M7 15l5 5 5-5M7 9l5-5 5 5", x: "M6 6l12 12M18 6L6 18",
    send: "M5 12h14M13 6l6 6-6 6", stop: "M7 7h10v10H7z",
    star: "M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z",
    doc: "M14 3H7a2 2 0 00-2 2v14a2 2 0 002 2h10a2 2 0 002-2V8zM14 3v5h5",
    dir: "M3 6.5A1.5 1.5 0 014.5 5H9l2 2h8.5A1.5 1.5 0 0121 8.5v9a1.5 1.5 0 01-1.5 1.5h-15A1.5 1.5 0 013 17.5z",
    tools: "M4 7h10M18 7h2M4 17h4M12 17h8M14 7a2 2 0 104 0 2 2 0 10-4 0M8 17a2 2 0 104 0 2 2 0 10-4 0",
    chat: "M4 5h16v11H9l-5 4z", code: "M8 8l-4 4 4 4M16 8l4 4-4 4M13.5 5l-3 14", tasks: "M4 6h16M4 12h16M4 18h10",
    models: "M12 3l8 4.5v9L12 21l-8-4.5v-9zM12 12l8-4.5M12 12v9M12 12L4 7.5", status: "M3 12h4l3-8 4 16 3-8h4",
  };
  const NAV = [["chat", "對話"], ["code", "程式助手"], ["tasks", "我的任務"], ["models", "模型"], ["status", "服務狀態"]];
  const HEAD = {
    chat: ["對話", "在本機執行的聊天，問什麼都留在實驗室"], chats: ["全部對話", "紀錄只存在這台瀏覽器"],
    code: ["程式助手", "Open Code：讓本機模型讀寫你的專案"], tasks: ["我的任務", "你送出的所有工作"],
    models: ["模型", "現在可以用的本機模型"], status: ["服務狀態", "服務、佇列和排程，一頁看懂能不能用"],
    settings: ["設定", "外觀、連接器、外掛和 MCP 伺服器"],
  };
  const ST = { ok: "正常", slow: "變慢", down: "中斷", planned: "規劃中", unknown: "未監測" };
  const dim = t => `disabled title="${esc(t)}"`;
  const voxLink = (t, c = "") => `<a class="btn sm ${c}" href="/voxlink/" target="_blank" rel="noopener">${t}</a>`;

  /* ── 資料：有彙整 API 就用它，沒有就由現有服務組出來 ── */
  const active = j => j.status === "queued" || j.status === "running";
  const todo = j => j.status === "failed" && (!j.conv || j.newest);      // 後面已經繼續聊的舊失敗不用再處理
  const rank = j => todo(j) ? 0 : ({ running: 1, queued: 2, scheduled: 3 }[j.status] ?? 4);
  const data = {
    services: () => DEMO?.services || back?.summary.services || L.services(probe, window.OMNIS_APPS),
    headline: () => DEMO?.headline || back?.summary.headline || L.headline(data.services()),
    lanes: () => DEMO?.lanes || back?.lanes || L.lanes(probe, chatJobs().filter(active)),
    events: () => DEMO?.events || back?.events || null,      // null = 還沒有來源
    jobs: () => DEMO?.jobs || [...chatJobs(), ...(back?.jobs || L.voxJobs(probe.voxQueue))]
      .sort((a, b) => rank(a) - rank(b) || String(b.at || "").localeCompare(String(a.at || ""))),
  };
  function chatJobs() {
    const out = [];
    for (const c of convs) {
      const run = S.runs.get(c.id);
      c.msgs.forEach((m, i) => {
        if (m.role !== "user" || !m.job) return;
        const b = { id: m.job.id, lane: "llm", kind: "llm", app: "對話", owner_is_me: true, title: m.content || m.files?.[0]?.name || "（附圖）", conv: c.id };
        const newest = !c.msgs.slice(i + 1).some(x => x.role === "user");
        if (run && newest) out.push({ ...b, status: run.wait ? "queued" : "running", position: run.wait?.position, eta_text: run.wait ? "輪到時自動開始" : "" });
        else if (m.job.status) out.push({ ...b, status: m.job.status, at: m.job.at, error_hint: m.job.hint || "", newest });
        else if (newest) out.push({ ...b, status: "failed", at: new Date(m.at).toISOString(), error_hint: "分頁關掉時中斷了", newest });
      });
    }
    return out;
  }

  const authed = () => ({ Authorization: `Bearer ${get(KEY)}` });
  const json = async (url, opt = {}) => {
    try {
      const r = await fetch(url, { ...opt, signal: AbortSignal.timeout(12000) });
      const isJson = (r.headers.get("content-type") || "").includes("json");
      return { code: r.status, body: r.ok && isJson ? await r.json() : null };
    } catch { return { code: 0, body: null }; }
  };
  let backTried = false, voxSkip = 0, seen = null;
  async function refresh(force) {
    if (DEMO) return;
    if (!backTried) {
      backTried = true;
      const r = await json("/api/status/summary");
      if (r.body?.services) back = { summary: r.body };
    }
    if (back) {
      const [s, q, e, j] = await Promise.all(["/api/status/summary", "/api/queues", "/api/schedule", "/api/me/jobs"].map(u => json(u)));
      back = { summary: s.body || back.summary, lanes: q.body?.lanes || back.lanes, events: e.body?.events || back.events, jobs: j.body?.jobs || back.jobs };
    }
    const key = get(KEY), p = { ...probe };
    if (force) voxSkip = 0;
    const askVox = voxSkip <= 0; voxSkip--;
    const [m, im, vh, vq] = await Promise.all([
      key ? json("/v1/models", { headers: authed() }) : null, key ? json("/v1/images/status", { headers: authed() }) : null,
      json(VOX + "/health"), askVox ? json(VOX + "/queue") : null,
    ]);
    if (key !== get(KEY)) return;      // 查詢途中換了金鑰，這次結果作廢
    p.chat = !key ? "nokey" : m.body ? "ok" : m.code === 401 || m.code === 403 ? "badkey" : "down";
    p.ids = m?.body?.data?.map(x => x.id) || null;
    p.image = im?.body || null; p.imageDown = !!(key && p.chat === "ok" && !im?.body);
    p.vox = vh.body ? "ok" : "down";
    if (vq) { p.voxQueue = vq.body; if (vq.code === 401) voxSkip = 8; }        // 沒登入就別每次都問
    probe = p;
    notifyVox(); sync();
  }
  function notifyVox() {
    if (!probe.voxQueue) return;
    const now = new Map(L.voxJobs(probe.voxQueue).map(j => [j.id, j]));
    if (seen && get("pulse.mute") !== "1") for (const [id, j] of now) {
      if (!seen.has(id) || !active(seen.get(id)) || !["done", "failed"].includes(j.status)) continue;
      const ok = j.status === "done";
      toast(`${ok ? "轉錄完成" : "轉錄失敗"}：${j.title}`, id, { go: "tasks", label: ok ? "看結果" : "看原因" });
    }
    seen = now;
  }

  /* ── 模型 ── */
  function models() {
    if (DEMO) return DEMO.models;
    const ids = probe.ids, extra = (ids || []).filter(id => !MODELS.some(m => m.id === id)).map(id => ({ id, good: "" }));
    const newest = Object.entries(S.used).sort((a, b) => b[1] - a[1])[0];
    return [...MODELS, ...extra].map(m => {
      if (m.off) return { ...m, speed: "", state: "off", note: m.off };
      const tps = +get("pulse.tps." + m.id), speed = tps ? `每秒約 ${tps} 字詞（上次測到）` : "還沒用過";
      if (ids && !ids.includes(m.id)) return { ...m, speed, state: "off", note: "主機上沒有這個模型" };
      const warm = newest && newest[0] === m.id && Date.now() - newest[1] < 4.5 * 60e3;      // 主機閒置 5 分鐘會卸載
      return { ...m, speed, state: warm ? "loaded" : "ready" };
    });
  }
  const chatModels = () => models().filter(m => !m.tool && !m.code);
  const defModel = () => get("pulse.model") || DEFAULT_MODEL;
  const model = () => { const l = chatModels().filter(m => m.state !== "off"), find = id => l.find(m => m.id === id); return find(S.model) || find(defModel()) || l[0] || chatModels()[0]; };
  const stateText = m => m.state === "loaded" ? (DEMO ? "已載入" : "剛用過，馬上回應") : m.state === "off" ? (m.note || "無法使用") : DEMO ? "需載入 約 20 秒" : "可能要先載入 10–50 秒";

  /* ── 側邊欄、帳號選單、外觀 ── */
  function side() {
    const slim = S.slim, h = data.headline(), n = data.jobs().filter(active).length;
    const star = convs.filter(c => c.star), rec = convs.filter(c => !c.star).slice(0, 6);
    const here = c => S.page === "chat" && S.arg === c.id ? ' aria-current="page"' : "";
    const item = c => `<button type="button" class="hist" data-do="open" data-v="${esc(c.id)}"${here(c)}>${c.star ? `<span class="c3">${ico(I.star, 14)}</span>` : ""}<span class="ell grow">${esc(c.title)}</span>${S.runs.has(c.id) ? '<span class="dot slow pulse" title="處理中"></span>' : ""}</button>`;
    const lab = slim ? "展開側邊欄" : "收合側邊欄", who = get("pulse.name") || (DEMO ? "ming an" : "這台瀏覽器");
    const nav = NAV.map(([id, t]) => {
      const badge = id === "tasks" && n, on = S.page === id || (id === "chat" && S.page === "chats");
      return `<button type="button" class="nav" data-do="go" data-v="${id}" aria-label="${t}${badge ? `，${n} 個進行中` : ""}" title="${t}"${on ? ' aria-current="page"' : ""}>${ico(I[id], 20)}<span class="lbl grow">${t}</span>${badge ? `<span class="badge lbl">${n}</span>` : ""}</button>`;
    }).join("");
    paint($("#side"), `
      <div class="brand">${slim ? "" : '<div class="row" style="gap:10px;flex-wrap:nowrap"><div class="logo" aria-hidden="true">P</div><div style="line-height:1.2"><div style="font-weight:700">Pulse</div><div class="s12 c3">地端 LLM</div></div></div>'}
        <button type="button" class="icon" data-do="slim" aria-label="${lab}" title="${lab}" aria-expanded="${!slim}">${ico(I.side, 20)}</button></div>
      <button type="button" class="nav new" data-do="new" aria-label="新對話" title="新對話">${ico(I.plus, 18, 2)}<span class="lbl">新對話</span></button>
      ${nav}
      <div class="recent">${star.length ? `<h2>已加星號</h2>${star.map(item).join("")}` : ""}${rec.length ? `<h2>最近</h2>${rec.map(item).join("")}` : ""}
        ${convs.length ? '<button type="button" class="hist s13 c3" data-do="go" data-v="chats">全部對話 →</button>' : '<p class="s13 c3" style="padding:14px 10px">還沒有對話。問第一個問題，紀錄會出現在這裡。</p>'}</div>
      <div class="gap"></div>
      <button type="button" class="nav light s13" data-do="go" data-v="status" aria-label="服務狀態：${esc(h.short)}" title="${esc(h.short)}"><span class="dot ${esc(h.tone)}"></span><span class="lbl">${esc(h.short)}</span></button>
      <div class="acct"><button type="button" class="nav" data-do="pop" data-v="account" aria-haspopup="menu" aria-expanded="${S.pop === "account"}" aria-label="帳號選單" style="min-height:48px;padding:8px;gap:10px"><span class="avatar" aria-hidden="true">${esc([...who][0])}</span><span class="lbl grow" style="line-height:1.3"><span class="b ell" style="display:block;color:var(--tx)">${esc(who)}</span><span class="s12 c3">實驗室主機</span></span><span class="lbl c3">${ico(I.updown, 16, 2)}</span></button></div>`);
    $("#app").classList.toggle("slim", slim);
  }
  function account() {
    const el = $("#pop"), btn = $("[data-do=pop][data-v=account]");
    if (S.pop !== "account" || !btn) return paint(el, "");
    const r = btn.getBoundingClientRect(), up = r.top > innerHeight / 2;
    const pos = `position:fixed;width:232px;left:${Math.max(8, Math.min(r.left, innerWidth - 240))}px;${up ? `bottom:${innerHeight - r.top + 6}px` : `top:${r.bottom + 6}px`}`;
    paint(el, `<div class="menu" role="menu" aria-label="帳號選單" style="${pos}">
      <div class="s12 c3" style="padding:8px 10px">${DEMO ? "ming an · 實驗室主機" : "還沒有登入功能，對話和設定只存在這台瀏覽器"}</div>
      <button type="button" role="menuitem" data-do="go" data-v="settings/general">設定</button>
      <button type="button" role="menuitem" data-do="go" data-v="settings/connectors">連接器</button>
      <button type="button" role="menuitem" data-do="dark">${dark() ? "切換成淺色" : "切換成深色"}</button><hr>
      <a role="menuitem" href="../#/admin" target="_blank" rel="noopener">管理後台</a><a role="menuitem" href="../">回到 Portal</a></div>`);
  }
  const dark = () => document.documentElement.dataset.theme === "dark";
  const sysDark = matchMedia("(prefers-color-scheme: dark)");
  function theme() { document.documentElement.dataset.theme = get("pulse.theme") || (sysDark.matches && !DEMO ? "dark" : "light"); }

  /* ── 對話 ── */
  const cur = () => S.page === "chat" ? conv(S.arg) : null;
  function chatPage() {
    $("#page").innerHTML = `<div class="chat"><div class="ctop" id="ctop"></div><div class="msgs" id="msgs" tabindex="-1"><div class="wrap" id="wrap"></div></div>
      <div class="cbox"><form class="comp" id="comp"><div class="row" id="chips" style="gap:8px"></div><label for="ta" class="sr">輸入訊息</label>
      <textarea id="ta" rows="2" placeholder="問點什麼，或把 VOXLINK 逐字稿、講義拖進來…"></textarea>
      <div class="cbar"><div class="up" id="addbox"></div><div class="up" id="toolbox"></div><span class="grow"></span><span class="s12 c3 priv">只在實驗室主機上執行，資料不會外流</span><span id="sendbox"></span></div></form>
      <input type="file" id="file" multiple hidden></div></div>`;
    const ta = $("#ta"), comp = $("#comp");
    const fit = () => { S.draft = ta.value; ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight, 200) + "px"; };
    ta.value = S.draft; if (ta.value) fit();
    ta.oninput = fit;
    ta.onkeydown = e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); comp.requestSubmit(); } };
    ta.onpaste = e => { const f = [...(e.clipboardData?.files || [])]; if (f.length) { e.preventDefault(); addFiles(f); } };
    comp.onsubmit = e => { e.preventDefault(); submit(ta.value); };
    comp.ondragover = e => { e.preventDefault(); comp.classList.add("drop"); };
    comp.ondragleave = () => comp.classList.remove("drop");
    comp.ondrop = e => { e.preventDefault(); comp.classList.remove("drop"); addFiles(e.dataTransfer.files); };
    $("#file").onchange = e => { addFiles([...e.target.files]); e.target.value = ""; };
    chatSync(true);
    if (!narrow.matches) ta.focus({ preventScroll: true });
  }
  function chatSync(jump) {
    if (S.page !== "chat" || !$("#ctop")) return;
    const c = cur(), m = model(), run = c && S.runs.get(c.id), busy = !!run || (DEMO && c?.id === "demo-1" && !S.demoCancel);
    const len = L.lengthText(DEMO ? 3110 : L.used(c?.msgs || []) + S.files.reduce((n, f) => n + L.tokens(f.text), 0));
    const menu = S.pop !== "model" ? "" : `<div class="menu" role="dialog" aria-label="選擇模型">${chatModels().map(x => `<button type="button" class="mopt" aria-pressed="${x.id === m.id}" data-do="model" data-v="${esc(x.id)}"${x.state === "off" ? " disabled" : ""}><span class="dot ${x.state}"></span><span class="grow"><span class="b" style="display:block">${esc(x.id)}</span><span class="s13 c3">${esc(x.good)}</span></span><span class="s12 c2">${esc(stateText(x))}</span></button>`).join("")}
      <div class="s12 c3" style="border-top:1px solid var(--line);margin-top:6px;padding:10px 12px 4px">${DEMO ? "綠點＝已在記憶體中，馬上回應；灰點＝需要先載入。" : "綠點＝你剛用過，應該還在記憶體中；灰點＝可能要先載入。"}</div></div>`;
    paint($("#ctop"), `<button type="button" class="btn b" data-do="pop" data-v="model" aria-haspopup="dialog" aria-expanded="${S.pop === "model"}"><span class="dot ${m.state}"></span>${esc(m.id)}<span class="c3 s13" style="font-weight:400">${esc(stateText(m))}</span>${ico(I.down, 16, 2)}</button>
      <div class="row s13 c3" style="gap:8px"><span>對話長度</span><span class="bar ${len.tone}" aria-hidden="true"><i style="width:${len.pct}%"></i></span><span>${len.text}</span></div><span class="grow"></span>
      ${c ? `${starBtn(c)}<button type="button" class="act" data-do="rename" data-v="${esc(c.id)}">改名</button><button type="button" class="act" data-do="del" data-v="${esc(c.id)}">刪除</button>` : ""}${menu}`);
    const box = $("#msgs"), near = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
    paint($("#wrap"), c ? c.msgs.map((x, i) => msgHtml(x, i === c.msgs.length - 1 && !busy)).join("") + (busy ? runHtml(run) : failHtml(c)) : hello());
    if (jump || near) box.scrollTop = box.scrollHeight;
    const rm = (act, i, name) => `<button type="button" data-do="${act}" data-v="${i}" aria-label="移除 ${esc(name)}">${ico(I.x, 14, 2)}</button>`;
    paint($("#chips"), S.files.map((f, i) => `<span class="file" style="margin-bottom:8px">${ico(I.doc, 16)}<span class="ell">${esc(f.name)}</span><span class="c3 nowrap">${esc(f.src)}${f.cut ? `，太長，只帶前 ${f.cut}%` : ""}</span>${rm("rmfile", i, f.name)}</span>`).join("")
      + S.pics.map((u, i) => `<span class="file" style="margin-bottom:8px"><img src="${esc(u)}" alt="要送出的圖片 ${i + 1}">${rm("rmpic", i, `圖片 ${i + 1}`)}</span>`).join(""));
    paint($("#addbox"), `<button type="button" class="icon" data-do="pop" data-v="add" aria-haspopup="menu" aria-expanded="${S.pop === "add"}" aria-label="加入檔案或逐字稿" title="加入檔案或逐字稿">${ico(I.plus, 18, 2)}</button>${S.pop === "add" ? '<div class="menu" role="menu" aria-label="加入檔案或逐字稿"><button type="button" role="menuitem" data-do="pickfile">從這台電腦選檔案或圖片</button><button type="button" role="menuitem" data-do="pickvox">VOXLINK 逐字稿</button></div>' : ""}`);
    const on = DEMO ? DEMO.tools.filter(t => S.tools[t[0]]).length : get("pulse.think") === "1" ? 1 : 0;
    paint($("#toolbox"), `<button type="button" class="tbtn" data-do="pop" data-v="tools" aria-haspopup="dialog" aria-expanded="${S.pop === "tools"}" title="搜尋與工具">${ico(I.tools)}工具${on ? " · " + on : ""}</button>${S.pop === "tools" ? toolsMenu() : ""}`);
    paint($("#sendbox"), run ? `<button type="button" class="icon send" data-do="cancel" data-v="${esc(c.id)}" aria-label="停止" title="停止">${ico(I.stop)}</button>` : `<button type="submit" class="icon send" aria-label="送出" title="送出">${ico(I.send, 18, 2.2)}</button>`);
  }
  const starBtn = (c, name = "") => { const t = (c.star ? "取消星號" : "加上星號"); return `<button type="button" class="icon ${c.star ? "cac" : ""}" data-do="star" data-v="${esc(c.id)}" aria-pressed="${!!c.star}" aria-label="${t}${name ? "：" + esc(name) : ""}" title="${t}">${ico(I.star)}</button>`; };
  const hello = () => `<div class="hello"><h2>今天想處理什麼？</h2><p class="c2">可以直接問，也可以用「＋」加入 VOXLINK 逐字稿、文字檔或圖片。</p>${DEMO || get(KEY) ? "" : '<p style="margin-top:16px"><button type="button" class="btn pri" data-do="key">輸入 API 金鑰</button></p><p class="s13 c3" style="margin-top:8px">第一次使用需要金鑰，請向管理者索取。跟 Portal 的對話共用，輸入過就不用再輸入。</p>'}</div>`;
  function toolsMenu() {
    const row = (id, name, sub, on, off) => `<button type="button" role="switch" aria-checked="${!!on}" data-do="tool" data-v="${id}"${off ? " disabled" : ""}><span class="grow"><span style="display:block">${name}</span><span class="s12 c3">${sub}</span></span>${off ? "" : '<span class="sw" aria-hidden="true" style="width:34px;height:20px;padding:2px"><i style="width:16px;height:16px"></i></span>'}</button>`;
    const rows = DEMO ? DEMO.tools.map(t => row(t[0], t[1], t[2], S.tools[t[0]])).join("")
      : row("think", "深入思考", "回答前先想久一點，比較準也比較慢", get("pulse.think") === "1")
      + `<button type="button" data-do="pickvox"><span class="grow"><span style="display:block">VOXLINK 逐字稿</span><span class="s12 c3">選一份加到這則訊息</span></span>${ico(I.right, 16, 2)}</button>`
      + row("notes", "我的課程筆記", "知識蒸餾完成後才能用", 0, 1) + row("drive", "Google Drive", NOT_YET, 0, 1)
      + row("web", "網路搜尋", "尚未接上；會把問題送到外部，接上後也預設關閉", 0, 1);
    return `<div class="menu" role="dialog" aria-label="搜尋與工具">${rows}<hr><button type="button" data-do="go" data-v="settings/connectors" class="c2">管理連接器</button></div>`;
  }
  const FACE = '<div class="logo sm" aria-hidden="true">P</div>';
  const thought = (t, open) => t ? `<details class="think"${open ? " open" : ""}><summary>思考過程（${t.length} 字）</summary><div>${esc(t)}</div></details>` : "";
  function msgHtml(m, lastOne) {
    if (m.role === "user") return `<div class="me">${(m.files || []).map(f => `<span class="file">${ico(I.doc, 16)}<span class="ell">${esc(f.name)}</span><span class="c3 nowrap">來自 ${esc(f.src)}${f.cut ? `，前 ${f.cut}%` : ""}</span></span>`).join("")}${(m.images || []).map(u => `<span class="file"><img src="${esc(u)}" alt="附圖" style="width:160px;height:auto"></span>`).join("")}${m.content ? `<div class="bub">${esc(m.content)}</div>` : ""}</div>`;
    const x = m.meta || {}, info = [x.model, x.tps ? `每秒 ${x.tps} 字詞` : "", x.stopped ? "已停止" : x.secs ? `${x.secs} 秒完成` : ""].filter(Boolean).join(" · ");
    return `<div class="ai">${FACE}<div class="grow">${thought(m.reasoning)}<div class="md">${L.md(m.content)}</div>${x.fail ? `<p class="s13 cbad" style="margin-top:8px">${esc(x.fail)}</p>` : ""}<div class="row s12 c3" style="gap:4px;margin-top:8px"><span>${esc(info)}</span><button type="button" class="act" data-do="copy">複製</button>${lastOne ? '<button type="button" class="act" data-do="again">重新產生</button>' : ""}<button type="button" class="act" ${DEMO ? 'data-do="demo"' : dim("知識庫尚未接上")}>存到知識庫</button></div></div></div>`;
  }
  function runHtml(run) {
    const w = DEMO ? DEMO.wait : run.wait ? { title: `排隊中：你是第 ${run.wait.position} 位`, sub: `${run.wait.holder || "其他工作"}正在使用顯示卡。輪到時會自動開始，請讓這個分頁開著；你切到別頁時，完成會通知你。` } : null;
    if (w) return `<div class="ai">${FACE}<div class="qcard row"><span class="dot pulse" aria-hidden="true"></span><div style="flex:1 1 220px"><div class="b">${esc(w.title)}</div><div class="s13 c3">${esc(w.sub)}</div></div><button type="button" class="btn sm" data-do="lane" data-v="llm">看佇列</button><button type="button" class="btn sm ghost" data-do="cancel" data-v="${esc(S.arg)}">取消</button></div></div>`;
    if (run.text) return `<div class="ai">${FACE}<div class="grow">${thought(run.thought)}<div class="md">${L.md(run.text)}</div></div></div>`;
    const label = run.thought ? "思考中" : Date.now() - run.t0 > 4000 ? "模型載入中，第一次約需 10–50 秒" : "回應中";
    return `<div class="ai">${FACE}<div class="grow"><div class="row c2" style="gap:8px;min-height:30px"><span class="dot slow pulse" aria-hidden="true"></span>${label}</div>${thought(run.thought.slice(-600), true)}</div></div>`;
  }
  function failHtml(c) {
    const m = c.msgs[c.msgs.length - 1]; if (DEMO || !m || m.role !== "user") return "";
    const stop = m.job?.status === "cancelled";
    return `<div class="ai">${FACE}<div class="${stop ? "qcard" : "err"} grow"><div class="b">${stop ? "已取消" : "這則訊息沒有得到回答"}</div><div class="s13 c2">${esc(stop ? "需要的話可以再送一次。" : m.job?.hint || "分頁關掉時中斷了")}</div><div class="row" style="gap:8px;margin-top:10px"><button type="button" class="btn sm" data-do="again">再試一次</button>${m.job?.key ? '<button type="button" class="btn sm" data-do="key">重新輸入金鑰</button>' : ""}</div></div></div>`;
  }

  /* 附件 */
  const TEXT = /\.(txt|md|srt|vtt|csv|json|log|py|js|ts|html|css|java|c|cpp|h|sql|ya?ml|toml|ini|sh|ps1|tex)$/i;
  const room = () => L.CTX - L.REPLY_ROOM - L.used(cur()?.msgs || []) - S.files.reduce((n, f) => n + L.tokens(f.text), 0) - 300;
  function addText(name, src, text) {
    const max = room();
    if (max < 500) return toast("這個對話已經放不下新檔案", "開一個新對話再加入");
    const t = L.cut(text, max), short = t.length < text.length;
    S.files.push({ name, src, text: t, ...(short ? { cut: Math.max(1, Math.round(t.length / text.length * 100)) } : {}) });
    if (short) toast(`${name} 太長，只帶入前面的部分`, "模型一次讀不完整份，可以分段問");
    chatSync(); $("#ta")?.focus();
  }
  async function addFiles(files) {
    if (DEMO) return toast("示範模式不會讀取檔案");
    for (const f of [...files].slice(0, 8)) {
      if (f.type.startsWith("image/")) {
        const v = chatModels().find(m => m.vision && m.state !== "off");
        if (!v) { toast("目前沒有能看圖的模型"); continue; }
        if (S.pics.length >= 4) { toast("一次最多 4 張圖"); continue; }
        try { S.pics.push(await shrink(f)); } catch { toast("這張圖讀不出來", f.name); continue; }
        if (!model().vision) { S.model = v.id; toast(`看圖改用 ${v.id}`); }
      } else if (TEXT.test(f.name) || f.type.startsWith("text/")) {
        if (f.size > 2e6) { toast("檔案太大", "文字檔上限 2 MB"); continue; }
        addText(f.name, "這台電腦", await f.text());
      } else toast("這種檔案還不能讀", `${f.name}：目前支援文字檔和圖片。PDF、PPT 要等文件解析接上`);
    }
    chatSync();
  }
  // 長邊 1280px、JPEG：/v1 單次請求上限 4 MB
  async function shrink(file) {
    const b = await createImageBitmap(file), k = Math.min(1, 1280 / Math.max(b.width, b.height)), c = document.createElement("canvas");
    c.width = Math.round(b.width * k); c.height = Math.round(b.height * k); c.getContext("2d").drawImage(b, 0, 0, c.width, c.height);
    return c.toDataURL("image/jpeg", 0.85);
  }
  async function pickVox() {
    if (DEMO) return toast("示範模式不會讀取逐字稿");
    dlg('<form method="dialog"><h2>加入 VOXLINK 逐字稿</h2><div class="pick" id="voxlist"><p class="c3">讀取中…</p></div><div class="end"><button class="btn">關閉</button></div></form>');
    const r = await json(VOX + "/recordings?limit=100"), el = $("#voxlist"); if (!el) return;
    if (!r.body) {
      el.innerHTML = r.code === 401 ? `<p class="c2">要先登入 VoxLink 才讀得到你的逐字稿。登入後回到這裡再選一次。</p><p style="margin-top:12px">${voxLink("到 VoxLink 登入")}</p>` : '<p class="c2">VoxLink 沒有回應，請稍後再試。</p>';
      return;
    }
    const l = r.body.recordings.filter(x => x.transcript_version);
    el.innerHTML = l.length ? l.map(x => `<button type="button" data-do="vox" data-v="${+x.id}" data-name="${esc(x.filename)}"><span style="display:block">${esc(x.filename)}</span><span class="s12 c3">${esc([x.course_name, x.topic, x.duration_s ? Math.round(x.duration_s / 60) + " 分鐘" : ""].filter(Boolean).join(" · "))}</span></button>`).join("") : '<p class="c2">還沒有轉好的逐字稿。</p>';
  }

  /* 送出與串流 */
  function submit(text) {
    text = text.trim(); if (!text && !S.files.length && !S.pics.length) return;
    if (DEMO) return toast("示範模式不會真的送出", "按上面的「看正式畫面」就能使用");
    if (!get(KEY)) return askKey(() => submit(text));
    let c = cur(); if (c && S.runs.has(c.id)) return toast("上一則還在回答", "等它完成，或先按停止");
    const now = Date.now();
    if (!c) {
      c = { id: now.toString(36) + Math.random().toString(36).slice(2, 6), title: [...(text || S.files[0]?.name || "看圖")].slice(0, 24).join(""), star: false, created: now, updated: now, msgs: [] };
      convs.unshift(c);
    }
    const n = (+get("pulse.seq") || 0) + 1; put("pulse.seq", String(n));
    c.msgs.push({ role: "user", content: text, at: now, job: { id: "C-" + String(n).padStart(4, "0") }, ...(S.files.length ? { files: S.files } : {}), ...(S.pics.length ? { images: S.pics } : {}) });
    S.files = []; S.pics = []; S.draft = ""; const ta = $("#ta"); if (ta) { ta.value = ""; ta.style.height = "auto"; }
    start(c);
    if (S.page !== "chat" || S.arg !== c.id) go("chat/" + c.id); else chatSync(true);
  }
  function start(c) {
    const m = model(), user = c.msgs[c.msgs.length - 1], run = { ctrl: new AbortController(), t0: Date.now(), t1: 0, text: "", thought: "", wait: null, usage: null, finish: "" };
    c.model = m.id; c.updated = Date.now(); sortConvs(); user.job = { id: user.job.id };
    S.runs.set(c.id, run); saveConv(c); stream(c, m, user, run); side();
  }
  function rerun(c) {
    if (!get(KEY)) return askKey(() => rerun(c));
    if (S.runs.has(c.id)) return;
    if (c.msgs[c.msgs.length - 1].role === "assistant") c.msgs.pop();
    start(c); chatSync(true);
  }
  async function stream(c, m, user, run) {
    const tick = setInterval(() => { if (!run.text) chatSync(); }, 1000);
    let fail = "", badKey = false;
    try {
      // 圖片只帶最近兩則有圖的，避免超過請求上限
      const withPics = m.vision ? c.msgs.filter(x => x.images).slice(-2) : [];
      const part = x => withPics.includes(x) ? [{ type: "text", text: L.msgText(x) || "請看圖" }, ...x.images.map(url => ({ type: "image_url", image_url: { url } }))] : L.msgText(x) || "（附圖）";
      const body = { model: m.id, stream: true, stream_options: { include_usage: true }, messages: [{ role: "system", content: SYSTEM }, ...c.msgs.map(x => ({ role: x.role, content: part(x) }))], ...(get("pulse.think") === "1" ? {} : { reasoning_effort: "none" }) };
      const r = await fetch("/v1/chat/completions", { method: "POST", signal: run.ctrl.signal, headers: { "Content-Type": "application/json", ...authed() }, body: JSON.stringify(body) });
      if (!r.ok) {
        const d = await r.json().catch(() => null);
        badKey = r.status === 401 || r.status === 403;
        fail = d?.error?.type === "gpu_busy" ? d.error.message : badKey ? "金鑰不對或沒有權限。校外連線也會被擋。" : r.status === 413 ? "內容太大，請減少圖片或附件。" : r.status >= 502 ? "模型主機沒有回應，可能在重開機或維護中，請晚點再試。" : `模型回報錯誤（HTTP ${r.status}）`;
      } else {
        const rd = r.body.getReader(), dec = new TextDecoder(); let buf = "", drawn = 0;
        for (;;) {
          const { done, value } = await rd.read();
          buf += done ? dec.decode() + "\n" : dec.decode(value, { stream: true });
          const lines = buf.split("\n"); buf = lines.pop();
          for (const ln of lines) {
            const e = L.sse(ln); if (!e) continue;
            if (e.wait) { const first = !run.wait; run.wait = e.wait; if (first) side(); continue; }
            if (e.error) { fail = e.error; continue; }
            if (e.usage) run.usage = e.usage;
            if (e.finish) run.finish = e.finish;
            if (e.text || e.thought) {
              if (!run.t1) run.t1 = Date.now();
              if (run.wait) { run.wait = null; side(); }
              run.text += e.text; run.thought += e.thought;
            }
          }
          if (done) break;
          if (Date.now() - drawn > 80) { drawn = Date.now(); chatSync(); }
        }
        if (!fail && !run.text) fail = run.thought ? "模型只產生了思考內容，沒有給出回答。可以關掉「深入思考」再試。" : "模型沒有回應內容。";
      }
    } catch { if (!run.ctrl.signal.aborted) fail = run.text ? "連線中斷，回答沒有寫完。" : "連不到模型，請確認你在校內網路。"; }
    clearInterval(tick); S.runs.delete(c.id);
    const end = Date.now(), stopped = run.ctrl.signal.aborted;
    if (run.text) {      // 有寫出來的就留著，沒寫完會註明
      const out = run.usage?.completion_tokens, gen = (end - run.t1) / 1000, tps = out && gen > 0.3 && !stopped ? Math.round(out / gen) : 0;
      if (run.finish === "length") fail = "到達長度上限，回答在這裡停下來。";
      c.msgs.push({ role: "assistant", content: run.text, at: end, ...(run.thought ? { reasoning: run.thought } : {}), meta: { model: m.id, tps, secs: +((end - run.t0) / 1000).toFixed(1), stopped, fail, ...(run.usage ? { ctx: run.usage.total_tokens } : {}) } });
      S.used[m.id] = end; if (tps) put("pulse.tps." + m.id, String(tps));
    }
    user.job = { id: user.job.id, at: new Date(end).toISOString(), status: stopped ? "cancelled" : fail ? "failed" : "done", ...(fail ? { hint: fail } : {}), ...(badKey ? { key: true } : {}) };
    c.updated = end;
    if (!conv(c.id)) return;      // 途中被刪掉了
    sortConvs(); saveConv(c);
    if (!stopped && (document.hidden || cur() !== c) && get("pulse.mute") !== "1") toast(`${fail ? "對話沒有完成" : "回答好了"}：${c.title}`, user.job.id, { open: c.id, label: "看結果" });
    sync();
  }

  /* ── 全部對話 ── */
  function chatsPage() {
    $("#page").innerHTML = `<div class="pad" style="max-width:820px"><label class="sr" for="cq">搜尋對話</label><input class="field" id="cq" placeholder="搜尋對話標題或內容" value="${esc(S.chatQuery)}"><div id="clist"></div></div>`;
    $("#cq").oninput = e => { S.chatQuery = e.target.value; chatsSync(); };
    chatsSync();
  }
  const when = t => new Date(t).toLocaleString("zh-TW", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });
  function chatsSync() {
    const q = S.chatQuery.trim().toLowerCase(), l = convs.filter(c => !q || c.title.toLowerCase().includes(q) || c.msgs.some(m => (m.content || "").toLowerCase().includes(q)));
    paint($("#clist"), l.length ? `<div class="list">${l.map(c => `<div class="li"><button type="button" class="grow" style="text-align:left;min-height:44px" data-do="open" data-v="${esc(c.id)}"><span class="b ell" style="display:block">${esc(c.title)}</span><span class="s12 c3">${when(c.updated)} · ${c.msgs.length} 則</span></button>${starBtn(c, c.title)}<button type="button" class="act" data-do="del" data-v="${esc(c.id)}" aria-label="刪除：${esc(c.title)}">刪除</button></div>`).join("")}</div>` : `<div class="empty">${q ? "找不到符合的對話" : "還沒有對話"}</div>`);
  }

  /* ── 程式助手 ── */
  const cmd = t => `<div class="cmd"><pre>${esc(t)}</pre><button type="button" class="act" data-do="copycmd">複製</button></div>`;
  function codePage() {
    const startForm = () => `<section class="start"><div style="text-align:center"><h2>要它幫你改什麼？</h2><p class="c2">選一個專案，用一句話說要做的事。它會讀檔、改檔、跑測試，每一步都先問你。</p></div>
      <form class="comp" id="cform" style="max-width:none;width:100%"><label class="sr" for="ct">要做的事</label><textarea id="ct" rows="2" placeholder="例如：幫上傳 API 加上檔案大小檢查">${esc(S.code)}</textarea>
      <div class="cbar" style="gap:8px">${DEMO ? `<button type="button" class="btn sm" data-do="demo">${ico(I.dir, 16)}voxlink</button>` : `<label class="sr" for="cd">專案資料夾</label><input class="field s13" id="cd" style="min-height:36px;width:220px" placeholder="專案資料夾路徑（可不填）" value="${esc(S.codeDir)}">`}<span class="s13 c3">${DEMO ? "qwen2.5-coder:14b" : DEFAULT_MODEL} · 每一步先問我</span><span class="grow"></span><button class="btn pri">開始</button></div></form>
      <div class="row" style="gap:8px;justify-content:center">${["幫我修這個錯誤訊息", "幫這個專案寫測試", "解釋這個專案的架構"].map(t => `<button type="button" class="chip" data-do="codeeg" data-v="${t}">${t}</button>`).join("")}</div>
      <p class="s13 c3" style="text-align:center">${DEMO ? "第一次按開始會自動安裝 Open Code。想換成其他程式代理，可以到 設定 › 外掛。" : "目前要在你自己的電腦上執行，網頁版還沒接上。按「開始」會給你可以直接貼上的指令。"}</p></section>`;
    const chat = { ok: "可以連線", nokey: "輸入 API 金鑰後才能檢查", badkey: "金鑰不對", down: "沒有回應" }[probe.chat] || "檢查中";
    const deploy = () => DEMO ? `<div><span class="cac">✓</span> Node.js 20 以上已安裝</div><div><span class="cac">✓</span> 本機模型服務可以連線</div><div><span style="color:var(--warn)">!</span> qwen2.5-coder:14b 還沒下載，第一次開始時會一起下載（約 9 GB）</div>${cmd("npm i -g opencode-ai\nopencode --model ollama/qwen2.5-coder:14b")}`
      : `<p>網頁看不到你電腦裡的環境，請在 PowerShell 自己確認：</p>${cmd("node --version\nnpm i -g opencode-ai\nopencode --version")}<p class="c2">模型服務：${chat}。連線設定的範本是專案裡的 <code>LOCALLLM/opencode.jsonc.example</code>，複製成你專案的 <code>opencode.jsonc</code>。</p>`;
    $("#page").innerHTML = `<div class="pad">${!S.codeOn ? startForm() : DEMO ? demoWork() : handoff()}
      <section style="max-width:760px;width:100%;margin:12px auto 0;border-top:1px solid var(--line);padding-top:12px"><button type="button" class="act" data-do="deploy" aria-expanded="${S.deploy}" style="display:flex;align-items:center;gap:8px;font-size:13px">${ico(S.deploy ? I.down : I.right, 14, 2)}手動安裝與部署（進階）</button>
      ${S.deploy ? `<div style="display:flex;flex-direction:column;gap:10px;padding:8px 0 4px 22px;font-size:14px">${deploy()}</div>` : ""}</section></div>`;
    const f = $("#cform"); if (!f) return;
    $("#ct").oninput = e => { S.code = e.target.value; };
    if ($("#cd")) $("#cd").oninput = e => { S.codeDir = e.target.value.trim(); };
    f.onsubmit = e => { e.preventDefault(); if (!S.code.trim() && !DEMO) return $("#ct").focus(); S.codeOn = true; codePage(); };
  }
  const handoff = () => `<section class="start"><div><h2 style="font-size:20px">在你的電腦上這樣開始</h2><p class="c2">打開 PowerShell，照順序貼上。金鑰不會顯示在這裡，請自己填進去。</p></div>
    <ol class="steps"><li>第一次使用才需要安裝${cmd("npm i -g opencode-ai")}</li><li>把 <code>LOCALLLM/opencode.jsonc.example</code> 複製到你的專案，改名成 <code>opencode.jsonc</code></li>
    <li>進到專案並啟動${cmd(`${S.codeDir ? `cd '${S.codeDir.replace(/'/g, "''")}'\n` : ""}$env:OMNIS_LLM_API_KEY = '你的金鑰'\nopencode`)}</li><li>把要做的事貼進去${cmd(S.code.trim())}</li></ol>
    <p class="s13 c3">這份設定還沒有跟地端模型完整實測，第一次請先用小改動試。</p><div><button type="button" class="btn" data-do="codeback">← 改要做的事</button></div></section>`;
  const demoWork = () => `<div class="work"><aside><div class="s12 b c3" style="padding:0 10px 4px">專案</div><button type="button" class="proj on" data-do="demo">voxlink<span class="s12 c3">~/projects/voxlink</span></button><button type="button" class="proj" data-do="demo">portal<span class="s12 c3">~/projects/portal</span></button><button type="button" class="proj s13 c2" data-do="demo" style="border:1px dashed var(--line)">＋ 開啟資料夾</button></aside>
    <section><div class="me"><div class="bub">幫上傳 API 加上檔案大小檢查，超過 500 MB 就拒絕。</div></div><div class="mono s13 c2"><div>✓ 讀取 api/upload.py</div><div>✓ 讀取 config.py</div></div><p>我會在上傳處理一開始先看檔案大小，超過上限就回傳 413，上限放在 config.py 方便之後調整。</p>
    <div class="diff"><header><span class="mono">api/upload.py</span><span><span class="cac">+4</span> <span class="cbad">−1</span></span></header><pre><span class="cbad">-    data = await file.read()</span>
<span class="cac">+    size = request.headers.get("content-length", 0)
+    if int(size) &gt; settings.MAX_UPLOAD_BYTES:
+        raise HTTPException(413, "檔案超過 500 MB")
+    data = await file.read()</span></pre></div>
    ${S.approved ? '<pre><span class="cac">✓ 4 passed</span> in 1.8s</pre><p>測試都過了。要不要我順便把前端的錯誤訊息也改成中文？</p>' : '<div class="ask"><div class="b">要執行這個指令嗎？</div><code>pytest tests/test_upload.py</code><div class="row" style="gap:8px"><button type="button" class="btn pri" data-do="approve">允許這一次</button><button type="button" class="btn" data-do="approve">這個專案都允許 pytest</button><button type="button" class="btn ghost" data-do="codeback">不要</button></div></div>'}
    <div class="comp row" style="max-width:none;width:100%;gap:8px"><label class="sr" for="ci">給程式助手的指示</label><input id="ci" class="grow" placeholder="告訴它要改什麼…" style="min-height:40px;border:0;background:transparent;flex-basis:240px"><span class="s12 c3">qwen2.5-coder:14b · 每一步先問我</span><button type="button" class="icon send" data-do="demo" aria-label="送出">${ico(I.send, 18, 2.2)}</button></div></section></div>`;

  /* ── 我的任務 ── */
  const pct = j => j.progress != null ? ` ${+j.progress}%` : "";
  const jobTag = j => {
    const [c, t] = { queued: ["queued", j.position ? `排隊第 ${+j.position} 位` : "排隊中"], running: ["running", "處理中" + pct(j)], failed: ["failed", "沒有完成"], cancelled: ["", "已取消"], scheduled: ["", "等待排程"] }[j.status] || ["done", "完成"];
    return `<span class="tag ${c}">${t}</span>`;
  };
  function jobAct(j) {
    const b = (d, v, t, c = "") => `<button type="button" class="btn sm ${c}" data-do="${d}" data-v="${esc(v)}">${t}</button>`;
    if (DEMO) return j.fix ? b("demo", "", j.fix) : j.status === "queued" ? b("demo", "", "取消", "ghost") : j.conv ? b("open", j.conv, "打開", "ghost") : b("demo", "", "看逐字稿", "ghost");
    if (j.conv) return j.status === "failed" && j.newest ? b("retry", j.conv, "再試一次") : b("open", j.conv, "打開", "ghost") + (active(j) ? b("cancel", j.conv, "取消", "ghost") : "");
    if (j.rec) return j.status === "failed" ? b("voxretry", j.rec, "重新轉錄") : voxLink(j.status === "done" ? "看逐字稿" : "到 VoxLink", "ghost");
    return /^(https?:\/\/|\/(?!\/))/.test(j.result_url || "") ? `<a class="btn sm ghost" href="${esc(j.result_url)}">打開</a>` : "";
  }
  function tasksSync() {
    const l = data.jobs(), q = l.filter(active), bad = l.filter(todo), done = l.filter(j => j.status === "done" && j.at && L.sameDay(j.at));
    const chat = done.filter(j => j.lane === "llm").length, asr = done.filter(j => j.lane === "asr").length, eta = q.find(j => j.eta_text)?.eta_text;
    const d = DEMO?.doneToday || { n: done.length, sub: [chat && `${chat} 個對話`, asr && `${asr} 個轉錄`].filter(Boolean).join("、") || "今天還沒有完成的工作" };
    const stat = (t, n, sub, c = "") => `<div class="stat ${c}"><span>${t}</span><b>${n}</b><span>${esc(sub)}</span></div>`;
    const login = DEMO || back || !probe.vox || probe.voxQueue ? "" : `<div class="card row"><span style="flex:1 1 200px">${probe.vox === "down" ? "VoxLink 沒有回應，暫時看不到轉錄工作。" : "登入 VoxLink 後，轉錄工作也會列在這裡。"}</span>${probe.vox === "down" ? "" : voxLink("到 VoxLink 登入")}</div>`;
    const row = j => { const t = [...j.title]; return `<tr><th scope="row" class="mono">${esc(j.id)}</th><td>${j.lane === "asr" ? "轉錄 · VOXLINK" : esc(j.app)}</td><td style="overflow-wrap:anywhere">${esc(t.slice(0, 60).join(""))}${t.length > 60 ? "…" : ""}</td><td>${jobTag(j)}${j.error_hint || j.eta_text ? `<div class="s12 c3" style="margin-top:4px">${esc(j.error_hint || j.eta_text)}</div>` : ""}</td><td>${jobAct(j)}</td></tr>`; };
    paint($("#page"), `<div class="pad"><div class="stats">${stat("進行中", q.length, eta && DEMO ? `最快的${eta}` : q.length ? "完成時會通知你" : "沒有在等的工作")}${stat("今天完成", d.n, d.sub)}${stat("需要你處理", bad.length, bad.length ? "看下面的原因，再決定要不要重試" : "沒有問題", bad.length ? "bad" : "")}</div>${login}
      ${l.length ? `<div class="scroll" tabindex="0" role="region" aria-label="任務清單"><table class="t" style="min-width:720px"><thead><tr><th scope="col" style="width:11%">任務編號</th><th scope="col" style="width:14%">類型</th><th scope="col" style="width:33%">內容</th><th scope="col" style="width:24%">狀態</th><th scope="col" style="width:18%"><span class="sr">動作</span></th></tr></thead><tbody>${l.slice(0, 100).map(row).join("")}</tbody></table></div>` : '<div class="empty">還沒有任務。送出對話或上傳錄音後，會在這裡看到進度。</div>'}
      ${DEMO ? "" : '<p class="s13 c3">對話只列出這台瀏覽器送出的；轉錄列出進行中的和最近 5 筆。</p>'}</div>`);
  }

  /* ── 模型 ── */
  function modelsSync() {
    const def = defModel(), b = (d, v, t, c = "") => `<button type="button" class="btn sm ${c}" data-do="${d}" data-v="${esc(v)}">${t}</button>`;
    const rows = models().map(m => ({ ...m, act: m.state === "off" || m.tool ? "" : m.code ? b("go", "code", "到程式助手") : b("chatwith", m.id, "開始對話") + (m.id === def ? "" : " " + b("default", m.id, "設為預設", "ghost")) }));
    if (!DEMO) {
      const sv = L.services(probe, []), of = id => sv.find(x => x.id === id);
      rows.push({ id: "語音轉文字", good: "錄音轉逐字稿，VOXLINK 使用", speed: "", svc: of("asr"), act: voxLink("到 VoxLink") }, { id: "生圖", good: "用文字描述產生圖片", speed: "", svc: of("image"), act: "" });
    }
    const st = m => m.svc ? `<span class="tag ${m.svc.status}">${ST[m.svc.status]}</span>${m.svc.note ? `<div class="s12 c3" style="margin-top:4px">${esc(m.svc.note)}</div>` : ""}`
      : m.state === "loaded" ? `<span class="tag loaded">${DEMO ? "已載入" : "剛用過"}</span>`
      : `<span class="s13 ${m.state === "off" ? "c3" : "c2"}">${m.state === "off" ? esc(m.note) : probe.ids || DEMO ? "可用，需載入" : probe.chat === "down" ? "主機沒有回應" : probe.chat ? "輸入金鑰後才知道" : "檢查中"}</span>`;
    paint($("#page"), `<div class="pad" style="gap:16px"><p class="c2" style="max-width:720px">挑一個適合這件事的模型就好。${DEMO ? "已載入" : "剛用過"}的模型會馬上回應；其他的第一次用要等它載入，約 ${DEMO ? "20" : "10–50"} 秒。</p>${["nokey", "badkey"].includes(probe.chat) ? '<div><button type="button" class="btn pri" data-do="key">輸入 API 金鑰</button></div>' : ""}
      <div class="scroll" tabindex="0" role="region" aria-label="模型清單"><table class="t" style="min-width:760px"><thead><tr><th scope="col" style="width:20%">模型</th><th scope="col" style="width:25%">擅長</th><th scope="col" style="width:16%">速度</th><th scope="col" style="width:15%">現在狀態</th><th scope="col" style="width:24%"><span class="sr">動作</span></th></tr></thead><tbody>${rows.map(m => `<tr><th scope="row"><div class="b">${esc(m.id)}</div>${m.id === def ? '<div class="s12 c3" style="font-weight:400">你的預設</div>' : ""}</th><td>${esc(m.good)}</td><td class="c2">${esc(m.speed)}</td><td>${st(m)}</td><td>${m.act}</td></tr>`).join("")}</tbody></table></div>
      <p class="s13 c3">想加新模型？請找管理者下載，這裡只列出大家都能用的。</p></div>`);
  }

  /* ── 服務狀態 ── */
  const TABS = [["overview", "總覽"], ["queue", "佇列"], ["schedule", "排程"]];
  const chips = (list, on, act) => list.map(([v, t]) => `<button type="button" class="chip" data-do="${act}" data-v="${v}" aria-pressed="${v === on}">${t}</button>`).join("");
  function statusPage() {
    const top = '<div id="s1" style="display:flex;flex-direction:column;gap:20px"></div>';
    const over = () => `${top}<div class="row" style="gap:8px"><span id="s2" class="row" style="gap:8px"></span><span class="grow"></span><label class="sr" for="sq">搜尋服務</label><input id="sq" class="field s13" style="width:200px" placeholder="搜尋服務" value="${esc(S.svcQuery)}"></div><div id="s3" class="groups"></div>
      <section class="row" style="border:1px dashed var(--line);border-radius:16px;padding:14px 20px"><div style="flex:1 1 320px"><div class="b">GPU、記憶體和各節點的原始數據在管理後台</div><div class="s13 c3">這頁只放會影響你使用的資訊。</div></div><a class="btn b" href="../#/admin" target="_blank" rel="noopener">開啟管理後台</a></section>`;
    $("#page").innerHTML = `<div class="pad status"><div class="tabs" role="tablist" aria-label="服務狀態分類">${TABS.map(([v, t]) => `<button type="button" role="tab" id="tab-${v}" data-do="tab" data-v="${v}" aria-controls="spanel" aria-selected="${v === S.arg}" tabindex="${v === S.arg ? 0 : -1}">${t}</button>`).join("")}</div>
      <div id="spanel" role="tabpanel" aria-labelledby="tab-${S.arg}" style="display:flex;flex-direction:column;gap:20px">${S.arg === "overview" ? over() : top}</div></div>`;
    if ($("#sq")) $("#sq").oninput = e => { S.svcQuery = e.target.value; statusSync(); };
    statusSync();
  }
  const statusSync = () => { if ($("#s1")) ({ overview, queue, schedule })[S.arg](); };
  function overview() {
    const h = data.headline(), sv = data.services(), ln = data.lanes(), n = st => sv.filter(x => x.status === st).length, ev = data.events(), next = nextEvent(ev);
    const live = DEMO ? ln : ln.filter(l => l.health !== "planned"), wait = ln.reduce((a, l) => a + (l.waiting || 0), 0), blind = !DEMO && live.some(l => l.waiting == null), mine = data.jobs().filter(active);
    const card = (v, t, b, s, c = "") => `<button type="button" class="stat ${c}" data-do="tab" data-v="${v}"><span>${t}</span><b>${esc(b)}</b><span>${esc(s)}</span></button>`;
    paint($("#s1"), `<section class="banner ${esc(h.tone)}"><span class="dot big ${esc(h.tone)}" aria-hidden="true"></span><div><h2>${esc(h.title)}</h2><div class="c2">${esc(h.sub)}</div></div></section>
      <div class="stats">${card("overview", "服務", sv.length, ["ok", "slow", "down", "unknown", "planned"].filter(n).map(s => `${n(s)} ${ST[s]}`).join(" · "))}${card("queue", "佇列", `${live.length} 條`, `共 ${wait} 個任務在等${blind ? "（部分看不到）" : ""}`)}${card("queue", "你的任務", mine.length, mine.length ? (DEMO ? "最快約 3 分鐘後開始" : "進行中") : "沒有在等的工作", "mine")}${card("schedule", "接下來的排程", next ? hm(next.start) : "—", next ? `${next.title}${next.impact_text ? "，" + next.impact_text : ""}` : ev ? "未來 7 天沒有" : NOT_YET)}</div>`);
    paint($("#s2"), chips([["all", "全部"], ["issues", "有狀況的"], ["mine", "我常用的"]], S.svcFilter, "svcf"));
    const q = S.svcQuery.trim().toLowerCase(), groups = [...new Set(sv.map(x => x.group))];
    const show = x => (S.svcFilter === "all" || (S.svcFilter === "mine" ? x.used_by_me : ["slow", "down"].includes(x.status))) && (!q || (x.name + x.note).toLowerCase().includes(q));
    const svc = x => `<div class="svc"><span class="dot ${esc(x.status)}" aria-hidden="true"></span><div class="grow">${esc(x.name)}${x.note ? `<div class="s12 c3">${esc(x.note)}</div>` : ""}</div><span class="st ${esc(x.status)}">${ST[x.status] || esc(x.status)}</span></div>`;
    paint($("#s3"), groups.map(g => {
      const all = sv.filter(x => x.group === g);
      return `<section class="card group"><header><h3>${esc(g)}</h3><span class="s12 c3">${all.filter(x => x.status === "ok").length} / ${all.length} 正常</span></header>${all.filter(show).map(svc).join("") || '<div class="svc s13 c3">這組沒有符合篩選的服務</div>'}</section>`;
    }).join(""));
  }
  function queue() {
    const ln = data.lanes(), l = ln.find(x => x.id === S.lane) || ln[0], num = v => v == null ? "—" : +v, on = get("pulse.mute") !== "1";
    const jr = j => `<div class="jobr ${j.owner_is_me ? "mine" : ""}"><span class="mono s12 c3" style="min-width:56px">${esc(j.id)}</span><div style="flex:1 1 220px;min-width:0"><div class="b ell">${esc(j.title)}</div><div class="s12 c3">${esc(j.who || (j.owner_is_me ? "你" : "其他人"))} · ${esc(j.app)}</div></div>${j.status === "running" && j.progress != null ? `<span class="bar" role="progressbar" aria-label="進度" aria-valuenow="${+j.progress}" aria-valuemin="0" aria-valuemax="100"><i style="width:${+j.progress}%"></i></span>` : ""}<span class="s13 b ${j.status === "running" ? "cac" : "c2"}">${j.status === "running" ? "處理中" + pct(j) : j.status === "scheduled" ? "等待排程" : j.position ? `第 ${+j.position} 位` : "排隊中"}</span><span class="s12 c3">${esc(j.eta_text || "")}</span></div>`;
    const row = x => `<tr class="${x.id === l.id ? "on" : ""}"><th scope="row"><button type="button" class="lanebtn" data-do="lanepick" data-v="${esc(x.id)}" aria-pressed="${x.id === l.id}"><span class="dot ${esc(x.health)}" aria-hidden="true"></span>${esc(x.name)}</button></th><td class="c2">${esc(x.where)}</td><td>${num(x.running)}</td><td>${num(x.waiting)}</td><td class="c2"${x.health === "slow" ? ' style="color:var(--warn)"' : ""}>${esc(x.wait_text)}</td><td class="b cac">${+x.my_count || "—"}</td></tr>`;
    const none = l.health === "planned" ? "這條佇列還在規劃中。" : l.running == null ? "目前沒有你的任務。" : l.running + l.waiting ? "裡面沒有你的任務。" : "這條佇列現在是空的，送進來會馬上開始。";
    paint($("#s1"), `<div class="row"><p class="c2" style="flex:1 1 360px">每種工作有自己的佇列${DEMO ? "，互不卡住" : "；用同一張顯示卡的會輪流使用"}。點一條佇列看裡面的任務。</p><button type="button" class="chip" data-do="mute" aria-pressed="${on}">我的任務完成時通知我</button></div>
      <div class="scroll" tabindex="0" role="region" aria-label="佇列總表"><table class="t" style="min-width:680px"><thead><tr><th scope="col" style="width:30%">佇列</th><th scope="col" style="width:15%">在哪跑</th><th scope="col" style="width:12%">處理中</th><th scope="col" style="width:11%">在等</th><th scope="col" style="width:22%">新任務要等</th><th scope="col" style="width:10%">你的</th></tr></thead><tbody>${ln.map(row).join("")}</tbody></table></div>
      <section class="card" style="display:flex;flex-direction:column;gap:10px"><div class="row" style="gap:8px"><h3 class="grow" style="font-size:16px">${esc(l.name)}</h3><span class="s13 c3">${esc(l.where)}${l.health === "planned" ? " · 規劃中" : DEMO || back ? ` · 新任務要等 ${esc(l.wait_text)}` : ""}</span></div>${(l.jobs || []).map(jr).join("") || `<div class="s13 c3" style="padding:8px 0">${none}</div>`}${l.login ? `<div>${voxLink("到 VoxLink 登入")}</div>` : ""}<div class="s12 c3">${esc(l.note || (DEMO || back ? "別人的任務只顯示類型，不顯示內容。" : ""))}</div></section>`);
  }
  const TYPE = { mine: "你的", maintenance: "維護", reservation: "預約", batch: "批次", update: "更新" };
  const hm = s => new Date(s).toLocaleTimeString("zh-TW", { hour: "2-digit", minute: "2-digit", hour12: false });
  const upcoming = ev => (ev || []).filter(e => (DEMO || new Date(e.end || e.start) >= Date.now()) && new Date(e.start) < Date.now() + 7 * 864e5).sort((a, b) => new Date(a.start) - new Date(b.start));
  const nextEvent = ev => DEMO ? ev[0] : upcoming(ev).find(e => new Date(e.start) > Date.now());
  function schedule() {
    const ev = data.events();
    if (!ev) return paint($("#s1"), '<div class="empty"><div class="b">排程資料尚未接上</div><p class="s13" style="margin-top:4px">接上後，維護、GPU 預約和夜間批次會依日期列在這裡。</p></div>');
    const days = new Map();
    for (const e of upcoming(ev)) if (S.schFilter === "all" || e.type === S.schFilter) { const k = new Date(e.start).toDateString(); days.set(k, [...(days.get(k) || []), e]); }
    const name = k => { const d = new Date(k), diff = Math.round((d - new Date(new Date().toDateString())) / 864e5); return `${["今天 ", "明天 "][diff] || ""}${d.getMonth() + 1}/${d.getDate()}（${"日一二三四五六"[d.getDay()]}）`; };
    const row = e => `<div class="ev"><span class="mono s13" style="width:108px">${hm(e.start)}${e.end ? "–" + hm(e.end) : ""}</span><span class="tag s12 ${esc(e.type)}">${TYPE[e.type] || esc(e.type)}</span><div style="flex:1 1 240px;min-width:0"><div class="b">${esc(e.title)}</div><div class="s13 c3">${esc(e.impact_text)}</div></div><span class="s12 c3">${esc((e.lanes || []).join("、"))}</span></div>`;
    paint($("#s1"), `<div class="row" style="gap:8px">${chips([["all", "全部"], ["mine", "你的"], ["maintenance", "維護"], ["reservation", "預約"], ["batch", "批次"]], S.schFilter, "schf")}<span class="grow"></span><span class="s13 c3">未來 7 天</span></div>${[...days].map(([k, es]) => `<section><h3 class="c3" style="font-size:14px;margin-bottom:8px">${name(k)}</h3><div class="card" style="padding:0 16px">${es.map(row).join("")}</div></section>`).join("") || '<div class="empty">這個分類在未來 7 天沒有排程。</div>'}`);
  }

  /* ── 設定 ── */
  const SETS = [["general", "一般"], ["connectors", "連接器"], ["plugins", "外掛"], ["mcp", "本機 MCP 伺服器"]];
  function settingsSync() {
    const li = (mark, name, sub, act) => `<div class="li"><span class="mark" aria-hidden="true">${mark}</span><div class="grow"><div class="b">${name}</div><div class="s13 c3">${sub}</div></div>${act}</div>`;
    const soon = `<span class="s13 c3 nowrap">${NOT_YET}</span>`, top = (t, p, b = "") => `<div class="row" style="align-items:flex-start"><div style="flex:1 1 300px"><h2>${t}</h2><p class="c2" style="font-size:14px">${p}</p></div>${b}</div>`;
    const cfg = (t, p, c) => `<div class="li" style="flex-wrap:wrap"><div style="flex:1 1 220px"><div class="b">${t}</div><div class="s13 c3">${p}</div></div>${c}</div>`;
    const opt = (v, t, c) => `<option value="${esc(v)}"${v === c ? " selected" : ""}>${esc(t)}</option>`;
    const off = DEMO ? 'data-do="demo"' : dim(NOT_YET);
    const general = () => {
      const th = get("pulse.theme"), has = get(KEY), state = !has ? "還沒設定，要有金鑰才能用模型" : { ok: "已設定，可以使用", badkey: "已設定，但金鑰不對", down: "已設定，主機沒有回應" }[probe.chat] || "已設定";
      return `<h2>一般</h2><div class="list">${cfg("外觀", "淺色、深色，或跟著系統", `<select class="field" data-set="theme" aria-label="外觀">${opt("", "跟隨系統", th)}${opt("light", "淺色", th)}${opt("dark", "深色", th)}</select>`)}
        ${cfg("預設模型", "開新對話時先用這個", `<select class="field" data-set="model" aria-label="預設模型">${chatModels().filter(m => m.state !== "off").map(m => opt(m.id, m.id, defModel())).join("")}</select>`)}
        ${DEMO ? "" : cfg("API 金鑰", state, `<button type="button" class="btn" data-do="key">${has ? "更換" : "輸入金鑰"}</button>${has ? '<button type="button" class="btn ghost" data-do="keydel">清除</button>' : ""}`) + cfg("顯示名稱", "只用在這台瀏覽器的側邊欄", `<input class="field" data-set="name" aria-label="顯示名稱" maxlength="20" value="${esc(get("pulse.name"))}" placeholder="你的名字">`)}</div>`;
    };
    const connectors = () => {
      const on = !!probe.voxQueue, others = [["知", "課程筆記（知識蒸餾）", "整理好的講義與重點"], ["G", "Google Drive", "讀取你的文件與簡報"], ["GH", "GitHub", "讀取程式庫與議題"], ["N", "Notion", "讀取筆記頁面"]];
      const rows = DEMO ? DEMO.connectors.map(([m, n, s]) => li(m, n, s + (S.conn[n] ? " · 已連接" : ""), `<button type="button" class="btn sm ${S.conn[n] ? "ghost" : "pri"}" data-do="conn" data-v="${n}">${S.conn[n] ? "中斷連接" : "連接"}</button>`)).join("")
        : li("V", "VOXLINK 逐字稿", on ? "在輸入框的「＋」選一份加入對話" : probe.vox === "down" ? "VoxLink 沒有回應" : "登入 VoxLink 後就會自動連上", on ? '<span class="tag ok">已連接</span>' : voxLink("登入", "pri")) + others.map(c => li(...c, soon)).join("");
      return top("連接器", "讓模型讀取其他 App 和服務的內容，回答時就有更多脈絡。", `<button type="button" class="btn" ${off}>瀏覽連接器</button>`) + `<div class="list">${rows}<div class="li"><button type="button" class="act" style="display:flex;align-items:center;gap:8px;font-size:14px" ${off}>${ico(I.plus, 16, 2)}新增自訂連接器（遠端 MCP 網址）</button></div></div>`;
    };
    const plugins = () => {
      const l = DEMO?.plugins || [["OC", "Open Code", "程式助手，在終端機使用"], ["A", "Aider", "另一個終端機程式代理"], ["C", "Continue", "在 VS Code 裡用本機模型"], ["LC", "LangChain 工作流", "把多個步驟串成自動流程"]];
      const act = (m, n, on) => !DEMO ? (m === "OC" ? '<button type="button" class="btn sm" data-do="go" data-v="code">看怎麼用</button>' : soon) : on === null ? '<span class="s13 c3">規劃中</span>' : `<button type="button" class="sw" role="switch" aria-checked="${S.plug[n]}" aria-label="${n}" data-do="plug" data-v="${n}"><i></i></button>`;
      return top("外掛", DEMO ? "裝在這台主機上、會用到模型的工具。停用後不會再送任務進佇列。" : "會用到模型的工具。Open Code 目前在你自己的電腦上執行，這裡還不能開關。") + `<div class="list">${l.map(([m, n, s, on]) => li(m, n, s, act(m, n, on))).join("")}</div>`;
    };
    const mcp = () => top("本機 MCP 伺服器", "跑在這台主機上的工具，模型可以呼叫它們讀檔、查資料庫。", `<button type="button" class="btn" ${off}>新增伺服器</button>`)
      + (DEMO ? `<div class="list">${DEMO.mcps.map(([n, s, t]) => `<div class="li"><span class="dot ok" aria-hidden="true"></span><div class="grow"><div class="b mono" style="font-size:14px">${n}</div><div class="s13 c3">${s}</div></div><span class="s13 c2">${t}</span><button type="button" class="btn sm" data-do="demo">設定</button></div>`).join("")}</div>`
        : '<div class="empty"><div class="b">還沒有 MCP 伺服器</div><p class="s13" style="margin-top:4px">要先定好工具可以讀哪些資料，之後才會開放新增。</p></div>');
    paint($("#page"), `<div class="set"><nav aria-label="設定分類">${SETS.map(([v, t]) => `<button type="button" data-do="go" data-v="settings/${v}"${v === S.arg ? ' aria-current="page"' : ""}>${t}</button>`).join("")}</nav><div>${{ general, connectors, plugins, mcp }[S.arg]()}</div></div>`);
  }

  /* ── 通知、對話框 ── */
  let tid = 0;
  function toast(title, sub = "", act) {
    const t = { id: ++tid, title, sub, act }; S.toasts = [...S.toasts, t].slice(-3); toasts();
    if (!act) setTimeout(() => { S.toasts = S.toasts.filter(x => x !== t); toasts(); }, 6000);      // 完成通知留著等人關，提示自己消失
  }
  const toasts = () => paint($("#toasts"), S.toasts.map(t => `<div class="toast"><span class="dot ok" style="margin-top:8px" aria-hidden="true"></span><div class="grow"><div class="b" style="overflow-wrap:anywhere">${esc(t.title)}</div>${t.sub ? `<div class="s13" style="opacity:.85">${esc(t.sub)}</div>` : ""}${t.act ? `<button type="button" class="go" data-do="toastgo" data-v="${t.id}">${esc(t.act.label)}</button>` : ""}</div><button type="button" class="icon" data-do="untoast" data-v="${t.id}" aria-label="關閉通知">${ico(I.x, 16, 2)}</button></div>`).join(""));
  function dlg(html, onok) {
    const d = $("#dlg"); d.innerHTML = html; d.returnValue = "";
    d.onclose = () => { d.innerHTML = ""; if (d.returnValue === "ok") onok?.(); };
    if (!d.open) d.showModal();
  }
  // 單一輸入框的對話框：Enter 送出，空白不送
  function askText({ title, text = "", label, type = "text", value = "", max = 500 }, onok) {
    let v = value;
    dlg(`<form method="dialog"><h2>${title}</h2>${text ? `<p class="c2">${text}</p>` : ""}<label class="sr" for="dv">${label}</label><input class="field" id="dv" type="${type}" maxlength="${max}" autocomplete="off" value="${esc(value)}"><div class="end"><button type="button" class="btn" data-do="dlgx">取消</button><button class="btn pri" value="ok">儲存</button></div></form>`, () => { if (v.trim()) onok(v.trim()); });
    $("#dv").oninput = e => { v = e.target.value; }; $("#dv").focus();
  }
  const ask = (title, text, ok, onok) => dlg(`<form method="dialog"><h2>${title}</h2><p class="c2">${esc(text)}</p><div class="end"><button type="button" class="btn" data-do="dlgx">取消</button><button class="btn danger" value="ok">${ok}</button></div></form>`, onok);
  const askKey = then => askText({ title: "輸入 API 金鑰", text: "向管理者索取。只存在這台瀏覽器，共用的電腦請不要輸入。", label: "API 金鑰", type: "password" },
    v => { put(KEY, v); probe = { ...probe, chat: null, ids: null }; sync(); then?.(); refresh(); });

  /* ── 動作 ── */
  // 立刻切頁，不等 hashchange（不然按「新對話」後馬上送出，訊息會進到舊對話）
  const go = h => { location.hash = "#/" + h; route(); };
  const copy = async t => { try { await navigator.clipboard.writeText(t); toast("已複製"); } catch { toast("瀏覽器不允許複製，請手動選取"); } };
  const A = {
    go: v => go(v), open: v => go("chat/" + v),
    new: () => { S.files = []; S.pics = []; S.draft = ""; S.model = ""; go("chat"); },
    slim: () => { S.slim = !S.slim; if (!narrow.matches) put("pulse.side", S.slim ? "slim" : ""); side(); },
    dark: () => { put("pulse.theme", dark() ? "light" : "dark"); theme(); sync(); },
    model: v => { S.model = v; chatSync(); $("#ta")?.focus(); },
    tab: v => go("status/" + v), lane: v => { S.lane = v; go("status/queue"); }, lanepick: v => { S.lane = v; statusSync(); },
    svcf: v => { S.svcFilter = v; statusSync(); }, schf: v => { S.schFilter = v; statusSync(); },
    mute: () => { put("pulse.mute", get("pulse.mute") === "1" ? "" : "1"); statusSync(); },
    tool: v => { if (DEMO) S.tools[v] = !S.tools[v]; else put("pulse.think", get("pulse.think") === "1" ? "" : "1"); S.pop = "tools"; chatSync(); },
    rmfile: v => { S.files.splice(+v, 1); chatSync(); }, rmpic: v => { S.pics.splice(+v, 1); chatSync(); },
    pickfile: () => $("#file").click(), pickvox: pickVox,
    vox: async (v, el) => {
      const name = el.dataset.name; $("#dlg").close();
      const r = await fetch(`${VOX}/recordings/${+v}/transcript?format=txt`).catch(() => null);
      if (!r?.ok) return toast("逐字稿讀不到", name);
      addText(name, "VOXLINK", await r.text());
    },
    cancel: v => { if (DEMO) { S.demoCancel = true; return chatSync(); } S.runs.get(v)?.ctrl.abort(); },
    again: () => { const c = cur(); if (DEMO) return A.demo(); if (c) rerun(c); },
    retry: v => { const c = conv(v); S.model = c.model || ""; rerun(c); go("chat/" + v); },
    voxretry: async v => { const r = await fetch(`${VOX}/recordings/${+v}/retry`, { method: "POST" }).catch(() => null); toast(r?.ok ? "已重新排入轉錄" : "沒有成功，請到 VoxLink 看原因"); refresh(true); },
    copy: (_, el) => copy(cur()?.msgs[[...$("#wrap").children].indexOf(el.closest(".ai"))]?.content || ""),
    copycmd: (_, el) => copy($("pre", el.parentElement).textContent),
    star: v => { const c = conv(v); c.star = !c.star; saveConv(c); sync(); },
    rename: v => { const c = conv(v); askText({ title: "改對話名稱", label: "名稱", value: c.title, max: 60 }, t => { c.title = t; saveConv(c); sync(); }); },
    del: v => ask("刪除這個對話？", `「${conv(v).title}」刪掉後救不回來。`, "刪除", () => {
      S.runs.get(v)?.ctrl.abort(); convs = convs.filter(c => c.id !== v);
      if (!DEMO) tx("readwrite", s => s.delete(v)).catch(() => toast("沒有刪掉瀏覽器裡的紀錄", "重新整理後再試一次"));
      if (S.page === "chat" && S.arg === v) go("chat"); else sync();
    }),
    dlgx: () => $("#dlg").close(),
    codeeg: v => { S.code = v; if (DEMO) S.codeOn = true; codePage(); $("#ct")?.focus(); },
    codeback: () => { S.codeOn = false; S.approved = false; codePage(); },
    deploy: () => { S.deploy = !S.deploy; codePage(); $("[data-do=deploy]").focus(); }, approve: () => { S.approved = true; codePage(); },
    chatwith: v => { A.new(); S.model = v; chatSync(); }, default: v => { put("pulse.model", v); S.model = ""; toast(`預設模型改成 ${v}`); sync(); },
    key: () => askKey(), keydel: () => ask("清除 API 金鑰？", "Portal 的對話也用同一把金鑰，清除後兩邊都要重新輸入。", "清除", () => { put(KEY, ""); refresh(); }),
    conn: v => { S.conn[v] = !S.conn[v]; sync(); }, plug: v => { S.plug[v] = !S.plug[v]; sync(); }, demo: () => toast("這是示範畫面，按鈕沒有作用"),
    untoast: v => { S.toasts = S.toasts.filter(t => t.id !== +v); toasts(); },
    toastgo: v => { const t = S.toasts.find(x => x.id === +v); A.untoast(v); if (t) t.act.open ? A.open(t.act.open) : go(t.act.go); },
  };
  const popSync = () => { side(); account(); chatSync(); };
  const trigger = p => $(`[data-do=pop][data-v=${p}]`);
  document.addEventListener("click", e => {
    const el = e.target.closest("[data-do]"), was = S.pop;
    if (el?.dataset.do === "pop") {
      S.pop = was === el.dataset.v ? "" : el.dataset.v; popSync();
      (S.pop ? $(".menu button:not(:disabled), .menu a") : trigger(was))?.focus({ preventScroll: true });
      return;
    }
    if (was && (el || !e.target.closest(".menu") || e.target.closest("a"))) S.pop = "";
    if (el) A[el.dataset.do]?.(el.dataset.v, el);
    if (was) { popSync(); if (!S.pop && document.activeElement === document.body) trigger(was)?.focus({ preventScroll: true }); }
  });
  document.addEventListener("change", e => {
    const k = e.target.dataset.set; if (!k) return;
    put("pulse." + k, e.target.value.trim()); if (k === "theme") theme(); if (k === "model") S.model = ""; side();
  });
  document.addEventListener("keydown", e => {
    if (e.key === "Escape" && S.pop) { const p = S.pop; S.pop = ""; popSync(); trigger(p)?.focus(); return; }
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key]; if (!step) return;
    const tab = e.target.closest("[role=tab]"), menu = e.target.closest("[role=menu]");
    if (tab) { e.preventDefault(); go("status/" + TABS[(TABS.findIndex(t => t[0] === S.arg) + step + TABS.length) % TABS.length][0]); }
    else if (menu) { const l = [...menu.querySelectorAll("[role=menuitem]")]; e.preventDefault(); l[(l.indexOf(document.activeElement) + step + l.length) % l.length].focus(); }
  });

  /* ── 路由與更新 ── */
  const PAGES = { chat: chatPage, chats: chatsPage, code: codePage, tasks: tasksSync, models: modelsSync, status: statusPage, settings: settingsSync };
  const SUB = { status: [TABS, "overview"], settings: [SETS, "connectors"] };
  let routed = null;
  function route() {
    routed = location.hash;
    const [p, a = ""] = location.hash.replace(/^#\/?/, "").split("/"), from = S.page, onTab = document.activeElement?.getAttribute("role") === "tab";
    S.page = Object.hasOwn(PAGES, p) ? p : "chat"; S.arg = a; S.pop = "";
    if (SUB[S.page] && !SUB[S.page][0].some(x => x[0] === a)) S.arg = SUB[S.page][1];
    if (S.page === "chat" && a) { const c = conv(a); if (c) S.model = c.model || ""; else S.arg = ""; }
    if (narrow.matches) S.slim = true;
    const h = HEAD[S.page]; document.title = `${h[0]} · Pulse 地端 LLM`;
    paint($("#head"), `<h1>${h[0]}</h1><div class="s13 c3">${h[1]}</div>`);
    const page = $("#page"); last.delete(page); page.innerHTML = ""; page.scrollTop = 0; PAGES[S.page](); side(); account();
    if (onTab) $(`#tab-${S.arg}`)?.focus();
    if (["tasks", "status", "settings", "models"].includes(S.page) && S.page !== from) refresh(true);
  }
  function sync() {
    side(); chatSync();
    if (S.page === "settings" && document.activeElement?.dataset.set) return;      // 正在改設定，別重畫
    ({ chats: chatsSync, tasks: tasksSync, models: modelsSync, status: statusSync, settings: settingsSync })[S.page]?.();
  }
  theme(); sysDark.onchange = theme;
  narrow.onchange = () => { S.slim = narrow.matches || get("pulse.side") === "slim"; side(); };
  (async () => {
    await loadConvs();
    if (DEMO) {
      $("#demobar").innerHTML = '<div class="demobar"><span>示範模式：畫面上的資料都是假的，給設計對照用。</span><a href="./">看正式畫面</a></div>';
      if (!location.hash) history.replaceState(null, "", "#/chat/demo-1");
      toast(DEMO.toast.title, DEMO.toast.sub, { go: "tasks", label: "看結果" });
    }
    route(); window.addEventListener("hashchange", () => { if (location.hash !== routed) route(); });
    refresh();
    setInterval(() => { if (!document.hidden) refresh(); }, 20000);
    // 另一個分頁可能改過對話：回來時重讀（有回答在跑就不動）
    document.addEventListener("visibilitychange", async () => { if (document.hidden || DEMO) return; if (!S.runs.size) await loadConvs(); refresh(true); });
  })();
})();
