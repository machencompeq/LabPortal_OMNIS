/* Pulse 的純函式：不碰 DOM、不連線，可以用 node 測（見 專案/LOCALLLM/pulse-tests/）。 */
(function (root) {
  const CTX = 16384;            // 模型一次能讀的長度（主機 OLLAMA_CONTEXT_LENGTH）
  const REPLY_ROOM = 4096;      // 留給回答的空間

  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  /* ── Markdown（小子集）：先整段跳脫再加標籤，模型輸出的 HTML 一律變成文字 ── */
  function inline(s) {
    const codes = [];
    s = s.replace(/`([^`]+)`/g, (_, c) => `\u0000${codes.push(c) - 1}\u0000`);
    s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
      .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>");
    return s.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[i]}</code>`);
  }
  function md(text) {
    const lines = esc(String(text ?? "").replace(/\u0000/g, "")).split(/\r?\n/), out = [];
    let para = [], list = null;
    const flushP = () => { if (para.length) { out.push(`<p>${para.map(inline).join("<br>")}</p>`); para = []; } };
    const flushL = () => { if (list) { out.push(`<${list.tag}${list.start > 1 ? ` start="${list.start}"` : ""}>${list.items.map(x => `<li>${x.map(inline).join("<br>")}</li>`).join("")}</${list.tag}>`); list = null; } };
    const flush = () => { flushP(); flushL(); };
    const cells = l => l.trim().replace(/^\||\|$/g, "").split("|").map(c => inline(c.trim()));
    for (let i = 0; i < lines.length; i++) {
      const l = lines[i];
      let m;
      if (/^\s*```/.test(l)) {
        flush(); const code = [];
        while (++i < lines.length && !/^\s*```/.test(lines[i])) code.push(lines[i]);
        out.push(`<pre><code>${code.join("\n")}</code></pre>`);
      } else if (/^\s*\|.*\|\s*$/.test(l) && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1] || "")) {
        flush(); const head = cells(l), rows = []; i++;
        while (/^\s*\|.*\|\s*$/.test(lines[i + 1] || "")) rows.push(cells(lines[++i]));
        out.push(`<div class="scroll"><table class="t"><thead><tr>${head.map(c => `<th scope="col">${c}</th>`).join("")}</tr></thead><tbody>${rows.map(r => `<tr>${r.map(c => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`);
      } else if ((m = l.match(/^(#{1,6})\s+(.*)/))) { flush(); out.push(`<h4>${inline(m[2])}</h4>`);
      } else if (/^\s*(-{3,}|\*{3,})\s*$/.test(l)) { flush(); out.push("<hr>");
      } else if ((m = l.match(/^\s*(?:([-*+])|(\d+)[.)])\s+(.*)/))) {
        flushP(); const tag = m[1] ? "ul" : "ol";
        if (list && list.tag !== tag) {
          // 編號項目底下的縮排小點：留在同一項裡，編號才不會斷
          if (tag === "ul" && /^\s{2,}/.test(l)) { list.items[list.items.length - 1].push("• " + m[3]); continue; }
          flushL();
        }
        list = list || { tag, start: m[2] ? +m[2] : 1, items: [] };
        list.items.push([m[3]]);
      } else if (!l.trim()) {
        flushP(); if (list && !/^\s*(?:[-*+]|\d+[.)])\s+|^\s{2,}\S/.test(lines[i + 1] || "")) flushL();
      } else if (list && /^\s{2,}/.test(l)) list.items[list.items.length - 1].push(l.trim());
      else { flushL(); para.push(l); }
    }
    flush();
    return out.join("");
  }

  /* ── 長度估計：中日韓字約 1 字 1 token，其他約 4 字元 1 token（寧可多估） ── */
  const isCJK = c => /[⺀-鿿豈-﫿＀-￯]/.test(c);
  const tokens = s => { let n = 0; for (const c of String(s ?? "")) n += isCJK(c) ? 1 : 0.25; return Math.ceil(n); };
  function cut(text, max) {
    let n = 0, i = 0;
    for (const c of text) { n += isCJK(c) ? 1 : 0.25; if (n > max) return text.slice(0, i); i += c.length; }
    return text;
  }
  const msgText = m => (m.files || []).map(f => `【附件：${f.name}】\n${f.text}\n【附件結束】\n\n`).join("") + (m.content || "");
  function used(msgs) {
    for (let i = msgs.length - 1, extra = 0; i >= 0; i--) {
      if (msgs[i].meta && msgs[i].meta.ctx) return msgs[i].meta.ctx + extra;   // 模型回報的實際用量＋之後新增的
      extra += tokens(msgText(msgs[i]));
      if (i === 0) return extra;
    }
    return 0;
  }
  function lengthText(n) {
    const pct = Math.min(100, Math.round(n / CTX * 100));
    const say = pct < 50 ? "還能再聊很久" : pct < 75 ? "還可以再聊一陣子" : pct < 95 ? "快滿了，可以準備開新對話" : "滿了，前面的內容會被忘記，建議開新對話";
    return { pct, text: `${say}（用了 ${pct}%）`, tone: pct < 75 ? "ok" : pct < 95 ? "slow" : "down" };
  }

  /* ── 串流：一行 SSE 轉成事件 ── */
  function sse(line) {
    const t = line.trim();
    if (t.startsWith(": omnis-gpu-wait")) {
      try {
        const d = JSON.parse(t.slice(": omnis-gpu-wait".length)), position = Number(d.position);
        if (typeof d.holder === "string" && Number.isFinite(position)) return { wait: { holder: d.holder.trim(), position } };
      } catch {}
      return null;
    }
    if (!t.startsWith("data:")) return null;
    const raw = t.slice(5).trim();
    if (raw === "[DONE]") return null;
    try {
      const d = JSON.parse(raw);
      if (d.error) return { error: String(d.error.message || d.error), busy: d.error.type === "gpu_busy" };
      const x = (d.choices && d.choices[0] && d.choices[0].delta) || {};
      return { text: x.content || "", thought: x.reasoning || x.reasoning_content || "", usage: d.usage || null, finish: d.choices?.[0]?.finish_reason || "" };
    } catch { return null; }
  }

  /* ── 把各服務現有的 API 整理成規格第 5 節的欄位 ── */
  const sameDay = (iso, now) => { const d = new Date(iso); return d.toDateString() === (now || new Date()).toDateString(); };
  function voxJobs(q) {
    if (!q) return [];
    const base = r => ({ id: r.task_id, rec: r.id, lane: "asr", kind: "asr", app: "VOXLINK", owner_is_me: true, title: r.filename });
    return [
      ...(q.running || []).map(r => {
        const p = r.progress, pct = p && p.total_s > 0 ? Math.min(99, Math.round(p.done_s / p.total_s * 100)) : null;
        return { ...base(r), status: "running", progress: pct, eta_text: r.stale ? "太久沒有回報，可能會重新排隊" : "" };
      }),
      ...(q.waiting || []).map(r => ({ ...base(r), status: "queued", position: r.position, eta_text: "" })),
      ...(q.recent || []).map(r => r.status === "failed"
        ? { ...base(r), status: "failed", at: r.finished_at, error_hint: String(r.error || "沒有寫原因").slice(0, 120) }
        : { ...base(r), status: "done", at: r.finished_at, eta_text: r.status === "needs_review" ? "建議校對" : "" }),
    ];
  }
  /* probe：{ chat, image, vox, voxQueue }，值是 "ok" | "down" | "nokey" | "login" | null（還沒查到） */
  function lanes(p, myChats) {
    const q = p.voxQueue, im = p.image, jobs = voxJobs(q), mine = myChats || [];
    const running = (q?.running || []).length, waiting = (q?.waiting || []).length;
    const planned = (id, name, where) => ({ id, name, where, running: null, waiting: null, wait_text: "規劃中", my_count: 0, health: "planned", jobs: [] });
    return [
      { id: "llm", name: "LLM 推論", where: "主機 GPU", running: null, waiting: null, my_count: mine.length, jobs: mine,
        wait_text: p.chat === "down" ? "暫停中" : "送出後顯示", health: p.chat === "down" ? "down" : p.chat === "ok" ? "ok" : "unknown",
        note: "這裡只看得到你自己的對話。其他人的排隊數要等後台接上；真的要排隊時，對話裡會顯示你是第幾位。" },
      { id: "asr", name: "語音轉文字", where: "主機 GPU", running: q ? running : null, waiting: q ? waiting : null,
        my_count: running + waiting, jobs: jobs.filter(j => j.status === "running" || j.status === "queued"),
        wait_text: p.vox === "down" ? "暫停中" : !q ? "登入 VoxLink 後顯示" : running + waiting === 0 ? "馬上開始" : `前面有 ${running + waiting} 個`,
        health: asrHealth(p).status, note: q ? "" : "登入 VoxLink 之後，這裡會顯示你的轉錄工作。", login: !q && p.vox !== "down" },
      { id: "image", name: "生圖", where: "主機 GPU", running: im ? im.running.length : null, waiting: im ? im.queued : null, my_count: 0, jobs: [],
        wait_text: !im ? (p.chat === "nokey" ? "輸入金鑰後顯示" : "暫時看不到") : im.queued + im.running.length === 0 ? "馬上開始" : `前面有 ${im.queued + im.running.length} 個`,
        health: im ? (im.queued >= 3 ? "slow" : "ok") : "unknown", note: "只有數量，看不到別人畫什麼。" },
      planned("embed", "文件解析與向量化", "主機 CPU"),
      planned("batch", "夜間批次", "主機 GPU"),
      planned("agent", "程式代理工具呼叫", "主機 CPU"),
      planned("edge", "邊緣節點（小模型）", "Jetson"),
    ];
  }
  function asrHealth(p) {
    if (p.vox === "down") return { status: "down", note: "VoxLink 沒有回應" };
    if (!p.vox) return { status: "unknown", note: "檢查中" };
    if (!p.voxQueue) return { status: "ok", note: "登入 VoxLink 後可以看佇列" };
    const w = p.voxQueue.workers || [], n = (p.voxQueue.waiting || []).length;
    if (!w.some(x => x.online)) return { status: "slow", note: "轉錄程式不在線上，送出的錄音會先排隊" };
    if (n >= 3) return { status: "slow", note: `排隊較長，前面有 ${n} 個` };
    return { status: "ok", note: "" };
  }
  function services(p, apps) {
    const s = (id, group, name, status, note, used_by_me) => ({ id, group, name, status, note: note || "", used_by_me: !!used_by_me });
    // 沒有健康檢查的 App：只用對帳表的登錄狀態，不冒充即時狀態
    const reg = (id, group, name) => {
      const a = (apps || []).find(x => x.id === id);
      if (!a) return null;
      return a.status === "運作中" ? s(id, group, name || a.name, "unknown", "已上線，沒有即時監測") : s(id, group, name || a.name, "planned", a.status === "開發中" ? "開發中" : "");
    };
    const chat = { ok: ["ok", ""], down: ["down", "模型主機沒有回應"], nokey: ["unknown", "輸入 API 金鑰後才看得到"], badkey: ["unknown", "金鑰不對，請重新輸入"] }[p.chat] || ["unknown", "檢查中"];
    const asr = asrHealth(p);
    return [
      s("chat", "推論", "對話 API", chat[0], chat[1], true),
      s("image", "推論", "生圖", p.image ? "ok" : p.imageDown ? "down" : "unknown", p.image ? "" : p.imageDown ? "生圖服務沒有回應" : chat[1], false),
      s("embed", "推論", "Embedding 向量化", "planned"),
      s("asr", "語音", "語音轉文字（VOXLINK）", asr.status, asr.note, true),
      reg("LEARNING-01", "資料處理", "講義整理（知識蒸餾）"), reg("TOOL-04", "資料處理", "掃描件 OCR"), reg("LEARNING-04", "資料處理", "EEClass 課程包"),
      s("opencode", "開發工具", "程式助手（Open Code）", "unknown", "在你自己的電腦上執行"), s("mcp", "開發工具", "本機 MCP 伺服器", "planned"), s("langchain", "開發工具", "工作流（LangChain）", "planned"),
      s("portal", "平台與節點", "Portal 入口", "ok"), reg("SYSTEM-02", "平台與節點", "登入與權限"), reg("SYSTEM-05", "平台與節點", "排程與通知"), reg("SYSTEM-01", "平台與節點", "監控分析"),
      s("jetson", "平台與節點", "Jetson 邊緣節點", "planned", "接上後分擔小模型"),
    ].filter(Boolean);
  }
  function headline(list) {
    const pick = st => list.filter(x => x.status === st), down = pick("down"), slow = pick("slow");
    const names = a => a.slice(0, 2).map(x => x.name).join("、") + (a.length > 2 ? ` 等 ${a.length} 項` : "");
    if (down.length) return { tone: "down", short: "有狀況", title: `${names(down)} 暫時不能用`, sub: "其他服務不受影響，可以先做別的事，晚點再回來看。" };
    if (slow.length) return { tone: "slow", short: "部分變慢", title: `大部分服務正常，${names(slow)}比較慢`, sub: slow[0].note || "急件建議晚一點再送。" };
    const chat = list.find(x => x.id === "chat");
    if (chat && chat.status === "unknown") return { tone: "unknown", short: chat.note === "檢查中" ? "檢查中" : "需要 API 金鑰", title: chat.note === "檢查中" ? "正在檢查服務" : "還看不到模型的狀態", sub: chat.note };
    return { tone: "ok", short: "服務正常", title: "服務正常，可以直接使用", sub: "模型閒置一陣子後第一次回應會慢一點。" };
  }

  const api = { CTX, REPLY_ROOM, esc, md, tokens, cut, msgText, used, lengthText, sse, sameDay, voxJobs, lanes, services, headline };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.PulseLib = api;
})(typeof window !== "undefined" ? window : globalThis);
