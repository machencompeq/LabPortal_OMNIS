// VoxLink 即時轉錄（網頁端）
// 麥克風 → 16 kHz 單聲道 16-bit PCM → 每 0.5 秒 PUT 一段到 api/v1/live/{id}/chunks/{seq}。
// 網路斷掉時音訊留在記憶體排隊，恢復後依序補傳；伺服器回 409 時照它給的 next_seq 對齊。
// 每 0.5 秒取一次預覽文字（Worker 用 CPU 小模型轉，不佔 GPU）；回應裡的 partial 是還沒切段的暫定文字。
// 2026-12 由 2 秒改 0.5 秒（需求 9：延遲目標 1～2 秒）。按停止後整段送去定稿轉錄。
// 收音看門狗：超過 3 秒沒收到麥克風樣本（Safari 離開頁面、鎖螢幕、接電話會暫停收音）就警告，
// 回到頁面時自動 resume AudioContext；麥克風被關掉就重新取得。2026-12-15 iPad 漏錄 44 分鐘後加上。
// 用法：const live = await VoxLinkLive.start({ courseName, week, topic, onStatus, onSegments, onEnded });
//       await live.stop();
(function () {
  "use strict";
  const RATE = 16000;
  const CHUNK_SAMPLES = RATE / 2;
  const POLL_MS = 500;
  const WORKLET = `
    class VoxLinkCapture extends AudioWorkletProcessor {
      process(inputs) {
        const channel = inputs[0] && inputs[0][0];
        if (channel) this.port.postMessage(channel.slice(0));
        return true;
      }
    }
    registerProcessor("voxlink-capture", VoxLinkCapture);`;

  function supported() {
    return !!(window.isSecureContext && navigator.mediaDevices && navigator.mediaDevices.getUserMedia
      && window.AudioContext && window.AudioWorkletNode);
  }

  class HttpError extends Error {
    constructor(status, detail) {
      super(typeof detail === "string" ? detail : `HTTP ${status}`);
      this.status = status;
      this.detail = detail;
    }
  }

  async function call(path, options = {}) {
    const response = await fetch(`api/v1/${path}`, { credentials: "same-origin", ...options });
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new HttpError(response.status, body.detail);
    }
    return response.json();
  }

  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  // 任意取樣率 → 16 kHz。每個輸出樣本取對應區間的平均（簡單低通，語音夠用）。
  class Resampler {
    constructor(fromRate) {
      this.ratio = fromRate / RATE;
      this.pos = 0;      // 下一個輸出樣本在輸入中的起點（相對於目前這批）
      this.carry = [];   // 上一批沒用完的輸入
    }
    push(input) {
      if (this.ratio === 1) return input;
      const data = this.carry.length ? Float32Array.from([...this.carry, ...input]) : input;
      const out = [];
      let pos = this.pos;
      while (pos + this.ratio <= data.length) {
        const from = Math.floor(pos), to = Math.floor(pos + this.ratio);
        let sum = 0;
        for (let i = from; i < to; i++) sum += data[i];
        out.push(sum / Math.max(1, to - from));
        pos += this.ratio;
      }
      const keep = Math.floor(pos);
      this.carry = Array.from(data.subarray(keep));
      this.pos = pos - keep;
      return Float32Array.from(out);
    }
  }

  async function openAudio(stream) {
    // 先請瀏覽器直接用 16 kHz（Chrome、Edge、Safari 會自己重取樣）；不行就用預設取樣率、自己重取樣。
    for (const options of [{ sampleRate: RATE }, {}]) {
      let context;
      try {
        context = new AudioContext(options);
        const source = context.createMediaStreamSource(stream);
        const url = URL.createObjectURL(new Blob([WORKLET], { type: "text/javascript" }));
        try { await context.audioWorklet.addModule(url); } finally { URL.revokeObjectURL(url); }
        const node = new AudioWorkletNode(context, "voxlink-capture", { channelCount: 1, channelCountMode: "explicit" });
        source.connect(node);
        // 不接到喇叭也要讓節點運作：接一個音量 0 的出口
        const mute = context.createGain();
        mute.gain.value = 0;
        node.connect(mute).connect(context.destination);
        if (context.state === "suspended") await context.resume();
        return { context, source, node };
      } catch (error) {
        if (context) context.close().catch(() => {});
        if (options.sampleRate === undefined) throw error;
      }
    }
  }

  async function start(opts = {}) {
    if (!supported()) throw new Error("此瀏覽器不支援即時轉錄（需 HTTPS 與 AudioWorklet）");
    const notify = (text, kind = "info") => { if (opts.onStatus) opts.onStatus(text, kind); };
    const constraints = {
      audio: { channelCount: 1, echoCancellation: false, noiseSuppression: false, autoGainControl: true },
    };
    let stream = await navigator.mediaDevices.getUserMedia(constraints);
    let audio;
    try {
      audio = await openAudio(stream);
    } catch (error) {
      stream.getTracks().forEach((track) => track.stop());
      throw error;
    }

    const meta = { course_name: opts.courseName || "", week: opts.week || null, topic: opts.topic || "",
                   send_to_distill: opts.sendToDistill !== false };
    let rec;
    try {
      rec = await call("live", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...meta, recorded_at: new Date().toISOString() }),
      });
    } catch (error) {
      audio.context.close().catch(() => {});
      stream.getTracks().forEach((track) => track.stop());
      throw error;
    }

    const session = {
      id: rec.id, rec, stream, ids: [rec.id],
      startedAt: Date.now(), sentSeconds: 0, stopped: false,
      stop, seconds: () => (Date.now() - session.startedAt) / 1000,
    };
    const resampler = new Resampler(audio.context.sampleRate);
    const queue = [];            // { seq, data: ArrayBuffer, at: 開始錄這段的時間 }
    let nextSeq = 0;
    let pending = new Int16Array(CHUNK_SAMPLES);
    let pendingLength = 0;
    let pendingAt = Date.now();
    let sending = null;
    let failures = 0;
    let lastSegment = 0;
    let pollTimer = null;
    let wakeLock = null;
    let stopping = null;
    let stoppedAt = 0;
    let lastAudioAt = Date.now();
    let stalledSince = 0;
    let watchdog = null;
    let reopening = null;

    function cut() {
      if (!pendingLength) return;
      queue.push({ seq: nextSeq++, data: pending.slice(0, pendingLength).buffer, at: pendingAt });
      pending = new Int16Array(CHUNK_SAMPLES);
      pendingLength = 0;
      pendingAt = Date.now();
      if (!sending) sending = send().finally(() => { sending = null; });
    }

    audio.node.port.onmessage = (event) => {
      if (session.stopped) return;
      lastAudioAt = Date.now();
      const samples = resampler.push(event.data);
      for (let i = 0; i < samples.length; i++) {
        const v = Math.max(-1, Math.min(1, samples[i]));
        pending[pendingLength++] = v < 0 ? v * 0x8000 : v * 0x7fff;
        if (pendingLength === CHUNK_SAMPLES) cut();
      }
    };

    // 伺服器自己結束了這段（網路斷超過閒置上限）：開新的一段接著錄，排隊中的音訊改送到新的一段。
    async function continueInNewRecording() {
      const first = queue.length ? queue[0].at : Date.now();
      const next = await call("live", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...meta, recorded_at: new Date(first).toISOString() }),
      });
      session.id = next.id;
      session.rec = next;
      session.ids.push(next.id);
      lastSegment = 0;
      queue.forEach((chunk, index) => { chunk.seq = index; });
      nextSeq = queue.length;
      notify("超過 10 分鐘沒送出音訊，伺服器已結束上一段；接續錄成新的一段", "warn");
      if (opts.onRestart) opts.onRestart(next);
    }

    async function send() {
      while (queue.length) {
        const chunk = queue[0];
        try {
          await call(`live/${session.id}/chunks/${chunk.seq}`, {
            method: "PUT", headers: { "Content-Type": "application/octet-stream" }, body: chunk.data,
          });
          queue.shift();
          session.sentSeconds += chunk.data.byteLength / 2 / RATE;
          if (failures) notify("連線恢復，已補傳", "ok");
          failures = 0;
        } catch (caught) {
          let error = caught;
          if (error.status === 409 && error.detail && typeof error.detail === "object") {
            // 序號對不上：照伺服器的 next_seq 重新編號（中間缺的那段已無法補回）
            const expected = error.detail.next_seq;
            queue.forEach((item, index) => { item.seq = expected + index; });
            nextSeq = expected + queue.length;
            continue;
          }
          if (error.status === 409) {
            try { await continueInNewRecording(); continue; } catch (next) { error = next; }
          }
          if (error.status === 401) notify("登入已失效，請重新登入；音訊暫存在此頁", "error");
          if (error.status === 413) {
            // 超過上傳上限：丟掉多出來的音訊，結束這段
            queue.length = 0;
            notify(error.message, "error");
            setTimeout(() => stop().catch(() => {}), 0);
            break;
          }
          failures += 1;
          const waiting = queue.reduce((sum, item) => sum + item.data.byteLength, 0) / 2 / RATE;
          if (error.status !== 401) notify(`網路不穩，暫存 ${Math.round(waiting)} 秒音訊，恢復後補傳`, "warn");
          await sleep(Math.min(10000, 1000 * 2 ** Math.min(failures, 4)));
        }
      }
    }

    async function poll() {
      try {
        const id = session.id;
        const info = await call(`live/${id}/segments?after=${lastSegment}`);
        if (id !== session.id) return;
        if (info.segments.length) lastSegment = info.segments[info.segments.length - 1].id;
        if (opts.onSegments) opts.onSegments(info.segments, info, id);
        if (session.stopped && (info.live_status === "done" || info.live_status === ""
                                || Date.now() - stoppedAt > 180000)) {
          clearTimeout(pollTimer);
          return;
        }
      } catch (error) { /* 下次再試 */ }
      pollTimer = setTimeout(poll, POLL_MS);
    }

    // 麥克風被系統關掉（track ended）時重新取得，接回同一個擷取節點
    async function reopenMic() {
      const fresh = await navigator.mediaDevices.getUserMedia(constraints);
      if (session.stopped) { fresh.getTracks().forEach((track) => track.stop()); return; }
      const source = audio.context.createMediaStreamSource(fresh);
      source.connect(audio.node);
      try { audio.source.disconnect(); } catch (error) { /* 已斷開 */ }
      stream.getTracks().forEach((track) => track.stop());
      audio.source = source;
      stream = fresh;
      session.stream = fresh;
      watchTracks();
    }

    function revive() {
      if (session.stopped) return;
      if (audio.context.state !== "running") audio.context.resume().catch(() => {});
      const ended = stream.getAudioTracks().every((track) => track.readyState === "ended");
      if (ended && !reopening) {
        reopening = reopenMic()
          .catch(() => notify("麥克風被關閉了，請按停止後重新開始錄音", "error"))
          .finally(() => { reopening = null; });
      }
    }

    function checkAudio() {
      if (session.stopped) return;
      const now = Date.now();
      const muted = stream.getAudioTracks().some((track) => track.muted || track.readyState === "ended");
      if (muted || audio.context.state !== "running") revive();   // 先默默救；3 秒還沒聲音才警告
      const quiet = now - lastAudioAt > 3000;
      if (quiet && !stalledSince) {
        stalledSince = Math.min(lastAudioAt, now);
        notify("收音中斷：沒有收到麥克風聲音。離開瀏覽器、鎖定螢幕或接電話會暫停錄音，請回到此頁並保持螢幕開著", "error");
        if (opts.onStall) opts.onStall(true, 0);
      } else if (!quiet && stalledSince) {
        const gap = Math.round((lastAudioAt - stalledSince) / 1000);
        stalledSince = 0;
        notify(`收音已恢復；中間約 ${gap} 秒沒有錄到`, "warn");
        if (opts.onStall) opts.onStall(false, gap);
      }
      if (quiet) revive();
    }

    function watchTracks() {
      stream.getAudioTracks().forEach((track) => {
        track.onmute = checkAudio;
        track.onunmute = checkAudio;
        track.onended = checkAudio;
      });
    }
    watchTracks();
    audio.context.onstatechange = checkAudio;
    watchdog = setInterval(checkAudio, 1000);

    async function keepAwake() {
      try { if (navigator.wakeLock && document.visibilityState === "visible") wakeLock = await navigator.wakeLock.request("screen"); }
      catch (error) { /* 不支援或被拒絕都沒關係 */ }
    }
    function onVisible() {
      if (session.stopped || document.visibilityState !== "visible") return;
      keepAwake();
      revive();
    }
    function onLeave(event) { if (!session.stopped || queue.length) { event.preventDefault(); event.returnValue = ""; } }
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("beforeunload", onLeave);
    keepAwake();
    pollTimer = setTimeout(poll, POLL_MS);

    function stop() {
      if (!stopping) stopping = finish();
      return stopping;
    }

    async function finish() {
      session.stopped = true;
      stoppedAt = Date.now();
      clearInterval(watchdog);
      audio.context.onstatechange = null;
      cut();
      audio.node.port.onmessage = null;
      audio.source.disconnect();
      audio.context.close().catch(() => {});
      stream.getTracks().forEach((track) => track.stop());
      if (wakeLock) wakeLock.release().catch(() => {});
      document.removeEventListener("visibilitychange", onVisible);
      notify("上傳剩下的音訊…");
      while (queue.length) {
        if (!sending) sending = send().finally(() => { sending = null; });
        await sending;
        if (queue.length) await sleep(2000);
      }
      let ended;
      for (let attempt = 0; ; attempt++) {
        try {
          ended = await call(`live/${session.id}/stop`, { method: "POST" });
          break;
        } catch (error) {
          if (error.status === 409) { ended = session.rec; break; }   // 已經結束
          if (attempt >= 5) throw error;
          await sleep(2000);
        }
      }
      window.removeEventListener("beforeunload", onLeave);
      session.rec = ended;
      notify(ended.status === "failed" ? (ended.error || "沒有收到音訊") : "錄音已結束，整段排入定稿轉錄", ended.status === "failed" ? "error" : "ok");
      if (opts.onEnded) opts.onEnded(ended, session.ids);
      return ended;
    }

    notify("即時轉錄中", "ok");
    return session;
  }

  window.VoxLinkLive = { supported, start };
})();
