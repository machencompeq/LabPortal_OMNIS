"""唯讀狀態探測：服務探針、VoxLink、GPU 仲裁器、生圖服務。

每一項都回同一個形狀（schema_version 1）：
  {schema_version, id, name, status: ok|warn|down|unknown, checked_at, source, error_code, data}

- 每個上游請求逾時 probe_timeout_s（預設 3 秒），各項並行；一個來源掛掉只影響自己那一項。
- 結果快取 cache_ttl_s（預設 15 秒），避免每次開頁都打上游。
- 只回白名單欄位：不回上游網址、token、租約 ID、主機本機路徑或通道參數。
  source 只寫邏輯來源（例如 "gate:/gate/status"），不寫主機與埠。
"""
from __future__ import annotations

import json
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .settings import Settings

SCHEMA_VERSION = 1
MAX_BODY = 1_000_000
SLOW_MS = 2000
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")
RESERVED_IDS = {"voxlink", "gpu-gate", "imagegen"}     # 內建狀態項目的 ID，探針不能重複用
# 錯誤訊息裡看起來像主機路徑的片段一律遮掉
_PATH_RE = re.compile(r"([A-Za-z]:[\\/][^\s'\"]*|\\\\[^\s'\"]+|/(?:home|srv|data|tmp|mnt|var|opt|root|Users|etc)/[^\s'\"]*)")
# 兩層執行緒池避免互等死結：外層跑「一項狀態」，內層只跑單一 HTTP 請求（內層工作不再送工作）
_OUTER = ThreadPoolExecutor(max_workers=8, thread_name_prefix="probe-item")
_INNER = ThreadPoolExecutor(max_workers=32, thread_name_prefix="probe-http")


def redact(text: Any, limit: int = 200) -> str:
    return _PATH_RE.sub("‹路徑›", str(text or ""))[:limit]


# ── HTTP（標準函式庫；不跟隨轉址，探針看到的就是上游真正回的狀態碼）──────────
@dataclass
class Fetched:
    status: int | None          # None = 沒拿到 HTTP 回應
    body: bytes
    error: str | None           # timeout / connect_error / too_large
    latency_ms: int

    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8"))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


# ProxyHandler({})：探針只打內部網址，不走系統或環境變數設定的 proxy
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def http_get(url: str, headers: dict | None = None, timeout: float = 3.0) -> Fetched:
    started = time.monotonic()
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "omnis-admin-probe/1",
                                               **(headers or {})})

    def ms() -> int:
        return round((time.monotonic() - started) * 1000)

    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            body = resp.read(MAX_BODY + 1)
            if len(body) > MAX_BODY:
                return Fetched(resp.status, b"", "too_large", ms())
            return Fetched(resp.status, body, None, ms())
    except urllib.error.HTTPError as exc:       # 4xx/5xx/3xx 也算拿到回應
        try:
            body = exc.read(MAX_BODY)
        except OSError:
            body = b""
        return Fetched(exc.code, body, None, ms())
    except urllib.error.URLError as exc:
        reason = exc.reason
        timed_out = isinstance(reason, (socket.timeout, TimeoutError)) or "timed out" in str(reason)
        return Fetched(None, b"", "timeout" if timed_out else "connect_error", ms())
    except (socket.timeout, TimeoutError):
        return Fetched(None, b"", "timeout", ms())
    except (OSError, ValueError):
        return Fetched(None, b"", "connect_error", ms())


# ── 快取 ─────────────────────────────────────────────────────────────
class TTLCache:
    def __init__(self, ttl_s: float, clock: Callable[[], float] = time.time):
        self.ttl_s, self.clock = ttl_s, clock
        self._data: dict[str, tuple[float, Any]] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def get(self, key: str, compute: Callable[[], Any]) -> Any:
        with self._guard:
            lock = self._locks.setdefault(key, threading.Lock())
        with lock:                     # 同一項同時只打一次上游
            hit = self._data.get(key)
            if hit and self.clock() - hit[0] < self.ttl_s:
                return hit[1]
            value = compute()
            self._data[key] = (self.clock(), value)
            return value

    def clear(self) -> None:
        self._data.clear()


# ── 服務清單（services.json）────────────────────────────────────────
def parse_services(raw: Any) -> list[dict]:
    """接受 [...] 或 {"services": [...]}；格式不對就丟 ValueError。"""
    items = raw.get("services") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        raise ValueError("services 必須是陣列")
    out, seen = [], set()
    for entry in items:
        if not isinstance(entry, dict):
            raise ValueError("每一項必須是物件")
        sid, url = str(entry.get("id", "")), str(entry.get("url", ""))
        if not _ID_RE.match(sid) or sid in seen or sid in RESERVED_IDS:
            raise ValueError(f"id 不合法、重複或是保留字：{sid[:40]!r}")
        if not re.match(r"^https?://", url):
            raise ValueError(f"{sid} 的 url 必須是 http(s)")
        expect = entry.get("expect_status", [200])
        expect = [expect] if isinstance(expect, int) else expect
        if not isinstance(expect, list) or not expect or not all(isinstance(c, int) and 100 <= c < 600 for c in expect):
            raise ValueError(f"{sid} 的 expect_status 必須是 HTTP 狀態碼或其陣列")
        app_id = entry.get("app_id")
        seen.add(sid)
        out.append({"id": sid, "name": str(entry.get("name") or sid)[:80], "url": url, "expect": expect,
                    "app_id": str(app_id)[:40] if app_id else None})
    return out


class ServiceFile:
    """依修改時間重新載入；回 (清單, 錯誤碼)。"""

    def __init__(self, path: str):
        self.path = Path(path) if path else None
        self._mtime: float | None = None
        self._cached: tuple[list[dict], str | None] = ([], "not_configured")
        self._lock = threading.Lock()

    def load(self) -> tuple[list[dict], str | None]:
        if not self.path:
            return [], "not_configured"
        with self._lock:
            try:
                mtime = self.path.stat().st_mtime
            except OSError:
                self._mtime, self._cached = None, ([], "not_found")
                return self._cached
            if mtime != self._mtime:
                try:
                    self._cached = (parse_services(json.loads(self.path.read_text(encoding="utf-8"))), None)
                except (ValueError, OSError, UnicodeDecodeError):
                    self._cached = ([], "invalid")
                self._mtime = mtime
            return self._cached


# ── 探測 ─────────────────────────────────────────────────────────────
class Prober:
    def __init__(self, cfg: Settings, fetch: Callable[..., Fetched] = http_get,
                 clock: Callable[[], float] = time.time):
        self.cfg, self.fetch, self.clock = cfg, fetch, clock
        self.cache = TTLCache(cfg.cache_ttl_s, clock)
        self.services_file = ServiceFile(cfg.services_file)

    def now_iso(self) -> str:
        return datetime.fromtimestamp(self.clock()).astimezone().isoformat(timespec="seconds")

    def item(self, id: str, name: str, source: str, status: str, error_code: str | None = None,
             data: dict | None = None) -> dict:
        return {"schema_version": SCHEMA_VERSION, "id": id, "name": name, "status": status,
                "checked_at": self.now_iso(), "source": source, "error_code": error_code, "data": data or {}}

    def _get(self, url: str, token: str = "") -> Fetched:
        headers = {"Authorization": f"Bearer {token}"} if token else None
        try:
            return self.fetch(url, headers=headers, timeout=self.cfg.probe_timeout_s)
        except Exception:   # 注入的 fetch 出錯也不能拖垮整頁
            return Fetched(None, b"", "connect_error", 0)

    @staticmethod
    def _fail_code(f: Fetched) -> str:
        return f.error or f"http_{f.status}"

    # ---- 服務探針
    def _probe_service(self, svc: dict) -> dict:
        f = self._get(svc["url"])
        data = {"http_status": f.status, "latency_ms": f.latency_ms, "app_id": svc["app_id"], "expect": svc["expect"]}
        source = f"probe:{svc['id']}"
        if f.status is None:
            return self.item(svc["id"], svc["name"], source, "down", f.error, data)
        if f.status in svc["expect"]:
            if f.latency_ms > SLOW_MS:
                return self.item(svc["id"], svc["name"], source, "warn", "slow", data)
            return self.item(svc["id"], svc["name"], source, "ok", None, data)
        return self.item(svc["id"], svc["name"], source, "down" if f.status >= 500 else "warn",
                         f"http_{f.status}", data)

    def services(self) -> dict:
        entries, err = self.services_file.load()
        items = list(_INNER.map(lambda s: self.cache.get(f"svc:{s['id']}", lambda: self._probe_service(s)), entries))
        return {"file": "ok" if err is None else err, "count": len(entries), "items": items}

    # ---- VoxLink
    def _voxlink(self) -> dict:
        name, source = "VoxLink", "voxlink:/api/v1/health,/api/v1/status,/api/v1/queue"
        base, token = self.cfg.voxlink_url, self.cfg.voxlink_token
        if not base:
            return self.item("voxlink", name, source, "unknown", "not_configured")
        health, status, queue = _INNER.map(lambda p: self._get(base + p, "" if p == "/api/v1/health" else token),
                                          ("/api/v1/health", "/api/v1/status", "/api/v1/queue"))
        if health.status != 200:
            return self.item("voxlink", name, source, "down", self._fail_code(health),
                             {"health": False, "token_configured": bool(token)})
        data: dict = {"health": True, "token_configured": bool(token)}
        if queue.status in (401, 403) or status.status in (401, 403):
            return self.item("voxlink", name, source, "warn", "unauthorized", data)
        try:
            st = status.json() if status.status == 200 else None
            q = queue.json() if queue.status == 200 else None
        except ValueError:
            return self.item("voxlink", name, source, "warn", "bad_json", data)
        if q is None:
            return self.item("voxlink", name, source, "warn", self._fail_code(queue), data)

        def prog(p: Any) -> dict | None:
            return {"done_s": p.get("done_s"), "total_s": p.get("total_s")} if isinstance(p, dict) else None

        waiting = q.get("waiting") or []
        data.update({
            "counts": {str(k): int(v) for k, v in ((st or {}).get("queue") or {}).items()},
            "running": [{"task_id": r.get("task_id"), "filename": r.get("filename"), "course_name": r.get("course_name"),
                         "attempt": r.get("attempt"), "duration_s": r.get("duration_s"), "worker_id": r.get("worker_id"),
                         "started_at": r.get("started_at"), "stale": bool(r.get("stale")),
                         "progress": prog(r.get("progress"))} for r in q.get("running") or []],
            "waiting_total": len(waiting),
            "waiting": [{"task_id": r.get("task_id"), "filename": r.get("filename"),
                         "course_name": r.get("course_name"), "position": r.get("position"),
                         "attempt": r.get("attempt"), "created_at": r.get("created_at"),
                         "last_error": redact(r.get("last_error"))} for r in waiting[:20]],
            "live": len(q.get("live") or []),
            "recent": [{"task_id": r.get("task_id"), "filename": r.get("filename"), "course_name": r.get("course_name"),
                        "status": r.get("status"), "finished_at": r.get("finished_at"),
                        "error": redact(r.get("error"))} for r in q.get("recent") or []],
            "workers": [{"worker_id": str(w.get("worker_id", ""))[:60], "seen_at": w.get("seen_at"),
                         "seen_s": w.get("seen_s"), "online": bool(w.get("online")), "state": w.get("state"),
                         "reason": redact(w.get("reason"), 120), "device": w.get("device")}
                        for w in q.get("workers") or []],
            "schedule": ({"imported_at": st["schedule"].get("imported_at"),
                          "event_count": st["schedule"].get("event_count")}
                         if st and isinstance(st.get("schedule"), dict) else None),
        })
        if any(r["stale"] for r in data["running"]):
            return self.item("voxlink", name, source, "warn", "stale_job", data)
        if waiting and not any(w["online"] for w in data["workers"]):
            return self.item("voxlink", name, source, "warn", "no_worker", data)
        return self.item("voxlink", name, source, "ok", None, data)

    def voxlink(self) -> dict:
        return self.cache.get("voxlink", self._voxlink)

    # ---- GPU 仲裁器
    def _gate(self) -> dict:
        name, source = "GPU 仲裁器", "gate:/gate/status"
        if not self.cfg.gate_url:
            return self.item("gpu-gate", name, source, "unknown", "not_configured")
        f = self._get(self.cfg.gate_url + "/gate/status")
        if f.status is None or f.status >= 500:
            return self.item("gpu-gate", name, source, "down", self._fail_code(f))
        if f.status == 404:   # 仲裁器還是舊版（尚未部署 /gate/status）
            return self.item("gpu-gate", name, source, "warn", "gate_status_missing")
        if f.status != 200:
            return self.item("gpu-gate", name, source, "warn", self._fail_code(f))
        try:
            g = f.json()
        except ValueError:
            return self.item("gpu-gate", name, source, "warn", "bad_json")
        lease = g.get("lease") if isinstance(g.get("lease"), dict) else None
        data = {
            "lease": ({"job": lease.get("job"), "need_mib": lease.get("need_mib"), "held_s": lease.get("held_s"),
                       "beat_age_s": lease.get("beat_age_s")} if lease else None),
            "pending": [{"job": p.get("job"), "need_mib": p.get("need_mib"), "waited_s": p.get("waited_s")}
                        for p in g.get("pending") or [] if isinstance(p, dict)],
            "llm_inflight": g.get("llm_inflight"), "llm_waiting": g.get("llm_waiting"),
            "ollama_loaded": g.get("ollama_loaded"), "vram_free_mib": g.get("vram_free_mib"),
            "upstream_checked_at": g.get("checked_at"),
        }
        if data["ollama_loaded"] is None:
            return self.item("gpu-gate", name, source, "warn", "ollama_unreachable", data)
        if lease and (lease.get("beat_age_s") or 0) > 60:
            return self.item("gpu-gate", name, source, "warn", "lease_heartbeat_late", data)
        if any((p["waited_s"] or 0) > 600 for p in data["pending"]):
            return self.item("gpu-gate", name, source, "warn", "queue_slow", data)
        if data["vram_free_mib"] is None:
            return self.item("gpu-gate", name, source, "warn", "vram_unknown", data)
        return self.item("gpu-gate", name, source, "ok", None, data)

    def gate(self) -> dict:
        return self.cache.get("gate", self._gate)

    # ---- 生圖服務（經仲裁器轉）
    def _imagegen(self) -> dict:
        name, source = "地端生圖", "imagegen:/v1/images/status"
        if not self.cfg.imagegen_url:
            return self.item("imagegen", name, source, "unknown", "not_configured")
        f = self._get(self.cfg.imagegen_url + "/v1/images/status")
        if f.status != 200:
            bad = f.status is None or f.status >= 500
            return self.item("imagegen", name, source, "down" if bad else "warn", self._fail_code(f))
        try:
            s = f.json()
        except ValueError:
            return self.item("imagegen", name, source, "warn", "bad_json")
        running = s.get("running")
        data = {"state": s.get("state"), "queued": s.get("queued"),
                "running": len(running) if isinstance(running, list) else running, "done_recent": s.get("done_recent")}
        return self.item("imagegen", name, source, "ok", None, data)

    def imagegen(self) -> dict:
        return self.cache.get("imagegen", self._imagegen)

    # ---- 算力：仲裁器＋生圖＋VoxLink 佇列
    def compute(self) -> list[dict]:
        return list(_OUTER.map(lambda fn: fn(), (self.gate, self.imagegen, self.voxlink)))

    # ---- 總覽
    def summary(self) -> dict:
        svc_future = _OUTER.submit(self.services)
        core = self.compute()
        svc = svc_future.result()
        items = core + svc["items"]
        counts = {k: sum(1 for i in items if i["status"] == k) for k in ("ok", "warn", "down", "unknown")}
        return {"items": items, "counts": counts, "services_file": svc["file"]}
