/* 即時看模型：每個點都在瀏覽器裡用顯卡畫，所以角度隨便轉、頭可以動、光可以換，不用回主機重算。
   資料是 live.py 做的 out/live/：live.json 和幾個 .bin，每個點 24 個位元組。
   這個檔案有兩個身分：網頁載入時是 window.Live；當成 Worker 載入時只負責排順序（半透明的點要從遠畫到近）。
   © 2026 Ming-An Chen. All rights reserved. */
(() => {
  "use strict";
  const ROW = 2048;                              // 貼圖一列放幾個點（一個點佔兩格）

  /* 頭怎麼動：兩個關節各轉一部分。turn 是轉軸乘角度（弧度）。跟下面 GLSL 的 pose() 是同一個算法，改一邊要改兩邊。 */
  const SHARE = [0.45, 0.55];                    // 下關節、上關節各分到幾成
  const step = (a, b, v) => { const t = Math.min(1, Math.max(0, (v - a) / (b - a))); return t * t * (3 - 2 * t); };

  if (typeof document === "undefined") {         // ── 排順序的那一份 ──
    let H, n = 0, at, w, now, done = 0, last = "", key, deep;
    const count = new Uint32Array(65536);
    const pose = t => {                          // 頭動過之後每個點在哪裡。姿勢沒變、點沒變多就不用重算
      const ang = Math.hypot(t[0], t[1], t[2]), name = t.join();
      if (name !== last) { done = 0; last = name; }
      for (let i = done; i < n; i++) {
        let x = at[3 * i], y = at[3 * i + 1], z = at[3 * i + 2];
        if (ang && w[i] && H.pose) for (const j of [1, 0]) {
          const f = w[i] / 255, g = ang * SHARE[j] * (j ? step(0.4, 1, f) : step(0, 0.6, f));
          if (!g) continue;
          const J = j ? H.pose.high : H.pose.low, c = Math.cos(g), s = Math.sin(g), a = t[0] / ang, b = t[1] / ang, d = t[2] / ang, X = x - J[0], Y = y - J[1], Z = z - J[2], k = (a * X + b * Y + d * Z) * (1 - c);
          x = J[0] + X * c + (b * Z - d * Y) * s + a * k; y = J[1] + Y * c + (d * X - a * Z) * s + b * k; z = J[2] + Z * c + (a * Y - b * X) * s + d * k;
        }
        now[3 * i] = x; now[3 * i + 1] = y; now[3 * i + 2] = z;
      }
      done = n;
    };
    const order = z => {                         // 沿著 z 的方向，最遠的排最前面
      const out = new Uint32Array(n);
      let lo = Infinity, hi = -Infinity;
      for (let i = 0; i < n; i++) { const d = now[3 * i] * z[0] + now[3 * i + 1] * z[1] + now[3 * i + 2] * z[2]; deep[i] = d; if (d < lo) lo = d; if (d > hi) hi = d; }
      const k = 65535 / (hi - lo || 1);
      count.fill(0);
      for (let i = 0; i < n; i++) count[key[i] = 65535 - ((deep[i] - lo) * k | 0)]++;
      for (let i = 0, s = 0; i < 65536; i++) { const c = count[i]; count[i] = s; s += c; }
      for (let i = 0; i < n; i++) out[count[key[i]]++] = i;
      return out;
    };
    onmessage = e => {
      const m = e.data;
      if (m.head) { H = m.head; at = new Float32Array(3 * H.n); now = new Float32Array(3 * H.n); deep = new Float32Array(H.n); w = new Uint8Array(H.n); key = new Uint16Array(H.n); return; }
      if (m.piece) {
        const u = new Uint32Array(m.piece), c = u.length / 6;
        for (let i = 0; i < c; i++) {
          const a = u[6 * i], b = u[6 * i + 1], o = 3 * (n + i);
          at[o] = H.lo[0] + (H.hi[0] - H.lo[0]) * (a & 65535) / 65535; at[o + 1] = H.lo[1] + (H.hi[1] - H.lo[1]) * (a >>> 16) / 65535; at[o + 2] = H.lo[2] + (H.hi[2] - H.lo[2]) * (b & 65535) / 65535;
          w[n + i] = u[6 * i + 5] & 255;
        }
        n += c;
        return;
      }
      pose(m.turn);
      const got = m.looks.map(order);
      postMessage({ orders: got, n, tag: m.tag }, got.map(o => o.buffer));
    };
    return;
  }

  // ── 畫的那一份 ───────────────────────────────────────
  const HEAD = `#version 300 es
precision highp float; precision highp int; precision highp usampler2D; precision highp sampler2D;
uniform usampler2D D; uniform vec3 LO, HI, J1, J2, TURN; uniform vec2 SR, CR;
vec4 un8(uint v){ return vec4(float(v & 255u), float(v >> 8 & 255u), float(v >> 16 & 255u), float(v >> 24)) / 255.; }
vec4 sn8(uint v){ return max(vec4(ivec4(int(v << 24) >> 24, int(v << 16) >> 24, int(v << 8) >> 24, int(v) >> 24)) / 127., -1.); }
mat3 rot(vec4 r){ float w=r.x,x=r.y,y=r.z,z=r.w; return mat3(1.-2.*(y*y+z*z),2.*(x*y+w*z),2.*(x*z-w*y), 2.*(x*y-w*z),1.-2.*(x*x+z*z),2.*(y*z+w*x), 2.*(x*z+w*y),2.*(y*z-w*x),1.-2.*(x*x+y*y)); }
void look(int i, out uvec3 u, out uvec3 v){ ivec2 a = ivec2(i % ${ROW} * 2, i / ${ROW}); u = texelFetch(D, a, 0).rgb; v = texelFetch(D, a + ivec2(1, 0), 0).rgb; }
vec3 place(uvec3 u){ return mix(LO, HI, vec3(float(u.x & 65535u), float(u.x >> 16), float(u.y & 65535u)) / 65535.); }
vec3 tint(uvec3 v){ return mix(vec3(CR.x), vec3(CR.y), vec3(float(v.y & 2047u) / 2047., float(v.y >> 11 & 2047u) / 2047., float(v.y >> 22) / 1023.)); }
void pose(float w, inout vec3 P, inout mat3 R){
  float g = length(TURN); if (w <= 0. || g <= 0.) return; vec3 ax = TURN / g;
  for (int j = 1; j >= 0; j--) { float h = .5 * g * (j == 1 ? ${SHARE[1]} * smoothstep(.4, 1., w) : ${SHARE[0]} * smoothstep(0., .6, w)); mat3 T = rot(vec4(cos(h), ax * sin(h))); vec3 J = j == 1 ? J2 : J1; P = J + T * (P - J); R = T * R; }
}
`;
  // 一個點畫成一片橢圓。FLAT 是 1 時從光那邊平行看過去，存的是離光多近（算影子用）
  const DOT = HEAD + `uniform sampler2D K; uniform mat3 V; uniform vec3 EYE; uniform vec2 SIZE, MID; uniform float F, SOFT, FLAT, LIT;
in uint I; out vec2 q; out vec4 col;
const vec2 C[4] = vec2[4](vec2(-1.,-1.), vec2(1.,-1.), vec2(-1.,1.), vec2(1.,1.));
void main(){
  int i = int(I); uvec3 u, v; look(i, u, v); vec3 P = place(u); vec4 sa = un8(u.z); vec3 s = exp(mix(vec3(SR.x), vec3(SR.y), sa.xyz)); mat3 R = rot(normalize(sn8(v.x))); pose(float(v.z & 255u) / 255., P, R);
  vec3 p = V * (P - EYE); gl_Position = vec4(0., 0., 2., 1.); q = vec2(0.); col = vec4(0.);
  if (FLAT == 0. && p.z < .02) return;
  float z = FLAT > 0. ? 1. : p.z, per = 1. - FLAT, iz = F / z; vec2 c = p.xy * iz;
  mat3 M = V * R; M = mat3(M[0] * s.x, M[1] * s.y, M[2] * s.z);
  vec3 X = vec3(M[0].x, M[1].x, M[2].x), Y = vec3(M[0].y, M[1].y, M[2].y), Z = vec3(M[0].z, M[1].z, M[2].z), A = iz * (X - Z * p.x / z * per), B = iz * (Y - Z * p.y / z * per);
  float a = dot(A, A), b = dot(A, B), d = dot(B, B), old = max(a * d - b * b, 0.); a += SOFT; d += SOFT;
  float al = SOFT > 0. ? sa.w * sqrt(old / max(a * d - b * b, 1e-12)) : sa.w; if (al < 1. / 1024.) return;
  float m = .5 * (a + d), e = sqrt(max(.25 * (a - d) * (a - d) + b * b, 0.)), n = sqrt(2. * log(1024. * al)); vec2 r = min(sqrt(vec2(m + e, max(m - e, 1e-6))), 2048.) * n;
  vec2 dir = abs(b) > 1e-9 ? normalize(vec2(b, m + e - a)) : a >= d ? vec2(1., 0.) : vec2(0., 1.); q = C[gl_VertexID] * n;
  vec2 at = (c + MID + dir * C[gl_VertexID].x * r.x + vec2(-dir.y, dir.x) * C[gl_VertexID].y * r.y) / SIZE * 2. - 1.; gl_Position = vec4(at.x, -at.y, 0., 1.);
  col = FLAT > 0. ? vec4(4. - p.z, 0., 0., al) : vec4(LIT > 0. ? texelFetch(K, ivec2(i % ${ROW}, i / ${ROW}), 0).rgb : tint(v), al);
}`, DOT_ = `#version 300 es
precision highp float; in vec2 q; in vec4 col; out vec4 o; void main(){ float a = col.a * exp(-.5 * dot(q, q)); o = vec4(max(col.rgb, 0.) * a, a); }`;
  const FULL = `#version 300 es
void main(){ gl_Position = vec4(vec2(gl_VertexID & 1, gl_VertexID >> 1) * 4. - 1., 0., 1.); }`;
  // 換光：先除掉照片當時的光，再乘上新的光。主燈有影子，另外留一點四面八方來的光。皮膚的明暗交界偏紅，跟真的一樣
  const PAINT = HEAD + `uniform sampler2D SH; uniform mat3 LV; uniform vec3 LD, LB, WARM; uniform float LK, LA, LP; out vec4 o;
vec3 oct(uint v){ vec2 e = vec2(float(int(v << 8) >> 24), float(int(v) >> 24)) / 127.; vec3 n = vec3(e, 1. - abs(e.x) - abs(e.y)); if (n.z < 0.) n.xy = (1. - abs(n.yx)) * vec2(n.x >= 0. ? 1. : -1., n.y >= 0. ? 1. : -1.); return normalize(n); }
vec3 lin(vec3 c){ c = clamp(c, 0., 1.4); return mix(c / 12.92, pow((c + .055) / 1.055, vec3(2.4)), step(vec3(.04045), c)); }
vec3 enc(vec3 c){ return mix(c * 12.92, 1.055 * pow(max(c, vec3(1e-6)), vec3(1. / 2.4)) - .055, step(vec3(.0031308), c)); }
const vec2 PD[12] = vec2[12](vec2(-.326,-.406), vec2(-.840,-.074), vec2(-.696,.457), vec2(-.203,.621), vec2(.962,-.195), vec2(.473,-.480), vec2(.519,.767), vec2(.185,-.893), vec2(.507,.064), vec2(.896,.412), vec2(-.322,-.933), vec2(-.792,-.598));
float shade(vec3 P){ vec3 l = LV * P; vec2 u = (l.xy - LB.xy) * LB.z + .5; float s = 0.; for (int i = 0; i < 12; i++) { vec4 m = texture(SH, u + PD[i] * LP * LB.z); s += m.a < .02 ? 1. : 1. - m.a * smoothstep(.007, .02, m.r / m.a - 4. - l.z); } return s / 12.; }
void main(){
  uvec3 u, v; look(int(gl_FragCoord.y) * ${ROW} + int(gl_FragCoord.x), u, v); vec4 x = un8(v.z); vec3 P = place(u), c = tint(v), n = oct(u.y); mat3 R = mat3(1.); pose(x.x, P, R); n = R * n;
  vec3 wrap = mix(vec3(.08), vec3(.42, .2, .14), x.w), key = clamp((dot(n, LD) + wrap) / (1. + wrap), 0., 1.) * shade(P + n * .006);
  vec3 S = vec3(LA) * mix(.35, 1., x.y) * mix(.7, 1., n.z * .5 + .5) + (1. - LA) * 1.2 * WARM * key; o = vec4(mix(c, enc(lin(c) / max(x.z * 2., .3) * S), LK), 1.);
}`, SHOW = `#version 300 es
precision highp float; uniform sampler2D T; out vec4 o; void main(){ o = texelFetch(T, ivec2(gl_FragCoord.xy), 0); }`;

  const RAD = Math.PI / 180, clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const aim = (az, el) => [Math.sin(az * RAD) * Math.cos(el * RAD), -Math.cos(az * RAD) * Math.cos(el * RAD), Math.sin(el * RAD)];      // 從人往外看的方向。0 度是正面
  const frame = (az, d) => { const z = d.map(v => -v), x = [Math.cos(az * RAD), Math.sin(az * RAD), 0]; return { x, z, y: [z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]] }; };
  const cols = (x, y, z) => [x[0], y[0], z[0], x[1], y[1], z[1], x[2], y[2], z[2]];

  let test = null;
  const able = () => {                           // 這個瀏覽器畫不畫得動
    if (test == null) { const g = document.createElement("canvas").getContext("webgl2"); test = !!(g && (g.getExtension("EXT_color_buffer_float") || g.getExtension("EXT_color_buffer_half_float")) && window.Worker); const x = g && g.getExtension("WEBGL_lose_context"); if (x) x.loseContext(); }
    return test;
  };

  const FIRST = { az: 0, el: 0, dist: 0, zoom: 1, at: [0, 0, 0], turn: 0, nod: 0, tilt: 0, light: 0, lightAz: -50, lightEl: 35, fill: 0.22 };

  /* open({canvas, base（out/live/ 的網址）, tail（接在每個網址後面的版本）, progress(抓到幾成), moved(現在的狀態), failed(原因)}) */
  function open(o) {
    const cv = o.canvas, S = { ...FIRST }, FOV = 1.5, off = [];
    const gl = cv.getContext("webgl2", { alpha: true, premultipliedAlpha: true, antialias: false, powerPreference: "high-performance" });
    let H = null, W = null, n = 0, tex, pic, picF, picW = 0, picH = 0, sh, shF, kol, kolF, dots, paint, show, buf = [], orders = [0, 0], shown = 0, dead = false;
    let sorting = false, stale = false, lampStale = true, raf = 0, busyUntil = 0, still = 0, scale = 1, pace = 0, before = 0;

    const give = (why, e) => { if (dead) return; close(); if (e) console.error(e); o.failed && o.failed(why); };
    const make = (v, f) => {
      const p = gl.createProgram();
      for (const [t, s] of [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]]) { const h = gl.createShader(t); gl.shaderSource(h, s); gl.compileShader(h); if (!gl.getShaderParameter(h, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(h)); gl.attachShader(p, h); }
      gl.linkProgram(p);
      if (!gl.getProgramParameter(p, gl.LINK_STATUS) && !gl.isContextLost()) throw new Error(gl.getProgramInfoLog(p));
      const at = {};
      return { p, u: k => at[k] || (at[k] = gl.getUniformLocation(p, k)) };
    };
    const sheet = (w, h, kind, smooth) => {      // 一張畫得上去的貼圖
      const t = gl.createTexture(), f = gl.createFramebuffer(), m = smooth ? gl.LINEAR : gl.NEAREST;
      gl.bindTexture(gl.TEXTURE_2D, t); gl.texStorage2D(gl.TEXTURE_2D, 1, kind, w, h);
      for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, m], [gl.TEXTURE_MAG_FILTER, m], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
      gl.bindFramebuffer(gl.FRAMEBUFFER, f); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, t, 0);
      if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE && !gl.isContextLost()) throw new Error("這張貼圖畫不上去");
      return [t, f];
    };

    const turnOf = () => { const f = H.front, a = S.nod * RAD, b = S.tilt * RAD; return H.pose ? [-f[1] * a + f[0] * b, f[0] * a + f[1] * b, S.turn * RAD] : [0, 0, 0]; };
    const lamp = () => {                         // 從燈那邊看過去的一台平行相機，剛好框住整個人
      const L = aim(S.lightAz, S.lightEl), v = frame(S.lightAz, L), lo = [Infinity, Infinity], hi = [-Infinity, -Infinity];
      for (let i = 0; i < 8; i++) [v.x, v.y].forEach((a, k) => { const d = [0, 1, 2].reduce((s, j) => s + a[j] * (i >> j & 1 ? H.hi[j] : H.lo[j]), 0); lo[k] = Math.min(lo[k], d); hi[k] = Math.max(hi[k], d); });
      return { ...v, L, mid: [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2], span: Math.max(hi[0] - lo[0], hi[1] - lo[1]) * 1.04 };
    };

    function common(P) {                         // 每支程式都要的：資料、範圍、姿勢
      gl.useProgram(P.p); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, tex); gl.uniform1i(P.u("D"), 0);
      gl.uniform3fv(P.u("LO"), H.lo); gl.uniform3fv(P.u("HI"), H.hi); gl.uniform2fv(P.u("SR"), H.s); gl.uniform2fv(P.u("CR"), H.c); gl.uniform3fv(P.u("TURN"), turnOf());
      if (H.pose) { gl.uniform3fv(P.u("J1"), H.pose.low); gl.uniform3fv(P.u("J2"), H.pose.high); }
    }
    function splat(which, target, w, h, v, eye, F, mid, flat) {
      gl.bindFramebuffer(gl.FRAMEBUFFER, target); gl.viewport(0, 0, w, h); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
      common(dots);
      const lit = !flat && S.light > 0 && kol;
      gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, lit ? kol : null); gl.uniform1i(dots.u("K"), 1);
      gl.uniformMatrix3fv(dots.u("V"), false, cols(v.x, v.y, v.z)); gl.uniform3fv(dots.u("EYE"), eye); gl.uniform2f(dots.u("SIZE"), w, h); gl.uniform2fv(dots.u("MID"), mid);
      gl.uniform1f(dots.u("F"), F); gl.uniform1f(dots.u("SOFT"), flat ? 0 : 0.1); gl.uniform1f(dots.u("FLAT"), flat ? 1 : 0); gl.uniform1f(dots.u("LIT"), lit ? 1 : 0);
      gl.bindVertexArray(buf[which].a); gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, orders[which]); gl.disable(gl.BLEND); gl.bindVertexArray(null);
    }
    const SHADOW = 1024;
    function relight() {                         // 燈或姿勢變了才做：先從燈那邊算影子，再把每個點的新顏色算好存起來，轉視角時就不用重算
      if (!sh) [sh, shF] = sheet(SHADOW, SHADOW, gl.RGBA16F, true);
      if (!kol) [kol, kolF] = sheet(ROW, Math.ceil(H.n / ROW), gl.RGBA16F, false);
      const l = lamp(), k = SHADOW / l.span;
      splat(1, shF, SHADOW, SHADOW, l, [0, 0, 0], k, [SHADOW / 2 - l.mid[0] * k, SHADOW / 2 - l.mid[1] * k], true);
      gl.bindFramebuffer(gl.FRAMEBUFFER, kolF); gl.viewport(0, 0, ROW, Math.ceil(H.n / ROW)); common(paint);
      gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, sh); gl.uniform1i(paint.u("SH"), 1);
      gl.uniformMatrix3fv(paint.u("LV"), false, cols(l.x, l.y.map(a => -a), l.z.map(a => -a))); gl.uniform3fv(paint.u("LD"), l.L); gl.uniform3f(paint.u("LB"), l.mid[0], -l.mid[1], 1 / l.span); gl.uniform3f(paint.u("WARM"), 1.03, 1, 0.95);
      gl.uniform1f(paint.u("LK"), S.light); gl.uniform1f(paint.u("LA"), S.fill); gl.uniform1f(paint.u("LP"), 0.012); gl.drawArrays(gl.TRIANGLES, 0, 3); gl.bindTexture(gl.TEXTURE_2D, null);
      lampStale = false;
    }
    function render(w, h) {
      if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
      if (picW !== w || picH !== h) { if (pic) { gl.deleteTexture(pic); gl.deleteFramebuffer(picF); } [pic, picF] = sheet(w, h, gl.RGBA16F, false); picW = w; picH = h; }
      if (S.light > 0 && orders[1] && lampStale) relight();
      const d = aim(S.az, S.el);
      splat(0, picF, w, h, frame(S.az, d), S.at.map((v, i) => v + d[i] * S.dist), h * FOV, [w / 2, h / 2], false);
      gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, w, h); gl.clear(gl.COLOR_BUFFER_BIT); gl.useProgram(show.p); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, pic); gl.uniform1i(show.u("T"), 0); gl.drawArrays(gl.TRIANGLES, 0, 3); gl.bindTexture(gl.TEXTURE_2D, null);
      shown = orders[0];
    }
    const full = () => Math.min(devicePixelRatio || 1, 3);
    function draw() {
      raf = 0;
      if (dead || !orders[0] || !cv.clientWidth) return;
      const now = performance.now(), moving = now < busyUntil;
      if (moving) {                              // 動的時候跟不上就先畫小一點，停下來再畫清楚
        const dt = now - before;
        if (dt < 250) { pace = pace ? 0.8 * pace + 0.2 * dt : dt; if (pace > 42) { scale = Math.max(0.35, scale * 0.8); pace = 0; } else if (pace < 20 && scale < 1) { scale = Math.min(1, scale * 1.1); pace = 0; } }
        clearTimeout(still); still = setTimeout(ask, busyUntil - now + 20);
      }
      before = now;
      const k = moving ? Math.min(full(), 2) * scale : full();
      try { render(Math.max(1, Math.round(cv.clientWidth * k)), Math.max(1, Math.round(cv.clientHeight * k))); } catch (e) { give("顯卡畫到一半出錯了", e); }
    }
    const later = () => { if (!raf && !dead) raf = requestAnimationFrame(draw); };
    function ask() {                             // 請另一份排順序。它還在忙就記著，等它回來再排一次
      if (dead || !H || !n) return;
      if (sorting) { stale = true; return; }
      sorting = true; stale = false;
      const looks = [aim(S.az, S.el).map(v => -v)];
      if (S.light > 0 && lampStale) looks.push(aim(S.lightAz, S.lightEl).map(v => -v));
      W.postMessage({ looks, turn: turnOf(), tag: looks.length });
    }
    function got(e) {
      if (dead) return;
      e.data.orders.forEach((a, i) => { gl.bindBuffer(gl.ARRAY_BUFFER, buf[i].b); gl.bufferData(gl.ARRAY_BUFFER, a, gl.DYNAMIC_DRAW); orders[i] = e.data.n; });
      gl.bindBuffer(gl.ARRAY_BUFFER, null);
      sorting = false; later();
      if (stale) ask();
    }

    function set(p, quiet) {
      const lampy = ["turn", "nod", "tilt", "light", "lightAz", "lightEl", "fill"].some(k => k in p && p[k] !== S[k]);
      Object.assign(S, p);
      S.az = ((S.az % 360) + 360) % 360; S.el = clamp(S.el, -80, 85); S.turn = clamp(S.turn, -35, 35); S.nod = clamp(S.nod, -18, 18); S.tilt = clamp(S.tilt, -18, 18); S.light = clamp(S.light, 0, 1);
      if (H) { S.dist = clamp(S.dist, 0.25, 5 * H.size[2]); S.zoom = whole() / S.dist; S.at = S.at.map((v, i) => clamp(v, H.lo[i], H.hi[i])); }
      lampStale = lampStale || lampy; busyUntil = performance.now() + 180;
      ask(); later();
      if (!quiet && o.moved) o.moved(S);
    }
    const fit = (w, h) => 1.06 * FOV * Math.max(h, w * cv.clientHeight / Math.max(1, cv.clientWidth));
    const whole = () => fit(Math.max(H.size[0], H.size[1]), H.size[2]);
    function frameUp(what) {                     // 看全身、看臉
      if (!H) return;
      const f = H.face, z = H.size[2];
      if (what === "臉" && f) set({ at: [...f.at], dist: fit(1.5 * f.r, 1.9 * f.r) });
      else if (what === "上半身" && f) set({ at: [f.at[0], f.at[1], Math.max(z / 2, f.at[2] - 1.0 * f.r)], dist: Math.min(fit(3 * f.r, 4 * f.r), fit(Math.hypot(H.size[0], H.size[1]), z)) });
      else set({ at: [0, 0, z / 2], dist: whole() });
    }

    // 手指和滑鼠：一指轉，兩指放大和移動；按右鍵或 Shift 拖是移動；按著 Ctrl 滾是放大；連點兩下在臉和全身之間換
    const on = (el, k, f, x) => { el.addEventListener(k, f, x); off.push(() => el.removeEventListener(k, f, x)); }, P = new Map();
    let tap = 0, close_ = false;
    const slide = (dx, dy) => { const v = frame(S.az, aim(S.az, S.el)), k = S.dist / (cv.clientHeight * FOV); return S.at.map((a, i) => a - (v.x[i] * dx + v.y[i] * dy) * k); };
    on(cv, "contextmenu", e => e.preventDefault());
    on(cv, "pointerdown", e => { P.set(e.pointerId, [e.clientX, e.clientY]); try { cv.setPointerCapture(e.pointerId); } catch (err) { /* 舊瀏覽器 */ } const t = performance.now(); if (P.size === 1 && !e.button) { if (t - tap < 320 && H && H.face) { close_ = !close_; frameUp(close_ ? "臉" : "全身"); tap = 0; } else tap = t; } });
    on(cv, "pointermove", e => {
      const was = P.get(e.pointerId);
      if (!was) return;
      const dx = e.clientX - was[0], dy = e.clientY - was[1];
      if (Math.abs(dx) + Math.abs(dy) > 2) tap = 0;
      if (P.size === 1) { P.set(e.pointerId, [e.clientX, e.clientY]); return e.buttons & 2 || e.shiftKey ? set({ at: slide(dx, dy) }) : set({ az: S.az - dx / Math.max(1, cv.clientWidth) * 360, el: S.el + dy / Math.max(1, cv.clientHeight) * 150 }); }
      const other = [...P.entries()].find(p => p[0] !== e.pointerId)[1], a = Math.hypot(was[0] - other[0], was[1] - other[1]), b = Math.hypot(e.clientX - other[0], e.clientY - other[1]);
      P.set(e.pointerId, [e.clientX, e.clientY]);
      set({ dist: S.dist * a / Math.max(20, b), at: slide(dx / 2, dy / 2) });
    });
    for (const k of ["pointerup", "pointercancel"]) on(cv, k, e => P.delete(e.pointerId));
    on(cv, "wheel", e => { if (!e.ctrlKey) return; e.preventDefault(); set({ dist: S.dist * Math.exp(e.deltaY / 500) }); }, { passive: false });
    on(cv, "keydown", e => { const m = { ArrowLeft: { az: S.az + 10 }, ArrowRight: { az: S.az - 10 }, ArrowUp: { el: S.el + 8 }, ArrowDown: { el: S.el - 8 }, "+": { dist: S.dist / 1.2 }, "=": { dist: S.dist / 1.2 }, "-": { dist: S.dist * 1.2 } }[e.key]; if (m) { e.preventDefault(); set(m); } });
    on(cv, "webglcontextlost", e => { e.preventDefault(); give("顯卡被別的程式搶走了"); });
    const size = new ResizeObserver(() => later()); size.observe(cv);

    const grab = async (name, tries = 4) => {    // 一塊沒抓到就再抓那一塊
      for (let k = 1; ; k++) {
        try { const r = await fetch(o.base + name + (o.tail || ""), { credentials: "same-origin" }); if (!r.ok) throw new Error(name + "：" + r.status); return await r.arrayBuffer(); } catch (e) { if (dead || k >= tries) throw e; await new Promise(ok => setTimeout(ok, 400 * k)); }
      }
    };
    (async () => {
      try {
        if (!gl || !(gl.getExtension("EXT_color_buffer_float") || gl.getExtension("EXT_color_buffer_half_float"))) return give("這個瀏覽器不能即時畫模型");
        const head = JSON.parse(new TextDecoder().decode(await grab("live.json")));
        if (dead) return;
        dots = make(DOT, DOT_); paint = make(FULL, PAINT); show = make(FULL, SHOW);
        tex = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, tex); gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGB32UI, 2 * ROW, Math.ceil(head.n / ROW)); for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.NEAREST);
        for (let i = 0; i < 2; i++) { const a = gl.createVertexArray(), b = gl.createBuffer(), l = gl.getAttribLocation(dots.p, "I"); gl.bindVertexArray(a); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.enableVertexAttribArray(l); gl.vertexAttribIPointer(l, 1, gl.UNSIGNED_INT, 0, 0); gl.vertexAttribDivisor(l, 1); buf.push({ a, b }); }
        gl.bindVertexArray(null);
        W = new Worker(o.worker || "live.js"); W.onmessage = got; W.onerror = e => give("排順序的程式停了", e); W.postMessage({ head });
        H = head; frameUp(o.first || "全身");
        const wait = head.pieces.map(() => null), go = async i => { for (; i < head.pieces.length; i += 3) { if (dead) return; await (wait[i] = grab(head.pieces[i].f)); } };
        const lanes = [0, 1, 2].map(i => go(i));       // 同時抓三塊，照順序放進去
        lanes.forEach(l => l.catch(() => { /* 下面等的時候會收到 */ }));
        for (let i = 0; i < head.pieces.length; i++) {
          while (!wait[i]) { await Promise.race([new Promise(ok => setTimeout(ok, 30)), ...lanes.filter((_, k) => k !== i % 3)]); if (dead) return; }
          const b = await wait[i], c = head.pieces[i].n, rows = Math.ceil(c / ROW);
          if (dead) return;
          if (b.byteLength !== 24 * c) throw new Error("第 " + i + " 塊的大小不對");
          const data = new Uint32Array(6 * ROW * rows); data.set(new Uint32Array(b));
          gl.bindTexture(gl.TEXTURE_2D, tex); gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, n / ROW, 2 * ROW, rows, gl.RGB_INTEGER, gl.UNSIGNED_INT, data);
          W.postMessage({ piece: b }, [b]); n += c; lampStale = true; wait[i] = 1;
          ask(); o.progress && o.progress(n / head.n, n);
        }
      } catch (e) { give("模型沒有抓完，再開一次試試看", e); }
    })();

    function close() {
      if (dead) return;
      dead = true; cancelAnimationFrame(raf); clearTimeout(still); size.disconnect(); off.forEach(f => f()); if (W) W.terminate();
      const x = gl && gl.getExtension("WEBGL_lose_context");
      if (x) x.loseContext();                    // 顯存馬上還回去，不等瀏覽器收垃圾
    }
    const ready = () => new Promise(ok => { const look = () => dead || H && n === H.n && shown === n && !sorting && !stale && !raf && performance.now() > busyUntil + 40 ? ok(!dead) : setTimeout(look, 20); look(); });
    return {
      canvas: cv, set, frame: frameUp, close, ready, get state() { return { ...S, at: [...S.at] }; }, get can() { return { pose: !!(H && H.pose), face: !!(H && H.face) }; },
      reset: () => { const { turn, nod, tilt, light, lightAz, lightEl, fill } = FIRST; set({ turn, nod, tilt, light, lightAz, lightEl, fill }); },
      async picture(w, h, ground) {              // 照現在的樣子存成一張圖。ground 是背景顏色
        await ready(); render(w, h);
        const c = document.createElement("canvas"), g = c.getContext("2d"); c.width = w; c.height = h; g.fillStyle = "#fff"; if (ground) g.fillStyle = ground; g.fillRect(0, 0, w, h); g.drawImage(cv, 0, 0); later();
        return new Promise(ok => c.toBlob(ok, "image/jpeg", 0.95));
      }
    };
  }
  window.Live = { open, able };
})();
