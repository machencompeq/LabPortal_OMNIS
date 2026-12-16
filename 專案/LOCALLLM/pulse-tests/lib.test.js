// 執行：node --test 專案/LOCALLLM/pulse-tests/
const test = require("node:test"), assert = require("node:assert/strict");
const L = require("../../../portal/pulse/lib.js");

test("Markdown：模型輸出的 HTML 一律變成文字", () => {
  for (const s of ['<img src=x onerror=alert(1)>', '**<script>x</script>**', '`<b>`', '```\n<svg onload=x>\n```', '| <i>a</i> |\n|---|\n| <u>b</u> |', '# <a href=x>', '- <iframe>'])
    assert.doesNotMatch(L.md(s), /<(img|script|svg|i|u|iframe|a)\b/, s);
  assert.doesNotMatch(L.md("[x](javascript:alert(1))"), /<a/);
  assert.doesNotMatch(L.md('[x](https://a.b/"onmouseover="y)'), /"onmouseover="/);
});
test("Markdown：常用格式", () => {
  assert.equal(L.md("**重點** 和 `a*b`"), "<p><b>重點</b> 和 <code>a*b</code></p>");
  assert.equal(L.md("1. 甲\n\n2. 乙\n3. 丙"), "<ol><li>甲</li><li>乙</li><li>丙</li></ol>");
  assert.equal(L.md("- 甲\n\n後面"), "<ul><li>甲</li></ul><p>後面</p>");
  assert.match(L.md("1. 甲\n   - 子項\n2. 乙"), /<ol><li>甲<br>• 子項<\/li><li>乙<\/li><\/ol>/);
  assert.equal(L.md("```js\na < b\n```"), "<pre><code>a &lt; b</code></pre>");
  assert.equal(L.md("```\n沒關"), "<pre><code>沒關</code></pre>");      // 串流到一半
  assert.match(L.md("| a | b |\n|---|:-:|\n| 1 | 2 |"), /<td>1<\/td><td>2<\/td>/);
  assert.equal(L.md(""), "");
});
test("長度：裁切、估計、優先用模型回報的用量", () => {
  assert.equal(L.tokens("中文abcd"), 3);
  assert.equal(L.cut("一二三四五", 3), "一二三");
  assert.equal(L.cut("短", 100), "短");
  assert.equal(L.used([]), 0);
  assert.equal(L.used([{ role: "user", content: "一二三" }]), 3);
  assert.equal(L.used([{ content: "x" }, { content: "y", meta: { ctx: 1000 } }, { content: "一二" }]), 1002);
  assert.equal(L.lengthText(3110).text, "還能再聊很久（用了 19%）");
  assert.equal(L.lengthText(99999).pct, 100);
});
test("串流：排隊、內容、錯誤、用量", () => {
  assert.deepEqual(L.sse(': omnis-gpu-wait {"holder": "Portal 生圖", "position": 2}'), { wait: { holder: "Portal 生圖", position: 2 } });
  assert.equal(L.sse(": ping"), null); assert.equal(L.sse(""), null); assert.equal(L.sse("data: [DONE]"), null); assert.equal(L.sse("data: {壞掉"), null);
  assert.equal(L.sse('data: {"choices":[{"delta":{"content":"好"}}]}').text, "好");
  assert.equal(L.sse('data: {"choices":[{"delta":{"reasoning":"想"}}]}').thought, "想");
  assert.equal(L.sse('data: {"choices":[],"usage":{"total_tokens":9}}').usage.total_tokens, 9);
  assert.deepEqual(L.sse('data: {"error":{"message":"顯卡忙","type":"gpu_busy"}}'), { error: "顯卡忙", busy: true });
});
const q = { running: [{ task_id: "VL-1", id: 1, filename: "a.m4a", progress: { done_s: 30, total_s: 100 } }], waiting: [{ task_id: "VL-2", id: 2, filename: "b.m4a", position: 1 }],
  recent: [{ task_id: "VL-3", id: 3, filename: "c", status: "failed", error: "壞檔", finished_at: "2026-12-15T10:00:00+08:00" }, { task_id: "VL-4", id: 4, filename: "d", status: "needs_review" }], workers: [{ online: true }] };
test("VoxLink 佇列轉成 Job", () => {
  const j = L.voxJobs(q);
  assert.deepEqual(j.map(x => [x.id, x.status]), [["VL-1", "running"], ["VL-2", "queued"], ["VL-3", "failed"], ["VL-4", "done"]]);
  assert.equal(j[0].progress, 30); assert.equal(j[2].error_hint, "壞檔"); assert.deepEqual(L.voxJobs(null), []);
});
test("沒有資料就說沒有，不會變成 0 或正常", () => {
  const p = { chat: "nokey", image: null, vox: "ok", voxQueue: null };
  const lane = id => L.lanes(p, []).find(x => x.id === id), svc = id => L.services(p, []).find(x => x.id === id);
  assert.equal(lane("llm").waiting, null); assert.equal(lane("asr").waiting, null); assert.equal(lane("image").waiting, null);
  assert.equal(svc("chat").status, "unknown"); assert.equal(svc("image").status, "unknown");
  assert.equal(L.headline(L.services(p, [])).short, "需要 API 金鑰");
});
test("狀態結論：中斷 > 變慢 > 正常", () => {
  const say = p => L.headline(L.services(p, [])).short, img = { queued: 0, running: [] };
  assert.equal(say({ chat: "ok", image: img, vox: "ok", voxQueue: q }), "服務正常");
  assert.equal(say({ chat: "ok", image: img, vox: "ok", voxQueue: { ...q, workers: [] } }), "部分變慢");
  assert.equal(say({ chat: "down", vox: "ok", voxQueue: { ...q, workers: [] } }), "有狀況");
});
test("對帳表的登錄狀態不冒充即時健康", () => {
  const apps = [{ id: "LEARNING-04", name: "x", status: "運作中" }, { id: "SYSTEM-05", name: "y", status: "開發中" }];
  const s = L.services({ chat: "ok" }, apps);
  assert.equal(s.find(x => x.id === "LEARNING-04").status, "unknown"); assert.equal(s.find(x => x.id === "SYSTEM-05").status, "planned");
});
