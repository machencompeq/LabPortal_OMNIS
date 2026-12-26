/* 3D 建模的網頁。畫面照 designs/omnis-ui 的設計稿（m3d、m3d-new、m3d-job、m3d-one、m3d-check），數字和圖全部從 web.py 來。
   沒有的資料寫「還沒有」「還沒量」，還沒接的功能寫「尚未接線」，不放假數字。
   © 2026 Ming-An Chen. All rights reserved. */
(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const esc = s => String(s == null ? "" : s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const IC = {
    home: '<path d="M3 11 12 4l9 7"/><path d="M5 10v10h14V10"/>', list: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
    wrench: '<path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L4 17l3 3 5.3-5.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.5-.5-.5-2.5z"/>', book: '<path d="M4 5a2 2 0 0 1 2-2h14v16H6a2 2 0 0 0-2 2z"/><path d="M4 19a2 2 0 0 1 2-2h14"/>',
    globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>', factory: '<path d="M3 21V9l6 4V9l6 4V5h6v16z"/>',
    server: '<rect x="3" y="4" width="18" height="7" rx="1.5"/><rect x="3" y="13" width="18" height="7" rx="1.5"/><path d="M7 7.5h.01M7 16.5h.01"/>', mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
    cube: '<path d="M12 3 4 7.5v9L12 21l8-4.5v-9z"/><path d="M4 7.5 12 12l8-4.5M12 12v9"/>', plus: '<path d="M12 5v14M5 12h14"/>', upload: '<path d="M12 20V9M7 14l5-5 5 5M5 4h14"/>', dl: '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
    img: '<rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="8.5" cy="10" r="1.6"/><path d="m4 18 5.5-5 4 3.5 3-2.5 4 4"/>', stop: '<rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" stroke="none"/>',
    check: '<path d="M5 12l5 5 9-10"/>', alert: '<path d="M12 8v5M12 16.5v.5M10.3 3.9 2.4 18a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/>', trash: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
    film: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M10 9.5v5l4-2.5z"/>', zoom: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5M11 8v6M8 11h6"/>'
  };
  const icon = n => '<svg class="i" viewBox="0 0 24 24" aria-hidden="true">' + (IC[n] || "") + "</svg>";
  const pill = (text, cls) => '<span class="pill ' + (cls || "") + '">' + esc(text) + "</span>";
  const size = b => b >= 1 << 30 ? (b / (1 << 30)).toFixed(1) + " GB" : b >= 1 << 20 ? Math.round(b / (1 << 20)) + " MB" : Math.max(1, Math.round(b / 1024)) + " KB";
  const day = t => { const d = new Date(t * 1000); return d.getMonth() + 1 + "/" + d.getDate(); };
  const date = t => { const d = new Date(t * 1000); return d.getFullYear() + "-" + ("0" + (d.getMonth() + 1)).slice(-2) + "-" + ("0" + d.getDate()).slice(-2); };
  const wait = ms => new Promise(ok => setTimeout(ok, ms));
  const file = (id, p) => "files/" + id + "/out/" + p.split("/").map(encodeURIComponent).join("/");
  const PHOTO = /\.(jpe?g|png|webp|heic|heif)$/i, VIDEO = /\.(mp4|mov|m4v)$/i, MANY = 20;       // 跟 run.py 一樣：20 張以上當成繞著拍的
  const GEN_MIB = 10000;                         // 補角度借多少顯存，跟 run.py 的 GEN_MIB 一樣

  let sayTimer = 0;
  function say(text) {
    const e = $("say");
    e.textContent = text; e.hidden = false;
    clearTimeout(sayTimer); sayTimer = setTimeout(() => { e.hidden = true; }, 5000);
  }

  // ── 跟主機要資料 ───────────────────────────────────────
  class Out extends Error {}
  async function api(method, path, body) {
    let r;
    try {
      r = await fetch("api/" + path, { method, credentials: "same-origin", headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
    } catch (e) { throw new Error("連不上主機。確認有接校內網路，再試一次"); }
    const d = await r.json().catch(() => ({}));
    if (r.status === 401 && path !== "login") { door(); throw new Out("要先登入"); }
    if (!r.ok) throw new Error(d.error || (r.status === 502 || r.status === 504 ? "實驗室那台電腦沒有回應，可能關機或斷線了" : "主機沒有照做（" + r.status + "）"));
    return d;
  }

  // ── 外框 ─────────────────────────────────────────────
  function nav() {
    const apps = window.OMNIS_APPS || [], cats = window.OMNIS_CATEGORIES || {};
    const label = { TOOL: "工具", LEARNING: "學習", WEBAPP: "網頁應用", INDUSTRY: "產學", SYSTEM: "系統" }, n = k => apps.length ? apps.filter(a => a.cat === k).length : null;
    const item = (href, text, ico, count, on, color) => '<a class="nav-item" href="' + href + '"' + (on ? ' aria-current="page"' : "") + (color ? ' style="--c:' + esc(color) + '"' : "") + ">" + icon(ico) + "<span>" + esc(text) + "</span>" + (count != null ? '<span class="n">' + count + "</span>" : "") + "</a>";
    $("nav-body").innerHTML = "<h3>導覽</h3>" + item("/#/", "首頁", "home") + item("/#/table", "應用對帳表", "list", apps.length || null) +
      "<h3>分類</h3>" + [["TOOL", "wrench"], ["LEARNING", "book"], ["WEBAPP", "globe"], ["INDUSTRY", "factory"], ["SYSTEM", "server"]].map(c => item("/#/" + c[0], c[0] + " " + label[c[0]], c[1], n(c[0]), false, (cats[c[0]] || {}).color)).join("") +
      "<h3>常用</h3>" + item("/#/chat", "地端 LLM 對話", "wrench") + item("/voxlink/", "VoxLink（聲鏈）", "mic") + item("/learn/", "歷年課程", "book") + item("#/home", "3D 建模", "cube", null, true) +
      "<h3>管理</h3>" + item("/admin/", "共用後台", "server");
  }
  const drawer = on => { document.body.classList.toggle("nav-open", on); $("nav-toggle").setAttribute("aria-expanded", String(on)); };
  $("nav-toggle").onclick = () => drawer(true);
  $("nav-close").onclick = $("scrim").onclick = () => drawer(false);
  $("nav-body").addEventListener("click", e => { if (e.target.closest("a")) drawer(false); });
  $("who").onclick = async () => {
    if (!confirm("要登出這台裝置嗎？下次要再打一次鑰匙。")) return;
    await api("POST", "logout", {}).catch(() => {});
    door();
  };
  const TABS = [["home", "總覽"], ["new", "新增人像"], ["job", "處理進度"], ["one", "單一模型"], ["check", "驗收並排"]];
  const head = cur => '<div class="sys-head"><span class="nm">' + icon("cube") + '3D 建模</span><nav class="tabs" aria-label="3D 建模 分頁">' +
    TABS.map(t => '<a href="#/' + t[0] + '"' + (t[0] === cur ? ' aria-current="page"' : "") + ">" + t[1] + "</a>").join("") + '</nav><a class="back" href="/#/LEARNING">回學習分類</a></div>';
  const OPEN = { home: '<div data-design="m3d">', new: '<div data-design="m3d-new">', job: '<div data-design="m3d-job">', one: '<div data-design="m3d-one">', check: '<div data-design="m3d-check">' };

  let drawn = "";
  function draw(page, html, keep) {            // 內容沒變就不重畫：正在拖、正在選的不會被打斷
    const all = OPEN[page] + head(page) + html + "</div>";
    if (keep && all === drawn) return false;
    leave();
    const y = scrollY, open = [...document.querySelectorAll("#view details[open]")].map(d => d.id);
    $("view").className = "wrap"; $("view").innerHTML = drawn = all; $("who").hidden = false;
    drawn = all;
    open.forEach(id => { if (id && $(id)) $(id).open = true; });
    if (keep) scrollTo(0, y);
    const on = document.querySelector('.tabs a[aria-current="page"]');
    if (on && on.parentNode.scrollWidth > on.parentNode.clientWidth) on.parentNode.scrollLeft = on.offsetLeft - on.parentNode.offsetLeft - 40;
    return true;
  }
  const empty = (page, title, text) => draw(page, '<div class="a-head"><h1>' + title + '</h1><span class="sp"></span><a class="btn primary" href="#/new">' + icon("plus") + '新增人像</a></div><p class="empty">' + text + "</p>", true);

  // ── 登入：只有一把鑰匙 ───────────────────────────────────
  function door(why) {
    clearTimeout(timer);
    $("who").hidden = true; drawn = "";
    $("view").className = "wrap full";
    $("view").innerHTML = '<div class="m3-door"><form class="face front" id="door"><h1>登入 3D 建模</h1><p class="muted" style="margin:0 0 14px">照片和模型只有拿到鑰匙的人看得到。</p>' + (why ? '<div class="alert b" role="alert">' + icon("alert") + "<div><b>" + esc(why) + "</b></div></div>" : "") +
      '<input type="text" name="username" autocomplete="username" value="3d" hidden><label class="fld"><span>鑰匙</span><input class="inp" id="key" type="password" autocomplete="current-password" autocapitalize="off" spellcheck="false" required></label>' +
      '<button class="btn primary" style="width:100%;height:46px;justify-content:center;margin-top:4px;font-size:16px">登入</button><p class="keep">鑰匙放在實驗室電腦上。這台裝置登入一次可以用 90 天。</p></form></div>';
    $("door").onsubmit = e => { e.preventDefault(); enter($("key").value); };
  }
  async function enter(key) {
    try { await api("POST", "login", { key }); } catch (e) { return door(e.message); }
    route();
  }

  // ── 總覽 ─────────────────────────────────────────────
  let kind = "all";
  const STATE = j => j.state === "running" ? ["正在跑", "ok"] : j.state === "queued" ? ["排隊中", ""] : j.state === "uploading" ? ["還沒傳完", "dev"] : j.state === "stopped" ? ["停下來了", "bad"] :
    j.overlay && typeof j.overlay === "object" && j.overlay["過關"] === j.overlay["張數"] ? ["已完成", "ok"] : ["等驗收", "dev"];
  const chips = j => '<div class="steps" style="margin-top:8px">' + j.steps.map(s => '<span class="' + (s.state === "skip" ? "done" : s.state) + '">' + s.name + "</span>").join("") + "</div>";
  const percent = j => j.training ? j.training.percent : Math.round(100 * j.steps.filter(s => s.state === "done" || s.state === "skip").length / 12);
  function doing(j) {
    if (j.state === "uploading") return "照片還沒傳完";
    if (j.state === "queued") return j.ahead ? "前面還有 " + j.ahead + " 件" : "馬上開始";
    const now = j.steps.find(s => s.state === "now");
    return now ? "正在做「" + now.name + "」" + (now.text ? "：" + now.text : "") : "正在開始";
  }
  function homePage(d) {
    const L = d.jobs, groups = new Map();
    L.forEach(j => { if (!groups.has(j.name)) groups.set(j.name, []); groups.get(j.name).push(j); });
    const busy = L.filter(j => j.state === "running" || j.state === "queued" || j.state === "uploading"), stat = (k, v, u, more) => '<div class="stat"><div class="k">' + k + '</div><div class="v">' + v + " <small>" + u + "</small></div>" + (more ? '<div class="d">' + more + "</div>" : "") + "</div>";
    const [n, unit] = d.bytes ? size(d.bytes).split(" ") : ["0", "MB"];
    const seg = '<div class="seg" role="group" aria-label="種類">' + ["all", "高斯潑濺", "場景", "腳本產生"].map(k => '<button data-kind="' + k + '" aria-pressed="' + (k === kind) + '">' + (k === "all" ? "全部" : k) + "</button>").join("") + "</div>";
    const cards = kind === "all" || kind === "高斯潑濺" ? [...groups.values()].map(v => {
      const j = v.find(o => o.state === "done") || v[0], s = STATE(j);
      return '<a class="m3-card" href="#/' + (j.state === "done" ? "one" : "job") + "/" + j.id + '">' + (j.picture ? '<img src="' + file(j.id, j.picture) + '" alt="' + esc(j.name) + ' 的預覽圖" loading="lazy">' : '<span class="ph">' + icon("cube") + "</span>") +
        '<div class="b"><b>' + esc(j.name) + '</b><span class="muted">' + (j.state === "stopped" ? esc(j.why) : j.state === "done" ? j.count + " 張照片，" + esc(j.body) : esc(doing(j))) + '</span><div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:4px"><span class="pill plain">寫實人像</span><span class="pill plain">高斯潑濺</span><span class="pill plain">' + v.length + " 版</span>" + pill(s[0], s[1]) + "</div></div></a>";
    }) : [];
    draw("home", '<div class="a-head" style="flex-wrap:wrap"><h1>3D 建模</h1><span class="sp"></span>' + seg + '<button class="btn" disabled title="尚未接線">' + icon("upload") + '上傳模型</button><a class="btn primary" href="#/new">' + icon("plus") + "新增人像</a></div>" +
      '<div class="stats">' + stat("專案", L.length ? 1 : 0, "個") + stat("模型", groups.size, "個") + stat("版本", L.length, "版") + stat("用掉空間", n, unit, "照片和影片佔 " + (d.photo_bytes ? size(d.photo_bytes) : "0 MB") + "，主機還剩 " + size(d.free_bytes)) + "</div>" +
      '<div class="card"><h2>正在處理</h2>' + (busy.length ? '<ul class="miss">' + busy.map(j => '<li><div class="g"><b>' + esc(j.name) + " 第 " + j.version + ' 版</b><span class="muted">' + esc(doing(j)) + "</span>" + (j.state === "uploading" ? "" : chips(j) + '<div class="bar" style="margin:10px 0 0"><i style="width:' + percent(j) + '%"></i></div>') + '</div><a class="btn sm" href="#/job/' + j.id + '">看進度</a></li>').join("") + "</ul>" : '<p class="muted" style="margin:0">現在沒有在跑的。</p>') + "</div>" +
      '<div class="m3-grid" style="margin-top:14px">' + cards.join("") + (kind === "all" ? '<a class="m3-card new" href="#/new">' + icon("plus") + '<b>新增人像</b><span class="muted" style="text-align:center;padding:0 18px">' + (d.few_photos ? "一張照片、幾張照片、繞著人拍的照片或影片都可以" : "繞著人拍的 " + MANY + " 張以上照片，或一支影片") + '。會先檢查，再排隊借顯卡</span></a>' : cards.length ? "" : '<p class="empty">還沒有這一種模型</p>') + "</div>", true);
    return busy.some(j => j.state !== "uploading") ? 5000 : 30000;
  }

  // ── 新增人像 ───────────────────────────────────────────
  const blank = () => ({ files: [], pics: new Map(), use: "自動", body: "全身", name: "人像", height: "", live: "live", adv: {}, more: false });
  let N = blank(), few = false, matte = false;
  const same = f => f.name + "|" + f.size + "|" + f.lastModified;
  function add(list) {
    const seen = new Set(N.files.map(same)), bad = [];
    for (const f of list) {
      if (!PHOTO.test(f.name) && !VIDEO.test(f.name)) { bad.push(f.name); continue; }
      if (!seen.has(same(f))) { seen.add(same(f)); N.files.push(f); }
    }
    if (bad.length) say("這幾個不是照片或影片，沒有放進來：" + bad.slice(0, 3).join("、") + (bad.length > 3 ? " 等 " + bad.length + " 個" : ""));
    if (location.hash.startsWith("#/new")) newPage(); else location.hash = "#/new";
    thumbs();
  }
  let thumbing = false;
  async function thumbs() {                    // 一張一張縮，手機記憶體才夠
    if (thumbing) return;
    thumbing = true;
    try {
      for (let k = 0; k < N.files.length && k < 7; k++) {
        const f = N.files[k], id = same(f);
        if (N.pics.has(id) || VIDEO.test(f.name)) continue;
        try {
          const im = await createImageBitmap(f), c = document.createElement("canvas"), r = 300 / Math.max(im.width, im.height);
          c.width = Math.round(im.width * r); c.height = Math.round(im.height * r);
          c.getContext("2d").drawImage(im, 0, 0, c.width, c.height);
          N.pics.set(id, { url: c.toDataURL("image/jpeg", 0.8), size: im.width + " × " + im.height });
          im.close();
        } catch (e) { N.pics.set(id, { url: "", size: size(f.size) }); }
        const el = document.querySelector('[data-thumb="' + k + '"]');
        if (el) el.outerHTML = thumb(f, k);
      }
    } finally { thumbing = false; }
  }
  const thumb = (f, k) => { const p = N.pics.get(same(f)); return '<figure class="m3-file" data-thumb="' + k + '">' + (p && p.url ? '<img src="' + p.url + '" alt="' + esc(f.name) + ' 的縮圖">' : '<span class="ty">' + icon(VIDEO.test(f.name) ? "film" : "img") + "</span>") + "<figcaption><b>" + esc(f.name) + '</b><span class="muted">' + (p ? p.size : size(f.size)) + "</span></figcaption></figure>"; };
  function source() {                          // 放進來的是哪一種、能不能開始
    const n = N.files.length, films = N.files.filter(f => VIDEO.test(f.name)).length, auto = films ? "影片" : n >= MANY ? "繞拍" : "照片", kind = N.use === "自動" || films ? auto : N.use, photo = kind === "照片";
    let bad = "", warn = "", says = "";
    if (!n) return { n, kind: "繞拍", bad: "還沒有選照片", warn, says, none: true };
    if (films > 1 || films && n > 1) bad = "影片一次只能放一支，也不能跟照片混著放。按「清掉」重選。";
    else if (films && N.use === "照片") bad = "影片不能直接當成照片用。要用其中幾格，先存成圖片再放進來。";
    else if (photo && !few) bad = (n < MANY ? n + " 張照片要先補出其他角度，這台主機還沒裝那個工具。現在能跑的是繞著人拍的 " + MANY + " 張以上照片，或一支影片。" : "「當成照片」要先補出其他角度，這台主機還沒裝那個工具。改用「自動」就能跑。") + (n > 2 && n < MANY ? "這幾張如果是繞著同一個姿勢拍的，可以選「當成繞拍」試試看。" : "");
    else if (!photo && auto === "照片") warn = n < 2 ? "一張照片算不出相機位置，這樣跑會停在第 3 步。" : "直接重建時，相鄰兩張要拍到同一塊地方，才算得出相機位置。只有 " + n + " 張多半算不出來。";
    else if (photo && auto === "繞拍") warn = n + " 張都交給生成工具當參考，每一張都當成份量最重的畫面。適合不同角度的生活照；繞著同一個姿勢拍的，用「繞拍」比較準。";
    if (!bad) says = N.use !== "自動" && !films ? (photo ? "照你指定的當成「照片」：先補出一圈畫面，再重建。" : "照你指定的當成「繞拍」：直接從畫面重建，不補角度。") : films ? "一支影片，當成「繞拍」：先挑出最清楚的畫面，再重建。" : photo ? n + " 張照片，不到 " + MANY + " 張，所以當成「照片」：先補出一圈畫面，再重建。" : n + " 張照片，有 " + MANY + " 張以上，所以當成「繞拍」：直接從畫面重建，不用補角度。";
    return { n, kind, bad, warn, says };
  }
  function flow(kind, full, n) {
    const photo = kind === "照片";
    return [["補角度", photo ? "請生成工具從 " + n + " 張照片補出 " + (N.adv.gen_views || 48) + " 張環繞畫面，頭再靠近補 " + Math.floor((N.adv.gen_views || 48) * 3 / 4) + " 張。借顯卡約 " + Math.round((N.adv.gen_vram || GEN_MIB) / 1024) + " GB" : "", "來源本身就繞了一圈"], ["網格", photo ? "整個人做成一張網格，長出髮絲，放進 Blender，照著照片把顏色修到一樣" : "", "繞拍還沒有接這一段"], ["挑畫面", kind === "影片" ? "從影片挑出最清楚的 " + (full ? 240 : 120) + " 張" : photo ? "補出來的畫面全部照用" : "拿掉晃到和失焦的"],
      ["相機位置", photo ? "用生成工具給的相機，檢查繞一圈有沒有缺口" : "算出每一張是從哪裡拍的，檢查繞一圈有沒有缺口"], ["去背", matte ? "只留下人" : "", "還沒裝去背模型，背景在「裁切」那一步拿掉"], ["錨點", photo ? "每張真照片對到同一個取景的那一格，當成份量最重的畫面" : "", "沒有另外給真照片"],
      ["訓練", "從最高解析度開始，顯存不夠就自己降一級。一輪最多借顯卡 55 分鐘"], ["裁切", "把背景和地板的點拿掉"], ["分段", N.adv.no_parts ? "" : "頭用原本的解析度另外訓練一個細的，再接回身體" + (full && !photo ? "。胸肩、腰腹、大腿、小腿和腳：近拍有 20 張以上的那幾段，也各訓練一個" : ""), "你選了只做一個模型"],
      ["比分", "留著沒拿去訓練的畫面，跟模型算的比相似度"], ["算圖", "特寫一張；" + (full ? "全身、上半身、臉" : "半身、臉") + "各轉一圈"], ["疊圖", photo ? "模型從拍照的那台相機再算一次，疊回 " + n + " 張真照片量誤差" : "繞一圈平均挑 8 張，模型從同一台相機再算一次，疊回去量誤差"], ["成果頁", "一頁看完：拖著轉 360 度、特寫、疊圖"]];
  }
  const SEG = (attr, vals, cur, label) => '<div class="seg" role="group" aria-label="' + label + '">' + vals.map(v => '<button type="button" data-' + attr + '="' + v[0] + '" aria-pressed="' + (v[0] === cur) + '">' + v[1] + "</button>").join("") + "</div>";
  const FLD = (label, ctl, hint, tag) => { tag = tag || "label"; return "<" + tag + ' class="fld"><span>' + label + "</span>" + ctl + (hint ? '<small class="muted">' + hint + "</small>" : "") + "</" + tag + ">"; };
  const INP = (key, ph, more) => '<input class="inp" data-adv="' + key + '" type="number" inputmode="decimal" value="' + esc(N.adv[key] == null ? "" : N.adv[key]) + '" placeholder="' + ph + '"' + (more || "") + ">";
  const SEL = (key, opts) => '<select class="sel" data-adv="' + key + '">' + opts.map(o => '<option value="' + o[0] + '"' + (String(N.adv[key] == null ? "" : N.adv[key]) === String(o[0]) ? " selected" : "") + ">" + o[1] + "</option>").join("") + "</select>";
  const CK = (key, label, on, hint) => '<label class="ck"><input type="checkbox" data-ck="' + key + '"' + (on ? " checked" : "") + "><span>" + label + (hint ? '<small class="muted" style="display:block">' + hint + "</small>" : "") + "</span></label>";
  function newPage() {
    const s = source(), full = N.body === "全身", photo = s.kind === "照片", go = '<button class="btn primary" data-act="go"' + (s.bad ? ' disabled title="' + esc(s.bad) + '"' : "") + ">開始</button>", rest = N.files.length - 7;
    const tips = photo ? [["同一天、同一套衣服、同一種光", "不同場合的照片，臉還能用，身體和衣服會對不起來"], ["站遠一點，用 2 倍或 3 倍鏡頭", "貼近拍，離鏡頭近的地方會被放大"], ["給原檔，不要美顏和濾鏡", "眉毛和毛孔看不看得到，由特寫的解析度決定"], ["手要露出來", "照片裡看得到的指甲，模型才會有"]]
      : [["人站著不動，你繞著走一圈", "大約每走一步拍一張，一圈 30 張左右。相鄰兩張要拍到同一塊地方"], ["臉另外靠近再繞一圈", "拍 20 張以上，臉要占滿畫面。臉細不細就看這一圈"], ["給原檔", "不要用人像模式、美顏和濾鏡。1 倍、2 倍、直拍、橫拍可以混著"], ["光線平均、背景有東西", "整面白牆算不出你站在哪裡；逆光和太暗會糊"]];
    const adv = '<details class="card m3-more" id="m3more"' + (N.more ? " open" : "") + '><summary><b>進階設定</b> <span class="muted">訓練、' + (photo ? "補角度、" : "") + '算圖、卡住時找誰。不動就用預設值</span></summary>' +
      '<h3>訓練</h3><div class="grid g3">' + FLD("解析度上限", SEL("max_resolution", [["", "自動：裝不下自己降"], [3840, "3840"], [2880, "2880"], [2160, "2160"], [1920, "1920"], [1440, "1440"], [1080, "1080"]])) + FLD("訓練幾步", INP("steps", "自動"), "照片越多、越大，步數自己加") + FLD("點數上限", SEL("max_splats", [["", "自動：照解析度"], [6000000, "600 萬"], [5000000, "500 萬"], [4000000, "400 萬"], [3000000, "300 萬"], [2000000, "200 萬"], [1000000, "100 萬"]])) +
      (photo ? FLD("真照片學幾份", INP("anchor_weight", "7"), "另外多放 1 份留著比分") : "") + (s.kind === "影片" ? FLD("影片挑幾張畫面", INP("want", "自動：全身 240、半身 120")) : "") + FLD(full ? "頭和各段的細節模型訓練幾步" : "頭的模型訓練幾步", INP("part_steps", "自動")) + "</div>" +
      '<div class="grid g2">' + CK("parts", full ? "頭和各段另外訓練細節模型" : "頭另外訓練一個細的模型，再接回身體", !N.adv.no_parts, "關掉比較快，但是臉近看會糊") + CK("many_cameras", "照片是用不同鏡頭或倍率拍的", N.adv.many_cameras, "1 倍、2 倍、直拍、橫拍平常會自己分開。轉傳過、拍攝資訊不見的照片才要勾") + "</div>" +
      (photo ? '<h3>補角度</h3><div class="grid g3">' + FLD("生成工具", '<select class="sel"><option>用裝好的那一個</option><option disabled>指定檔案（要在實驗室電腦上用指令開）</option></select>') + FLD("補幾張環繞畫面", INP("gen_views", "48")) + FLD("最多做幾分鐘", INP("gen_minutes", "55"), "借顯卡一輪最多 55 分鐘") + FLD("借多少顯存（MiB）", INP("gen_vram", GEN_MIB), "量過的：最高用到這麼多") + "</div>" : "") +
      '<h3>算圖與驗收</h3><div class="grid g3">' + FLD("Blender", SEG("live", [["live", "開著視窗"], ["background", "不開視窗"]], N.live, "Blender 開不開視窗"), "開著視窗，在實驗室電腦前看得到模型被擺出來", "div") + FLD("算法", SEL("engine", [["", "Cycles：比較準"], ["eevee", "EEVEE：比較快"]])) + FLD("每張取樣幾次", INP("samples", "128"), "越多越乾淨、越慢") +
      FLD("360 度轉盤每圈幾張", SEL("turntable", [["", "72"], [24, "24"], [48, "48"], [120, "120"]]), "越多轉起來越順") + FLD("轉盤圖寬（像素）", INP("turn_width", "1200")) + FLD("特寫寬（像素）", INP("width", "1600")) + (photo ? "" : FLD("拿幾張來疊圖驗收", INP("views", "8"), "繞一圈平均挑")) + FLD("疊圖時算圖的長邊上限（像素）", INP("overlay_side", "1600")) + "</div>" +
      '<div class="grid g2">' + CK("keep_open", "做完後模型留在 Blender 視窗裡", N.adv.keep_open, "可以自己轉著看。會一直佔著顯存，別人要用顯卡前要關掉") + CK("strict", "疊圖沒有全部過關就算失敗", N.adv.strict, "排程要靠結束碼判斷成不成功時打開") + "</div>" +
      '<h3>卡住的時候</h3><div class="grid g3">' + FLD("找誰處理", SEL("director", [["", "只寫交接單"], ["local", "地端模型從固定選單挑一個動作"]])) + FLD("顯卡被佔用時最多等幾秒", INP("wait", "900")) + "</div>" + '<div class="grid g2">' + CK("force", "拍攝檢查沒過也跑下去", N.adv.force, "") + "</div></details>";
    draw("new", '<div class="a-head" style="flex-wrap:wrap"><h1>新增人像</h1><span class="sp"></span><a class="btn" href="#/home">取消</a>' + go + "</div>" +
      '<div class="two"><div class="col m3-form"><div class="drop" id="drop">' + icon("upload") + '<p style="margin:8px 0 10px"><b>把照片或影片拖進來</b>，可以一次很多張</p><div class="row2" style="justify-content:center"><button class="btn primary" data-act="pick">' + icon("upload") + '選擇檔案</button><button class="btn" data-act="shot">' + icon("img") + '拍照</button></div><p class="muted" style="margin:10px 0 0">' + (few ? "一張照片、幾張照片、繞著人拍的照片，或一支影片。" : "繞著人拍的 " + MANY + " 張以上照片，或一支影片。") + '手機從相簿一次選很多張時，要等它整理一下才會跳回來。</p></div>' +
      (s.none ? "" : '<div class="card"><h2 style="display:flex;align-items:center;gap:10px">這次放進來的 ' + (s.kind === "影片" ? "1 支影片" : s.n + " 張照片") + '<span class="sp" style="flex:1"></span><button class="btn sm" data-act="clear">清掉</button></h2><div class="m3-files">' + N.files.slice(0, 7).map(thumb).join("") + (rest > 0 ? '<div class="m3-file rest">還有 ' + rest + " 張</div>" : "") + '</div><div class="row2" style="margin-top:14px"><b>怎麼用這些</b>' + SEG("use", [["自動", "自動"], ["照片", "當成照片"], ["繞拍", "當成繞拍"]], N.use, "怎麼用這些") + "</div>" +
        (s.says ? '<p class="muted" style="margin:8px 0 0">' + s.says + "一共 " + size(N.files.reduce((a, f) => a + f.size, 0)) + "。</p>" : "") + (s.bad ? '<p class="note warn" style="margin:10px 0 0">' + s.bad + "</p>" : "") + (s.warn ? '<p class="note warn" style="margin:10px 0 0">' + s.warn + "</p>" : "") + (photo && s.n === 1 && !s.bad && !s.warn ? '<p class="note" style="margin:10px 0 0">一張照片只量得到這一面。多給一張側面和一張背面，那兩面也對得到照片。</p>' : "") + "</div>") +
      '<div class="card"><h2>要做成什麼</h2><div class="grid g2">' + FLD("名稱", '<input class="inp" id="n-name" maxlength="60" value="' + esc(N.name) + '">', "同一個名稱會排成第 2 版、第 3 版") + FLD("範圍", SEG("body", [["全身", "全身"], ["半身", "半身"]], N.body, "範圍"), full ? "頭到腳。另外算上半身和臉的近看" : "頭到肩膀", "div") +
      FLD(full ? "身高（公尺）" : "拍到的範圍多高（公尺）", '<input class="inp" id="n-height" type="number" inputmode="decimal" step="0.01" min="0.2" max="2.5" value="' + esc(N.height) + '" placeholder="' + (full ? "1.65" : "0.6") + '">', full ? "要填才準。沒填先用 1.65" : "沒填用 0.6") + "</div></div>" + adv +
      '<div class="card"><h2>照片怎麼拍最有用</h2><div class="grid g2 m3-tips">' + tips.map(t => "<div><b>" + t[0] + '</b><span class="muted">' + t[1] + "</span></div>").join("") + "</div></div>" +
      '<div class="row2"><span class="sp"></span><a class="btn" href="#/home">取消</a>' + go + "</div></div>" +
      '<div class="col"><div class="card"><h2>會這樣跑</h2><ol class="m3-flow">' + flow(s.kind, full, s.n).map(r => r[1] ? "<li><b>" + r[0] + '</b><span class="muted">' + r[1] + "</span></li>" : '<li class="skip"><b>' + r[0] + '</b><span class="muted">這次不用：' + r[2] + "</span></li>").join("") + '</ol><p class="muted" style="margin:10px 0 0">量過一次：半身、99 張、解析度 1080，整輪 16 分鐘。解析度越高越久，全身還沒量過。</p></div>' +
      '<div class="card"><h2>誰看得到</h2><p class="muted" style="margin:0">只有拿到鑰匙的人。照片、影片和模型只放在實驗室主機，不會進公開的程式庫。</p></div></div></div>', true);
  }
  function chosen() {                          // 只送動過的；沒動的用流程自己的預設值
    const o = { body: N.body };
    if (N.use !== "自動") o.use = N.use;
    if (N.height) o.height_m = +N.height;
    if (N.live !== "live") o.blender = N.live;
    for (const [k, v] of Object.entries(N.adv)) if (v !== "" && v != null && v !== false) o[k] = v;
    return o;
  }

  // ── 上傳：一次三張，斷線自己重傳，畫面不要睡著 ─────────────────────
  let U = null, lock = null;
  async function awake(on) {
    try { if (on && navigator.wakeLock && !document.hidden) lock = await navigator.wakeLock.request("screen"); else if (!on && lock) { await lock.release(); lock = null; } } catch (e) { /* 不支援就算了 */ }
  }
  function put(id, i, f) {
    return new Promise((ok, no) => {
      const x = new XMLHttpRequest();
      x.open("PUT", "api/jobs/" + id + "/files/" + i);
      x.upload.onprogress = e => { U.part[i] = e.loaded; progress(); };
      x.onload = () => {
        if (x.status === 200) { delete U.part[i]; U.sent += f.size; U.done++; progress(); return ok(); }
        let why = ""; try { why = JSON.parse(x.responseText).error; } catch (e) { /* 不是我們回的 */ }
        const err = new Error(why || "主機沒有收下（" + x.status + "）"); err.final = x.status >= 400 && x.status < 500 && x.status !== 408 && x.status !== 429; no(err);
      };
      x.onerror = x.onabort = x.ontimeout = () => no(new Error("連線斷了"));
      U.now[i] = x; x.send(f);
    });
  }
  async function upload(id, list) {            // list：[[第幾個, 檔案], …]
    U = { id, total: list.length, bytes: list.reduce((a, p) => a + p[1].size, 0), sent: 0, done: 0, part: {}, now: {}, began: Date.now(), error: "" };
    const me = U, todo = list.slice();
    awake(true);
    const one = async () => {
      while (todo.length && !me.error) {
        const [i, f] = todo.shift();
        for (let k = 0; ; k++) {
          try { await put(id, i, f); break; } catch (e) {
            delete me.part[i];
            if (e.final || k >= 8 || me.error) throw e;
            while (document.hidden) await wait(500);            // 手機切到別的程式時系統會停掉連線，回來再接著傳
            await wait(Math.min(15000, 800 * 2 ** k));
          }
        }
      }
    };
    try {
      await Promise.all([one(), one(), one()]);
      await api("POST", "jobs/" + id + "/start", {});
      U = null; say("都傳上去了，開始排隊");
    } catch (e) { me.error = e.message; Object.values(me.now).forEach(x => x.abort()); }
    awake(false);
    refresh();
  }
  const sentNow = () => U.sent + Object.values(U.part).reduce((a, b) => a + b, 0);
  function progress() {
    const b = $("up-bar"), t = $("up-text");
    if (!U || !b) return;
    const s = sentNow(), dt = (Date.now() - U.began) / 1000, left = s > 1 << 20 && dt > 4 ? (U.bytes - s) / (s / dt) : 0;
    b.style.width = (100 * s / U.bytes).toFixed(1) + "%";
    t.textContent = "傳了 " + U.done + " / " + U.total + " 個，" + size(s) + " / " + size(U.bytes) + (left ? "，大約還要 " + (left > 90 ? Math.round(left / 60) + " 分鐘" : Math.max(1, Math.round(left)) + " 秒") : "");
  }
  async function go() {
    if (source().bad || U && !U.error) return;
    document.querySelectorAll('[data-act="go"]').forEach(b => { b.disabled = true; });
    try {
      const j = await api("POST", "jobs", { name: N.name, files: N.files.map(f => ({ name: f.name, size: f.size })), settings: chosen() }), files = N.files;
      N = blank();
      upload(j.id, files.map((f, i) => [i, f]));
      location.hash = "#/job/" + j.id;
    } catch (e) { if (!(e instanceof Out)) { say(e.message); newPage(); drawn = ""; newPage(); } }
  }
  function goOn(j, list) {                     // 接著傳：照檔名和大小對回去
    const left = j.missing.map(i => [i, j.files[i]]), got = [];
    for (const [i, f] of left) { const k = list.findIndex(x => x.name === f.name && x.size === f.size); if (k >= 0) got.push([i, list.splice(k, 1)[0]]); }
    if (!got.length) return say("選的檔案跟還沒傳的對不起來。要選原本那一批");
    if (got.length < left.length) say("還差 " + (left.length - got.length) + " 個沒選到，先傳對得上的");
    upload(j.id, got);
    refresh();
  }

  // ── 處理進度 ───────────────────────────────────────────
  let redoAt = "訓練";
  const steps = j => '<ol class="m3-flow">' + j.steps.map(s => '<li class="' + s.state + '"><b>' + s.name + "</b>" + (s.text ? '<span class="muted">' + esc(s.text) + "</span>" : "") + (s.time ? '<span class="t">' + s.time + "</span>" : "") + (s.state === "now" && s.name === "訓練" && j.training ? '<div class="bar"><i style="width:' + j.training.percent + '%"></i></div>' : "") + "</li>").join("") + "</ol>";
  const stat = (k, v, d, cls) => '<div class="stat"><div class="k">' + k + '</div><div class="v' + (cls ? " " + cls : "") + '">' + v + "</div>" + (d ? '<div class="d">' + d + "</div>" : "") + "</div>";
  const failed = j => j.overlays.flatMap(g => g.rows.filter(r => (r["沒過"] || []).length).map(r => [g.name, r]));
  function gpuCard(g) {
    const li = (tag, cls, b, m) => "<li>" + pill(tag, cls) + '<div class="g"><b>' + esc(b) + '</b><span class="muted">' + m + "</span></div></li>";
    return '<div class="card"><h2>顯卡</h2>' + (!g.on ? '<p class="muted" style="margin:0">顯卡仲裁器沒有回應，不知道誰在用。</p>' : '<ul class="miss">' + (g.using ? li("正在用", "ok", g.using.job, "借了 " + (g.using.mib / 1024).toFixed(1) + " GB，已經 " + Math.round(g.using.held_s / 60) + " 分鐘") : li("空著", "plain", "沒有人在用", "輪到就會開始")) + g.waiting.map(w => li("在等", "plain", w.job, "這一輪結束後輪到它")).join("") + "</ul>") +
      '<p class="muted" style="margin:10px 0 0">顯卡一次只借給一件工作。一輪最多 55 分鐘，到了先停，輪到再從停下來的地方接著跑。</p></div>';
  }
  function nextCard(j) {
    const act = [["重跑這一步", "again"], ["降低解析度", "lower"], ["多訓練一些", "longer"]], can = j.files.length > 0;
    return '<div class="card"><h2>接下來</h2>' + (!can ? '<p class="muted" style="margin:0">這一件是用指令跑好放進來的，這裡沒有照片，不能重跑。</p>' : '<p class="muted" style="margin:0 0 12px">交接單寫好了，裡面只有數字，沒有照片。</p><div style="display:grid;gap:8px"><button class="btn" data-act="local">交給地端模型挑一個動作</button><button class="btn" disabled title="要在實驗室電腦上用指令開">交給 Claude Code 改程式重跑</button></div><h3 style="margin:16px 0 8px">或是自己選</h3><div class="row2">' +
      act.map(a => '<button class="btn sm" data-act="' + a[1] + '">' + a[0] + "</button>").join("") + '</div><div class="fld" style="margin:14px 0 0"><span>從這一步開始重做</span><div class="row2"><select class="sel" id="redo" style="flex:1" aria-label="從這一步開始重做">' + j.steps.map(s => "<option" + (s.name === redoAt ? " selected" : "") + ">" + s.name + "</option>").join("") + '</select><button class="btn" data-act="redo">重做</button></div></div>') + "</div>";
  }
  function drawnCard(j) {                      // 內容可能在去背時被拿掉、或被繪圖模型改掉：並排給人自己看，流程不檢查也不補救
    const g = j.report["補角度"] || {}, miss = g["沒畫成"] || [], soft = g["美化量"] || [], at = f => f && file(j.id, f) + "?v=" + Math.round(j.began || 0), pic = at(g["並排"]), near = at(g["美化並排"]);
    const sheet = (src, alt) => '<a class="m3-sheet" href="' + src + '" target="_blank" rel="noopener"><img src="' + src + '" alt="' + alt + '" loading="lazy"></a>', note = t => '<p class="muted" style="margin:10px 0 0">' + t + "</p>";
    if (!pic && !miss.length && !near && !soft.length) return "";
    return '<div class="card"><h2>模型畫了什麼</h2>' + (pic ? sheet(pic, "左起：你的照片、去背以後剩下的、模型照著畫的正面、左側、背面、右側") + note("左起：你的照片、去背以後剩下的、模型照著畫的正面、左側、背面、右側。去背拿掉的東西，成品不會有。正面跟照片不一樣的地方，就是被模型改掉的；照片沒拍到的那幾面也可能少了東西。點圖可以放大。") : "") +
      (miss.length ? '<ul class="miss" style="margin-top:10px">' + miss.map(m => "<li>" + pill("沒畫成", "bad") + '<div class="g"><b>' + esc(m["哪裡"]) + '</b><span class="muted">' + esc(m["原因"]) + "</span></div></li>").join("") + "</ul>" + note("沒畫成的角度先用四面圖墊著，會比較糊。") : "") +
      (near || soft.length ? '<h3 style="margin:16px 0 8px">模型美化了多少</h3>' + (near ? sheet(near, "每一列左起：你的照片、模型畫的、改掉的地方、換回照片以後") + note("每一列左起：你的照片、模型畫的、改掉的地方（越亮改越多）、換回照片以後。") : "") +
        (soft.length ? '<ul class="miss" style="margin-top:10px">' + soft.map(s => '<li><div class="g"><b>' + esc(s["哪裡"]) + '</b><span class="muted">五官挪了 ' + s["挪_毫米"][0] + " 公釐，最多 " + s["挪_毫米"][1] + " 公釐；顏色差 " + s["顏色_階"][0] + " 階，最多 " + s["顏色_階"][1] + " 階</span></div></li>").join("") + "</ul>" : "") +
        note("照片拍得到的地方都換回照片了，模型只留下比照片一個像素更細的紋理。") : "") + "</div>";
  }
  const early = j => j.state === "running" && j.live >= j.began;      // 還在算圖，但即時看的小檔已經好了：不用等到最後才看得到
  function jobPage(j) {
    const run = j.state === "running", done = j.state === "done", bad = failed(j), n = done ? 12 : j.steps.filter(s => s.state === "done" || s.state === "skip").length, t = j.training, rep = j.report, tr = rep["訓練"] || {}, sc = rep["比分"] || {}, ov = j.overlay && typeof j.overlay === "object" ? j.overlay : null;
    const mine = U && U.id === j.id, tag = j.state === "uploading" ? ["上傳中", "dev"] : j.state === "queued" ? ["排隊中", ""] : run ? [(j.steps.find(s => s.state === "now") || {}).name + "中", "ok"] : j.state === "stopped" ? ["停下來了", "bad"] : ov && ov["過關"] < ov["張數"] ? ["疊圖有 " + (ov["張數"] - ov["過關"]) + " 張沒過", "dev"] : ["做好了", "ok"];
    const peak = stat("顯存最高", tr["顯存最高_MiB"] ? (tr["顯存最高_MiB"] / 1024).toFixed(1) + " <small>GB</small>" : "—", tr["顯存最高_MiB"] ? "這張卡有 16 GB" : "訓練完才知道"), at = stat("做到", (run ? j.at : n) + " <small>/ 12 步</small>", done ? "每一步都跑完了" : run ? (j.steps.find(s => s.state === "now") || {}).name : "");
    const held = run && j.gpu.on && j.gpu.using && /3D 人像/.test(j.gpu.using.job) ? Math.max(0, 55 - Math.round(j.gpu.using.held_s / 60)) : null;
    const cells = done ? at + stat("疊圖過關", ov ? ov["過關"] + " <small>/ " + ov["張數"] + " 張</small>" : "—", ov ? bad.length ? esc(named(j, bad[0][1])) + (bad.length > 1 ? " 等 " + bad.length + " 張沒過" : " 沒過") : "全部都過了" : "沒有做", bad.length ? "warn" : "") + stat("平均相似度", sc["平均_dB"] != null ? sc["平均_dB"] + " <small>dB</small>" : "—", sc["最差_dB"] != null ? "最差的一張 " + sc["最差_dB"] + " dB" : "") + peak
      : at + stat("訓練", t ? t.percent + " <small>%</small>" : tr["步數"] ? "100 <small>%</small>" : "—", t && t.step ? "第 " + t.step.toLocaleString() + " 步，共 " + t.steps.toLocaleString() + " 步" + (t.left_s ? "。大約還要 " + Math.max(1, Math.round(t.left_s / 60)) + " 分鐘" : "") : tr["步數"] ? "做完了" : "還沒開始") + peak + stat("這一輪還能借", held == null ? "—" : held + " <small>分</small>", "55 分鐘一輪，到了先停，再接著跑");
    const upCard = j.state !== "uploading" ? "" : '<div class="drop has" style="margin-bottom:14px">' + (mine && !U.error ? '<b>正在上傳。傳完之前不要關掉這一頁</b><div class="bar"><i id="up-bar"></i></div><span class="muted" id="up-text"></span>'
      : '<b>還有 ' + j.missing.length + " 個沒傳完</b>" + (mine && U.error ? '<p class="note warn" style="margin:8px 0">停下來的原因：' + esc(U.error) + "</p>" : "") + '<p class="muted" style="margin:4px 0 10px">選原本那一批檔案，會從沒傳到的接著傳。</p><button class="btn primary" data-act="more">' + icon("upload") + "選檔案，接著傳</button>") + "</div>";
    const side = (j.state === "stopped" && !j.why.startsWith("你按了") ? '<div class="card"><h2>停在哪裡</h2><p style="margin:0;font-size:14px">' + esc(j.why) + "</p></div>" : "") +
      (done && bad.length ? '<div class="card"><h2>沒過的地方</h2><ul class="miss">' + bad.slice(0, 6).map(([g, r]) => "<li>" + pill(kindOf(r["沒過"][0]), "bad") + '<div class="g"><b>' + esc(named(j, r)) + '</b><span class="muted">' + r["沒過"].map(esc).join("；") + "</span></div></li>").join("") + "</ul>" + (bad.length > 6 ? '<p class="muted" style="margin:10px 0 0">還有 ' + (bad.length - 6) + " 張。</p>" : "") + '<div class="row2" style="margin-top:12px"><a class="btn" href="#/check/' + j.id + '">看差異圖</a></div></div>' : "") +
      (j.state === "stopped" || done ? nextCard(j) : gpuCard(j.gpu) + '<div class="card"><h2>卡住的時候</h2><p class="muted" style="margin:0">會寫一張交接單，裡面只有數字，沒有照片。這一頁會寫停在哪一步、為什麼，也可以從任何一步重做。</p></div>') + drawnCard(j);
    const acts = done ? '<a class="btn" href="#/check/' + j.id + '">看驗收並排</a><a class="btn primary" href="#/one/' + j.id + '">看模型</a>' : run || j.state === "queued" ? '<button class="btn" data-act="stop">' + icon("stop") + (run ? "停止" : "不排了") + "</button>" + (early(j) ? '<a class="btn primary" href="#/one/' + j.id + '">先看模型</a>' : "") : j.state === "stopped" ? del + '<button class="btn primary" data-act="again">接著跑</button>' : mine && !U.error ? "" : del;
    draw("job", '<div class="a-head" style="flex-wrap:wrap"><h1>' + esc(j.name) + " 第 " + j.version + " 版</h1>" + pill(tag[0], tag[1]) + '<span class="sp"></span>' + acts + "</div>" + upCard + (j.state === "queued" ? '<p class="note">' + (j.ahead ? "前面還有 " + j.ahead + " 件，輪到就會自己開始。可以關掉這一頁。" : "馬上開始。可以關掉這一頁。") + "</p>" : "") +
      '<div class="stats">' + cells + '</div><div class="two"><div class="card"><h2>十二步</h2>' + steps(j) + '</div><div class="col">' + side + "</div></div>", true);
    progress();
    return run || j.state === "queued" ? 4000 : 0;
  }
  const named = (j, r) => (j.names || {})[r["名稱"]] || (/^anchor/.test(r["名稱"]) ? "真照片" : r["名稱"]);
  const kindOf = t => /外框|邊/.test(t) ? "外框" : /顏色/.test(t) ? "顏色" : /細節/.test(t) ? "細節" : /臉|特徵/.test(t) ? "臉" : /偏|位/.test(t) ? "位置" : "沒過";
  const del = '<button class="btn bad" data-act="delete">' + icon("trash") + "刪除</button>";

  // ── 單一模型 ───────────────────────────────────────────
  const V = { id: "", view: 0, at: 0, k: 1, x: 0, y: 0, shots: [], got: [], small: false, full: -1, rest: 0 };

  /* 即時看：模型直接在瀏覽器裡畫（live.js），角度隨便轉、頭可以動、光可以換 */
  let L = null, before = null, broken = "";      // 正在畫的那一個；換頁再回來時接著用的樣子；畫不動的是哪一件
  function leave() { if (L) { before = { id: L.id, s: L.state }; L.close(); L = null; } }      // 畫面要換了，顯存先還回去
  const KNOB = [["turn", "轉頭", -30, 30, "°"], ["nod", "點頭", -15, 15, "°"], ["tilt", "歪頭", -15, 15, "°"], ["lightAz", "光的方向", -180, 180, "°"], ["lightEl", "光的高度", -30, 80, "°"], ["light", "新的光", 0, 100, "%"]];
  const LAMP = [["原本", { light: 0 }], ["左邊", { light: 1, lightAz: -60, lightEl: 35 }], ["右邊", { light: 1, lightAz: 60, lightEl: 35 }], ["上面", { light: 1, lightAz: 0, lightEl: 72 }], ["後面", { light: 1, lightAz: 150, lightEl: 30 }], ["下面", { light: 1, lightAz: 0, lightEl: -30 }]];
  const BAR = (id, label, lo, hi, v, unit, out) => '<div class="m3-turnbar"><label for="' + id + '">' + label + '</label><input id="' + id + '" type="range" min="' + lo + '" max="' + hi + '" value="' + v + '"><span id="' + (out || id + "-v") + '" class="num">' + v + unit + "</span></div>";
  const knobs = '<div class="card m3-knobs" style="margin-top:14px"><h2>姿勢和光</h2><div class="grid g2"><div id="m3pose">' + KNOB.slice(0, 3).map(k => BAR("k-" + k[0], k[1], k[2], k[3], 0, k[4])).join("") + "</div><div>" + KNOB.slice(3).map(k => BAR("k-" + k[0], k[1], k[2], k[3], 0, k[4])).join("") + '</div></div><div class="m3-pick" role="group" aria-label="光從哪裡來" style="margin-top:14px">' + LAMP.map((l, i) => '<button data-lamp="' + i + '" aria-pressed="' + !i + '">' + l[0] + "</button>").join("") +
    '</div><div class="row2"><button class="btn sm" data-act="face">看臉</button><button class="btn sm" data-act="whole">看全部</button><button class="btn sm" data-act="plain">還原</button><button class="btn sm" data-act="shoot">' + icon("dl") + "存成圖片</button></div></div>";
  function moved(s) {                            // 拉桿和數字跟著現在的樣子
    const put = (id, v, text) => { const x = $(id); if (x && +x.value !== v) x.value = v; if ($(text[0]) && $(text[0]).textContent !== text[1]) $(text[0]).textContent = text[1]; };
    put("m3live-az", Math.round(s.az) % 360, ["m3deg", Math.round(s.az) % 360 + "°"]);
    if ($("zoomed")) $("zoomed").textContent = Math.round(100 * s.zoom) + "%";
    for (const k of KNOB) { const v = Math.round(k[0] === "light" ? 100 * s.light : s[k[0]]); put("k-" + k[0], v, ["k-" + k[0] + "-v", String(v).replace("-", "−") + k[4]]); }
    document.querySelectorAll("[data-lamp]").forEach((b, i) => b.setAttribute("aria-pressed", String(Object.entries(LAMP[i][1]).every(([k, v]) => Math.abs(s[k] - v) < 0.01))));
  }
  function openLive(j) {
    const cv = $("m3live"), hint = document.querySelector(".m3-view .hint"), hand = matchMedia("(pointer: coarse)").matches;
    if (L && L.canvas === cv) return;
    let old = before && before.id === j.id ? before.s : null;
    L = Live.open({
      canvas: cv, base: file(j.id, "live/"), tail: "?v=" + j.live, first: j.body === "全身" ? "全身" : "上半身", moved,
      progress: k => {
        cv.classList.add("on");
        hint.textContent = k < 1 ? "模型載入中 " + Math.round(100 * k) + "%" : hand ? "拖曳轉動，兩指放大，點兩下看臉" : "拖曳轉動，Ctrl 加滾輪放大，右鍵拖曳移動";
        if (!L.can.pose) $("m3pose").innerHTML = '<p class="muted" style="margin:0">照片裡找不到正臉，頭不能動。</p>';
        if (old) { L.set(old); old = null; }
      },
      failed: why => { L = null; broken = j.id; say(why + "，先看算好的圖"); if (J && J.id === j.id) onePage(J); }
    });
    L.id = j.id;
  }
  async function shoot() {
    const cv = L.canvas, k = 2400 / Math.max(cv.clientWidth, cv.clientHeight), b = await L.picture(Math.round(cv.clientWidth * k), Math.round(cv.clientHeight * k), getComputedStyle(cv.parentNode).backgroundColor), f = new File([b], J.name.replace(/[\\/:*?"<>|]/g, " ") + ".jpg", { type: "image/jpeg" });
    if (matchMedia("(pointer: coarse)").matches && navigator.canShare && navigator.canShare({ files: [f] })) { try { return await navigator.share({ files: [f] }); } catch (e) { if (e.name === "AbortError") return; } }      // 手機：可以直接存進相簿
    const a = document.createElement("a"); a.href = URL.createObjectURL(f); a.download = f.name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 60000);
  }
  const shotUrl = (i, big) => file(V.id, "render/" + V.folder + (V.small && !big ? "/s/" : "/") + V.shots[i]);      // 轉的時候用小張（手機一次要抓一整圈）
  function sharpen() {                         // 停下來才換成原本那一張
    clearTimeout(V.rest);
    if (!V.small || V.full === V.at) return;
    V.rest = setTimeout(() => { const me = V.key, i = V.at, im = new Image(); im.onload = () => { const img = $("m3img"); if (img && V.key === me && V.at === i) { V.full = i; img.src = im.src; } }; im.src = shotUrl(i, true); }, 160);
  }
  function load() {                            // 先隔幾張抓一張，馬上能轉；剩下的再慢慢補
    const me = V.key = V.id + V.folder, n = V.shots.length, order = [];
    V.got = new Array(n);
    for (const step of [8, 4, 2, 1]) for (let i = 0; i < n; i += step) if (!order.includes(i)) order.push(i);
    const one = () => { const i = order.shift(); if (i == null || V.key !== me) return; const im = new Image(); im.onload = () => { V.got[i] = im; if (i === V.at && V.full !== i) turn(i); one(); }; im.onerror = one; im.src = shotUrl(i); };
    for (let k = 0; k < 4; k++) one();
  }
  function turn(i) {
    const img = $("m3img"), n = V.shots.length;
    if (!img || !n) return;
    V.at = ((i % n) + n) % n;
    let k = V.at;
    for (let d = 0; d < n && !V.got[k]; d++) k = (V.at + (d % 2 ? 1 : -1) * Math.ceil(d / 2) + n) % n;       // 那一張還沒抓到，先放最近的
    V.full = -1;
    img.src = shotUrl(V.got[k] ? k : V.at);
    sharpen();
    $("m3range").value = V.at; $("m3deg").textContent = Math.round(360 * V.at / n) + "°";
  }
  function zoom(k, cx, cy) {                   // cx、cy：畫面上的哪一點不動
    const box = document.querySelector(".m3-view"), img = $("m3img");
    if (!box || !img) return;
    const w = box.clientWidth, h = box.clientHeight, k1 = Math.min(6, Math.max(1, k));
    cx = cx == null ? w / 2 : cx; cy = cy == null ? h / 2 : cy;
    V.x = cx - (cx - V.x) * k1 / V.k; V.y = cy - (cy - V.y) * k1 / V.k; V.k = k1;
    V.x = Math.min(0, Math.max(w * (1 - k1), V.x)); V.y = Math.min(0, Math.max(h * (1 - k1), V.y));
    img.style.transform = k1 === 1 ? "" : "translate(" + V.x + "px," + V.y + "px) scale(" + k1 + ")";
    box.classList.toggle("near", k1 > 1);
    const hint = box.querySelector(".hint");
    if (hint) hint.textContent = k1 > 1 ? "拖曳是移動畫面，轉動用下面的拉桿" : V.shots.length ? "左右拖曳可以轉一圈" : "";
    if ($("zoomed")) $("zoomed").textContent = Math.round(k1 * 100) + "%";
  }
  function onePage(j) {
    const close = j.downloads.find(d => /close/.test(d.path)), views = (j.live && broken !== j.id && window.Live && Live.able() ? [{ name: "即時", live: true }] : []).concat(j.views.map(v => ({ name: v.name, folder: v.folder, shots: v.shots, small: v.small })), close ? [{ name: "特寫", still: close.path }] : []);
    if (V.id !== j.id) Object.assign(V, { id: j.id, view: 0, at: 0, k: 1, x: 0, y: 0 });
    const cur = views[V.view] || views[0], s = STATE(j), rep = j.report, set = rep["設定"] || {}, tr = rep["訓練"] || {}, ov = j.overlay && typeof j.overlay === "object" ? j.overlay : null, ply = j.downloads.find(d => d.path === "subject.ply"), rounds = j.views.length, over = j.state === "done";
    V.shots = cur && cur.shots || []; V.folder = cur && cur.folder; V.small = !!(cur && cur.small);
    const kv = [["專案", "寫實人像"], ["種類", "高斯潑濺"], ["輸入", j.count + " 張照片"], ["範圍", j.body + (set["高度_公尺"] ? "，" + set["高度_公尺"] + " 公尺" + (set["高度來源"] === "填的" ? "" : "（沒填，先用預設值）") : "")], ["高斯數量", rep["裁切"] ? "約 " + Math.round(rep["裁切"]["留下"] / 1e4) + " 萬個" : "—"], ["訓練解析度", tr["解析度"] || "—"], ["疊圖驗收", ov ? (ov["過關"] === ov["張數"] ? ov["張數"] + " 張都過關" : ov["張數"] + " 張裡 " + ov["過關"] + " 張過關") + '　<a href="#/check/' + j.id + '">看並排</a>' : over ? "沒有做" : "還沒做到"], ["建立日期", date(j.made)]];
    const files = j.downloads.map(d => '<div class="dl-row"><div class="grow">' + (d.path.endsWith(".html") ? '<a href="' + file(j.id, d.path) + '" target="_blank" rel="noopener">' + esc(d.name) + "</a>" : '<a href="' + file(j.id, d.path) + '" download>' + esc(d.name) + "</a>") + '</div><span class="muted">' + size(d.bytes) + "</span></div>").join("") +
      '<div class="dl-row"><div class="grow">轉盤圖</div><span class="muted">' + (rounds ? rounds + " 圈，各 " + j.views[0].shots.length + " 張" : "沒有") + '</span></div><div class="dl-row"><div class="grow">原始照片</div><span class="muted">' + (j.files.length ? j.files.length + " 個" : "不在這裡") + "</span></div>";
    const fresh = draw("one", '<div class="a-head" style="flex-wrap:wrap"><h1>' + esc(j.name) + "</h1>" + pill(s[0], s[1]) + '<span class="sp"></span>' + (over ? '<a class="btn" href="#/check/' + j.id + '">看驗收並排</a>' : '<a class="btn" href="#/job/' + j.id + '">看處理進度</a>') + (ply ? '<a class="btn primary" href="' + file(j.id, ply.path) + '" download>' + icon("dl") + "下載</a>" : "") + "</div>" +
      '<div class="m3-one"><div>' + (cur ? '<div class="m3-view' + (cur.shots || cur.live ? " turn" : "") + (cur.live ? " live" : "") + (j.body === "全身" ? " tall" : "") + '">' + (cur.live ? '<canvas id="m3live" tabindex="0" role="img" aria-label="' + esc(j.name) + ' 的立體模型，方向鍵可以轉"></canvas><span class="hint">模型載入中</span></div>' + BAR("m3live-az", "轉到", 0, 359, 0, "°", "m3deg") : '<img id="m3img" src="' + (cur.shots ? shotUrl(Math.min(V.at, cur.shots.length - 1)) : file(j.id, cur.still)) + '" alt="模型預覽，' + esc(cur.name) + '" draggable="false"><span class="hint">' + (cur.shots ? "左右拖曳可以轉一圈" : "兩指可以放大") + "</span></div>") +
        (cur.shots ? '<div class="m3-turnbar"><label for="m3range">轉到</label><input id="m3range" type="range" min="0" max="' + (cur.shots.length - 1) + '" value="' + V.at + '"><span id="m3deg" class="num">' + Math.round(360 * V.at / cur.shots.length) + "°</span></div>" : "") +
        '<div style="display:flex;gap:10px;align-items:center;margin-top:10px;flex-wrap:wrap"><div class="seg" role="group" aria-label="視角">' + views.map((v, i) => '<button data-view="' + i + '" aria-pressed="' + (v === cur) + '">' + esc(v.name) + "</button>").join("") + '</div><div class="seg" role="group" aria-label="放大"><button data-zoom="out" aria-label="縮小">－</button><button data-zoom="1" id="zoomed">100%</button><button data-zoom="in" aria-label="放大">＋</button></div><span class="muted">' + (cur.live ? "角度、頭的方向、光都可以改" : cur.shots ? "模型算出來的 " + cur.shots.length + " 張，每 " + Math.round(3600 / cur.shots.length) / 10 + "° 一張" : "模型算出來的特寫") + "</span></div>" + (cur.live ? knobs : "") : '<p class="empty">還沒有算好的圖</p>') +
      '<div class="card" style="margin-top:14px"><h2>加場景</h2><p class="muted" style="margin:0 0 10px">用一句話說想要的背景和道具。模型只負責寫清單，東西由程式擺，所以不會浮空或卡在一起。</p><div style="display:flex;gap:8px"><input class="inp" style="flex:1" placeholder="尚未接線" aria-label="場景描述" disabled><button class="btn primary" disabled title="尚未接線">產生</button></div></div></div>' +
      '<div><div class="card"><h2>資料</h2><dl class="kv">' + kv.map(r => "<dt>" + r[0] + "</dt><dd>" + r[1] + "</dd>").join("") + '</dl></div><div class="card"><h2>版本</h2>' + j.versions.map(v => '<div class="dl-row"><div class="grow"><b>第 ' + v.version + ' 版</b> <span class="muted">' + day(v.made) + "　" + size(v.bytes) + "　" + (v.count ? v.count + " 個檔案" : "用指令跑的") + "</span></div>" + (v.id === j.id ? pill("正在看", "ok") : '<a class="btn sm" href="#/' + (v.state === "done" ? "one" : "job") + "/" + v.id + '">看這一版</a>') + "</div>").join("") + '</div><div class="card"><h2>檔案</h2>' + files + '<p class="muted" style="margin:10px 0 12px">照片、影片和模型只放在實驗室主機，不會進公開的程式庫。</p><div class="row2"><a class="btn sm" href="#/job/' + j.id + '">看處理過程</a>' + (over ? del.replace("btn bad", "btn sm bad") : "") + "</div></div></div></div>", true);
    if (cur && cur.live) openLive(j); else if (fresh) { V.k = 1; V.x = V.y = 0; V.full = -1; if (V.shots.length && V.key !== V.id + V.folder) load(); else sharpen(); }
    return 0;
  }
  const P = new Map();                          // 按著的手指
  let grab = null;
  document.addEventListener("pointerdown", e => {
    const v = e.target.closest(".m3-view");
    if (!v || e.button > 0 || v.classList.contains("live")) return;      // 即時的那一格，手指由 live.js 自己管
    e.preventDefault();
    P.set(e.pointerId, [e.clientX, e.clientY]);
    try { v.setPointerCapture(e.pointerId); } catch (err) { /* 舊瀏覽器沒有也能拖，只是拖出框外會停 */ }
    v.classList.add("on");
    const p = [...P.values()];
    grab = p.length > 1 ? { d: Math.hypot(p[0][0] - p[1][0], p[0][1] - p[1][1]), k: V.k } : { x: e.clientX, y: e.clientY, at: V.at, vx: V.x, vy: V.y };
  });
  document.addEventListener("pointermove", e => {
    if (!P.has(e.pointerId) || !grab) return;
    const v = document.querySelector(".m3-view");
    if (!v) return;
    P.set(e.pointerId, [e.clientX, e.clientY]);
    const p = [...P.values()], box = v.getBoundingClientRect();
    if (p.length > 1 && grab.d) return zoom(grab.k * Math.hypot(p[0][0] - p[1][0], p[0][1] - p[1][1]) / grab.d, (p[0][0] + p[1][0]) / 2 - box.left, (p[0][1] + p[1][1]) / 2 - box.top);
    if (grab.at == null) return;
    if (V.k > 1) { V.x = grab.vx + e.clientX - grab.x; V.y = grab.vy + e.clientY - grab.y; zoom(V.k); } else if (V.shots.length) turn(grab.at + Math.round((e.clientX - grab.x) / (v.clientWidth || 1) * V.shots.length));      // 拖過整個畫面的寬度，剛好轉一圈
  });
  const drop = e => { if (!P.delete(e.pointerId)) return; grab = null; const v = document.querySelector(".m3-view"); if (v && !P.size) v.classList.remove("on"); };
  document.addEventListener("pointerup", drop);
  document.addEventListener("pointercancel", drop);
  document.addEventListener("wheel", e => {
    const v = e.target.closest && e.target.closest(".m3-view");
    if (!v || !(e.ctrlKey || V.k > 1)) return;          // 平常滾輪是捲頁面；按著 Ctrl 或已經放大才縮放
    e.preventDefault();
    const b = v.getBoundingClientRect();
    zoom(V.k * Math.exp(-e.deltaY / 400), e.clientX - b.left, e.clientY - b.top);
  }, { passive: false });
  document.addEventListener("keydown", e => {
    if (!$("m3img") || !V.shots.length || /INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) return;
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); turn(V.at + (e.key === "ArrowLeft" ? -1 : 1)); }
  });

  // ── 驗收並排 ───────────────────────────────────────────
  let look = 0;
  const parts = r => {                         // 臉、頭髮、手、衣服各自差多少。整張的數字看不出是哪一塊沒做好
    const zone = r["分區"] || {}, spot = r["其他的點"] || {}, far = m => !m ? "—" : m["中位數_公釐"] != null ? m["中位數_公釐"].toFixed(2) + " 公釐" : m["中位數_px"].toFixed(2) + " 像素";
    const all = [...new Set([...Object.keys(zone), ...Object.keys(spot)])].filter(k => zone[k] || spot[k]), of = (z, a, b) => z && z[a] && z[a][b] != null ? z[a][b] : null;
    return !all.length ? "" : '<table class="table" style="margin-top:14px"><thead><tr><th>分開看</th><th class="num">顏色差</th><th class="num">細節留住</th><th class="num">關節點差多少</th></tr></thead><tbody>' + all.map(k => {
      const c = of(zone[k], "顏色", "中位數_階"), d = of(zone[k], "細節", "細節保留率");
      return "<tr><td>" + esc(k) + '</td><td class="num">' + (c == null ? "—" : c.toFixed(2) + " 階") + '</td><td class="num">' + (d == null ? "—" : Math.round(100 * d) + "%") + '</td><td class="num">' + far(spot[k]) + "</td></tr>"; }).join("") + "</tbody></table>";
  };
  function checkPage(j) {
    const rows = j.overlays.flatMap(g => g.rows.map(r => ({ g, r }))), ov = j.overlay && typeof j.overlay === "object" ? j.overlay : null, rep = j.report, sc = rep["比分"] || {}, tr = rep["訓練"] || {}, ang = rep["角度"] || {}, pic = rep["畫面"] || {};
    if (look >= rows.length) look = 0;
    const cur = rows[look], worst = j.pairs.length ? j.pairs.reduce((a, b) => b.psnr < a.psnr ? b : a) : null, front = sc["真照片那一面_dB"];
    const num = (v, u, d) => v == null ? "" : (d == null ? v : (+v).toFixed(d)) + u, why = cur ? cur.r["沒過"] || [] : [];
    const line = (name, gate, value, re) => { const got = value !== "", bad = why.some(t => re.test(t)); return "<tr><td>" + name + '</td><td class="num">' + value + "</td><td>" + pill(got ? bad ? "沒過" : "通過" : "還沒量", got ? bad ? "bad" : "ok" : "") + "</td><td>" + gate + '</td><td class="muted">' + esc(why.filter(t => re.test(t)).join("；")) + "</td></tr>"; };
    let table = "", sheet = "";
    if (cur) {
      const r = cur.r, o = r["輪廓"] || {}, c = r["顏色"] || {}, d = r["細節"] || {}, f = r["特徵點"] || r["臉"] || {}, base = "overlay/" + cur.g.id + "/", mm = f["中位數_公釐"] != null;
      sheet = '<div class="m3-4up">' + [["照片", "photo"], ["模型算的", "render"], ["疊在一起", "blend"], ["差在哪：顏色越深差越多", "diff"]].map(x => { const u = r["圖"] && r["圖"][x[1]] ? file(j.id, base + r["圖"][x[1]]) : ""; return "<figure>" + (u ? '<a href="' + u + '" target="_blank" rel="noopener"><i class="whole" role="img" aria-label="' + x[0] + '" style="background-image:url(\'' + u + "')\"></i></a>" : '<i role="img" aria-label="沒有圖"></i>') + "<figcaption>" + x[0] + "</figcaption></figure>"; }).join("") + "</div>";
      table = '<table class="table"><thead><tr><th>要量的</th><th class="num">這次量到</th><th>結果</th><th>過關門檻</th><th></th></tr></thead><tbody>' + line("整張偏了多少", "0.5 像素以內", num(r["位移量_px"], " 像素", 2), /偏|位移/) + line("邊緣差多少", "一般 1.0 像素、最差的 5% 在 3.0 像素以內", o["中位數_px"] == null ? "" : num(o["中位數_px"], "", 2) + "、" + num(o["九成五_px"], " 像素", 2), /外框/) + line("顏色差多少", "一般 3 階以內（一階是 0 到 255 的 1）", num(c["中位數_階"], " 階", 2), /顏色/) +
        line("細節留住多少", "照片的 70% 以上", d["細節保留率"] == null ? "" : Math.round(100 * d["細節保留率"]) + "%", /細節/) + line("臉上的點差多少", mm || f["中位數_px"] == null ? "一般 0.7 公釐、最差的 5% 在 1.75 公釐以內" : "一般 1.0、最差的 5% 在 2.5 像素以內", mm ? num(f["中位數_公釐"], "、", 2) + num(f["九成五_公釐"], " 公釐", 2) : f["中位數_px"] == null ? "" : num(f["中位數_px"], "、", 2) + num(f["九成五_px"], " 像素", 2), /臉|特徵/) + '</tbody></table>' + (f["中位數_px"] == null ? '<p class="muted" style="margin:10px 0 0">臉上的點要裝看人的模型才量得到。</p>' : "") + parts(r);
    }
    const n = j.count || pic["留下"], later = [["訓練時顯存最高用多少", tr["顯存最高_MiB"] ? (tr["顯存最高_MiB"] / 1024).toFixed(1) + " GB" : "", "低於 15 GB", tr["顯存最高_MiB"] < 15 * 1024, "整張卡一起算，含別的程式"], ["訓練多久", tr["分鐘"] ? tr["分鐘"] + " 分鐘" : "", "一輪借用的 55 分鐘以內", tr["分鐘"] <= 55, tr["步數"] ? tr["步數"].toLocaleString() + " 步，解析度 " + tr["解析度"] : ""], ["真人照片的疊圖", ov ? ov["過關"] + " / " + ov["張數"] + " 張" : "", "上面五項都過", ov && ov["過關"] === ov["張數"], ""]];
    draw("check", '<div class="a-head" style="flex-wrap:wrap"><h1>驗收：' + esc(j.name) + " 第 " + j.version + ' 版</h1><span class="sp"></span><button class="btn" disabled title="尚未接線">設為正式版</button><button class="btn" disabled title="尚未接線">要重拍</button>' + (ov && ov["過關"] < ov["張數"] ? '<a class="btn primary" href="#/job/' + j.id + '">看怎麼修</a>' : '<a class="btn primary" href="#/one/' + j.id + '">看模型</a>') + "</div>" +
      '<div class="stats">' + stat("疊圖過關", ov ? ov["過關"] + " <small>/ " + ov["張數"] + " 張</small>" : "—", ov ? ov["過關"] === ov["張數"] ? "五項都過了" : "沒過的原因在下面的表" : "沒有做", ov && ov["過關"] < ov["張數"] ? "warn" : "") + stat("平均相似度", sc["平均_dB"] != null ? (+sc["平均_dB"]).toFixed(2) + " <small>dB</small>" : "—", "越高越像；人像目標 30 以上", sc["平均_dB"] < 30 ? "warn" : "") + stat("最差的一張", worst ? worst.psnr.toFixed(2) + " <small>dB</small>" : "—", worst ? "第 " + worst.n + " 張" : "", worst && worst.psnr < 25 ? "warn" : "") + stat("真照片那一面", front != null ? (+front).toFixed(2) + " <small>dB</small>" : "—", front != null ? "有真照片當錨點的角度" : "這次沒有另外給真照片") + "</div>" +
      '<div class="card"><h2>疊圖驗收</h2><p class="muted" style="margin:0 0 12px">模型從拍照的那台相機再算一次，疊回照片上量。</p>' + (cur ? (rows.length > 1 ? '<div class="m3-pick" role="group" aria-label="看哪一張">' + rows.map((x, i) => '<button data-look="' + i + '" aria-pressed="' + (i === look) + '">' + esc((j.overlays.length > 1 ? x.g.name + " " : "") + named(j, x.r)) + ((x.r["沒過"] || []).length ? "" : " ✓") + "</button>").join("") + "</div>" : "") + sheet + table : '<p class="empty">沒有做疊圖</p>') + "</div>" +
      '<div class="card"><h2>並排比對</h2><p class="muted" style="margin:0 0 12px">每一組左邊是原本的畫面，右邊是模型從同一個位置算出來的。這 ' + j.pairs.length + ' 張都沒有拿去訓練。</p>' + (j.pairs.length ? '<div class="m3-pairs">' + j.pairs.map(p => '<figure class="m3-pair" style="margin:0"><div class="lr"><span>原畫面</span><span>模型算的</span></div><img src="' + file(j.id, "compare/pair-" + p.n + ".jpg") + '" alt="第 ' + p.n + ' 組：左邊原畫面，右邊模型算的" loading="lazy"><figcaption class="cap"><b>第 ' + p.n + " 張</b>" + (/^anchor/.test(p.name) ? '<span class="muted">真照片那一面</span>' : "") + '<span class="sp" style="flex:1"></span>' + pill(p.psnr.toFixed(2) + " dB", p.psnr < 25 ? "dev" : "plain") + "</figcaption></figure>").join("") + "</div>" : '<p class="empty">還沒有</p>') + "</div>" +
      '<div class="card"><h2>拍攝檢查</h2><ul class="miss">' + (pic["留下"] ? "<li>" + pill(pic["留下"] + " / " + n, (pic["重拍"] || []).length ? "bad" : "ok") + '<div class="g"><b>' + (pic["留下"] < n ? "拿掉糊的，其他照用" : "畫面全部照用") + '</b><span class="muted">' + esc((pic["注意"] || []).concat(pic["重拍"] || []).join("；") || "沒有要注意的") + "</span></div></li>" : "") + (ang["最大缺口"] != null ? "<li>" + pill(ang["最大缺口"] + "°", (ang["重拍"] || []).length ? "bad" : ang["最大缺口"] < 30 ? "ok" : "dev") + '<div class="g"><b>繞一圈最大的缺口</b><span class="muted">' + (ang["相機高低"] ? "相機高低在 " + ang["相機高低"][0] + "° 到 " + ang["相機高低"][1] + "° 之間" : "") + esc((ang["注意"] || []).map(t => "；" + t).join("")) + "</span></div></li>" : "") + "</ul></div>" +
      '<div class="card"><h2>在顯卡主機量的</h2><table class="table"><thead><tr><th>要量的</th><th>結果</th><th>過關門檻</th><th></th></tr></thead><tbody>' + later.map(r => "<tr><td>" + r[0] + "</td><td>" + pill(r[1] || "還沒量", r[1] ? r[3] ? "ok" : "dev" : "") + "</td><td>" + r[2] + '</td><td class="muted">' + r[4] + "</td></tr>").join("") + "</tbody></table></div>", true);
    return 0;
  }

  // ── 換頁、按鈕 ─────────────────────────────────────────
  let timer = 0, J = null, turnNo = 0;
  async function route(quiet) {
    clearTimeout(timer);
    const p = location.hash.replace(/^#\/?/, "").split("/"), page = TABS.some(t => t[0] === p[0]) ? p[0] : "home", me = ++turnNo;
    let again = 0;
    try {
      if (page === "home" || page === "new" || !p[1]) {
        const d = await api("GET", "jobs");
        if (me !== turnNo) return;
        few = d.few_photos; matte = d.matte;
        if (page === "home") again = homePage(d);
        else if (page === "new") { newPage(); thumbs(); }
        else {
          const j = page === "job" ? d.jobs.find(o => o.state === "running") || d.jobs.find(o => o.state === "queued") || d.jobs[0] : d.jobs.find(o => o.state === "done");
          if (j) return location.replace("#/" + page + "/" + j.id);
          J = null; empty(page, TABS.find(t => t[0] === page)[1], page === "job" ? "還沒有任何一件。" : "還沒有做好的模型。");
        }
      } else {
        const j = await api("GET", "jobs/" + p[1]);
        if (me !== turnNo) return;
        J = j;
        const open = j.state === "done" || (page === "one" && early(j));
        again = page === "job" ? jobPage(j) : !open ? (location.replace("#/job/" + j.id), 0) : page === "one" ? onePage(j) : checkPage(j);
      }
    } catch (e) {
      if (e instanceof Out || me !== turnNo) return;
      if (quiet) again = 8000;                  // 自動更新時斷線：畫面留著，等一下再試
      else { drawn = ""; draw(page, '<p class="note warn">' + esc(e.message) + '</p><button class="btn" data-act="retry">再試一次</button>'); }
    }
    if (again) timer = setTimeout(() => document.hidden ? (timer = setTimeout(() => route(true), 3000)) : route(true), again);
  }
  const refresh = () => route(true);
  addEventListener("hashchange", () => { drawn = ""; scrollTo(0, 0); route(); });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) { if (U && !U.error) awake(true); if (timer) refresh(); } });
  addEventListener("beforeunload", e => { if (U && !U.error) { e.preventDefault(); e.returnValue = ""; } });

  const start = async (body, text) => { await api("POST", "jobs/" + J.id + "/start", body); say(text); };
  const LADDER = [3840, 2880, 2160, 1920, 1440, 1080];
  const ACT = {
    pick: () => { more = false; $("pick").multiple = true; $("pick").click(); }, shot: () => $("shot").click(), clear: () => { N.files = []; N.pics.clear(); newPage(); }, go,
    more: () => { more = true; $("pick").click(); }, retry: () => route(),
    stop: async () => { if (!confirm(J.state === "running" ? "要停下來嗎？之後可以從沒做完的那一步接著跑。" : "不排了嗎？之後可以再開始。")) return; await api("POST", "jobs/" + J.id + "/stop", {}); },
    delete: async () => { if (!confirm("要刪掉「" + J.name + " 第 " + J.version + " 版」嗎？照片、模型和算好的圖都會不見，救不回來。")) return; await api("DELETE", "jobs/" + J.id); say("刪掉了"); location.hash = "#/home"; },
    again: () => start({}, "排進去了，從沒做完的那一步接著跑"), local: () => start({ settings: { director: "local" }, ...(J.state === "done" ? { redo: "疊圖" } : {}) }, "排進去了，沒過時由地端模型挑動作"),
    redo: () => start({ redo: $("redo").value }, "排進去了，從「" + $("redo").value + "」重做"),
    lower: () => { const now = ((J.report["訓練"] || {})["解析度"]) || (J.training || {}).resolution || J.settings.max_resolution || 3840, r = LADDER.find(x => x < now); if (!r) return say("已經是最低的解析度了"); return start({ redo: "訓練", settings: { max_resolution: r } }, "排進去了，解析度降到 " + r + "，從訓練重做"); },
    face: () => L && L.frame("臉"), whole: () => L && L.frame("全身"), plain: () => L && L.reset(), shoot: () => L && shoot(),
    longer: () => { const n = Math.min(100000, Math.round(((J.report["訓練"] || {})["步數"] || J.settings.steps || 30000) * 1.5)); return start({ redo: "訓練", settings: { steps: n } }, "排進去了，改成 " + n.toLocaleString() + " 步，從訓練重做"); }
  };
  let more = false;
  document.addEventListener("click", async e => {
    const x = e.target.closest("[data-act],[data-kind],[data-use],[data-body],[data-live],[data-view],[data-zoom],[data-look],[data-lamp]");
    if (!x || x.disabled) return;
    const d = x.dataset;
    if (d.act) {
      const slow = !["pick", "shot", "clear", "more", "go", "face", "whole", "plain"].includes(d.act);
      if (slow) x.disabled = true;
      try { await ACT[d.act](); } catch (err) { if (!(err instanceof Out)) say(err.message); }
      if (slow) { x.disabled = false; refresh(); }
      return;
    }
    if (d.kind) { kind = d.kind; return refresh(); }
    if (d.view) { V.view = +d.view; V.at = 0; return onePage(J); }
    if (d.lamp) return L && L.set(LAMP[d.lamp][1]);
    if (d.zoom && L) return d.zoom === "1" ? L.frame(J.body === "全身" ? "全身" : "上半身") : L.set({ dist: L.state.dist * (d.zoom === "in" ? 1 / 1.4 : 1.4) });
    if (d.zoom) return d.zoom === "1" ? zoom(1) : zoom(V.k * (d.zoom === "in" ? 1.5 : 1 / 1.5));
    if (d.look) { look = +d.look; return checkPage(J); }
    if (d.use) N.use = d.use; else if (d.body) N.body = d.body; else if (d.live) N.live = d.live;
    newPage();
  });
  document.addEventListener("input", e => {
    const t = e.target;
    if (t.id === "m3live-az") return L && L.set({ az: +t.value });
    if (/^k-/.test(t.id)) { const k = t.id.slice(2), v = +t.value; return L && L.set(k === "light" ? { light: v / 100 } : /^light/.test(k) && !L.state.light ? { [k]: v, light: 1 } : { [k]: v }); }      // 動了光的方向，就是要換光
    if (t.id === "m3range") turn(+t.value); else if (t.id === "n-name") N.name = t.value; else if (t.id === "n-height") N.height = t.value;
    else if (t.dataset.adv) N.adv[t.dataset.adv] = t.value === "" ? "" : isNaN(+t.value) ? t.value : +t.value;
    else if (t.dataset.ck === "parts") { N.adv.no_parts = !t.checked; newPage(); } else if (t.dataset.ck) N.adv[t.dataset.ck] = t.checked;
    else if (t.id === "redo") redoAt = t.value;
  });
  document.addEventListener("toggle", e => { if (e.target.id === "m3more") N.more = e.target.open; }, true);
  $("pick").onchange = $("shot").onchange = e => { const L = [...e.target.files]; e.target.value = ""; if (!L.length) return; if (more && e.target.id === "pick") { more = false; goOn(J, L); } else add(L); };
  document.addEventListener("dragover", e => { const z = $("drop"); if (!z) return; e.preventDefault(); z.classList.add("over"); });
  document.addEventListener("dragleave", e => { const z = $("drop"); if (z && !e.relatedTarget) z.classList.remove("over"); });
  document.addEventListener("drop", async e => {
    const z = $("drop");
    if (!z) return;
    e.preventDefault(); z.classList.remove("over");
    const out = [], entries = [...e.dataTransfer.items || []].map(i => i.webkitGetAsEntry && i.webkitGetAsEntry()).filter(Boolean);
    const walk = async en => {                  // 資料夾可以跟檔案混著拖
      if (en.isFile) out.push(await new Promise((ok, no) => en.file(ok, no)));
      else { const r = en.createReader(); for (;;) { const L = await new Promise((ok, no) => r.readEntries(ok, no)); if (!L.length) break; for (const x of L) await walk(x); } }
    };
    if (entries.length) for (const en of entries) await walk(en); else out.push(...e.dataTransfer.files);
    add(out.filter(f => !/^\./.test(f.name)));
  });

  // ── 開始 ─────────────────────────────────────────────
  nav();
  const apps = document.createElement("script");      // 選單上的數字從入口網站的對帳表來；拿不到就不寫數字
  apps.src = "/apps.js"; apps.onload = nav; document.head.append(apps);
  const k = location.hash.match(/^#key=([\w-]+)$/);     // 手機掃 QR 碼進來的：鑰匙用完馬上從網址拿掉
  if (k) { history.replaceState(null, "", location.pathname + "#/home"); enter(k[1]); } else route();
})();
