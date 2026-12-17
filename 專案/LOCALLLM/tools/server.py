"""網站對話的唯讀工具服務：搜尋與讀網頁。只用標準函式庫，沒有任何寫檔、執行或讀本機檔案的能力。

POST /search  {"query": "...", "topic": "general|news", "max_results": 5}
POST /fetch   {"url": "https://..."}
GET  /health

設定（環境變數）：
  TOOLS_HOST / TOOLS_PORT   預設 127.0.0.1:8791
  SEARXNG_URL               例如 http://searxng:8080；有設就優先用（正式站建議）
  TOOLS_BLOCK               另外不准連的網段，預設校內 140.115.0.0/16
  TOOLS_API_KEY             有設就要求 Authorization: Bearer；正式站由 NPM 檢查金鑰，這裡可留空
沒有 SEARXNG_URL 時：news 走 Google News RSS，general 走 Wikipedia 搜尋（只能查百科類，不是全網搜尋）。

安全：讀網頁只准 http/https 的 80/443，網址解析後只要有一個位址是內網、回送、鏈路本地或保留位址就拒絕；
連線釘在檢查過的 IP 上（防 DNS rebinding），轉址每一跳都重新檢查；限時、限大小、限格式。
"""
import html
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import threading
import time
import urllib.parse
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from xml.etree import ElementTree

UA = "Mozilla/5.0 (compatible; OMNIS-LabBot/1.0; +lab portal read-only tools)"
TIMEOUT = 10
MAX_BYTES = 1_500_000
MAX_TEXT = 6000
MAX_REDIRECTS = 4
ALLOWED_PORTS = {80, 443}
# 校內網段也不連，規則跟 agent/omnis_agent/web.py 一樣
BLOCK = [ipaddress.ip_network(n.strip()) for n in os.environ.get("TOOLS_BLOCK", "140.115.0.0/16").split(",") if n.strip()]
ALLOWED_TYPES = ("text/html", "text/plain", "application/json", "application/xml", "text/xml",
                 "application/rss+xml", "application/atom+xml", "application/xhtml+xml")


class ToolError(Exception):
    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.status = status


# ── 網址檢查（SSRF 防線）────────────────────────────────
def _bad_ip(ip: str) -> bool:
    a = ipaddress.ip_address(ip.split("%")[0])
    if getattr(a, "ipv4_mapped", None):
        a = a.ipv4_mapped
    return (a.is_private or a.is_loopback or a.is_link_local or a.is_multicast
            or a.is_reserved or a.is_unspecified or (a.version == 4 and a in ipaddress.ip_network("100.64.0.0/10"))
            or any(a.version == n.version and a in n for n in BLOCK))


def resolve_public(host: str, port: int) -> str:
    """解析主機名；任何一個位址不是公網就拒絕，回傳第一個可用 IP。"""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise ToolError("網址解析不到主機")
    ips = [i[4][0] for i in infos]
    if not ips or any(_bad_ip(i) for i in ips):
        raise ToolError("這個網址指向內部或保留位址，不能讀取", 403)
    return ips[0]


def check_url(url: str) -> urllib.parse.SplitResult:
    u = urllib.parse.urlsplit(url.strip())
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ToolError("只能讀 http 或 https 網址")
    if u.username or u.password:
        raise ToolError("網址不能夾帶帳號密碼")
    port = u.port or (443 if u.scheme == "https" else 80)
    if port not in ALLOWED_PORTS:
        raise ToolError("只能連 80 或 443 埠", 403)
    return u


class _PinnedHTTP(http.client.HTTPConnection):
    def __init__(self, host, ip, port, timeout):
        super().__init__(host, port, timeout=timeout)
        self._ip = ip

    def connect(self):
        self.sock = socket.create_connection((self._ip, self.port), self.timeout)


class _PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, ip, port, timeout):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._ip = ip

    def connect(self):
        raw = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname=self.host)


def http_get(url: str, accept: str = "*/*", resolver=resolve_public) -> tuple[str, bytes, str]:
    """安全的 GET：回傳 (最後網址, 內容, content-type)。"""
    for _ in range(MAX_REDIRECTS + 1):
        u = check_url(url)
        port = u.port or (443 if u.scheme == "https" else 80)
        ip = resolver(u.hostname, port)
        conn = (_PinnedHTTPS if u.scheme == "https" else _PinnedHTTP)(u.hostname, ip, port, TIMEOUT)
        path = (u.path or "/") + (("?" + u.query) if u.query else "")
        try:
            conn.request("GET", path, headers={"Host": u.netloc.split("@")[-1], "User-Agent": UA, "Accept": accept,
                                               "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.5", "Accept-Encoding": "identity"})
            r = conn.getresponse()
            if r.status in (301, 302, 303, 307, 308) and r.getheader("Location"):
                url = urllib.parse.urljoin(url, r.getheader("Location"))
                continue
            if r.status >= 400:
                raise ToolError(f"對方網站回應 HTTP {r.status}", 502)
            ctype = (r.getheader("Content-Type") or "").split(";")[0].strip().lower()
            if not any(ctype.startswith(t) for t in ALLOWED_TYPES):
                raise ToolError(f"不支援的內容格式（{ctype or '未知'}），只讀網頁、文字、JSON", 415)
            data = b""
            try:
                while len(data) < MAX_BYTES:
                    chunk = r.read(16384)
                    if not chunk:
                        break
                    data += chunk
            except (socket.timeout, TimeoutError):
                if not data:     # 讀到一半逾時：有內容就用已收到的部分
                    raise
            data = data[:MAX_BYTES]
            return url, data, ctype + ";" + (r.headers.get_content_charset() or "")
        except (socket.timeout, TimeoutError):
            raise ToolError("對方網站太久沒回應", 504)
        except (OSError, http.client.HTTPException, ssl.SSLError) as e:
            raise ToolError(f"連線失敗：{type(e).__name__}", 502)
        finally:
            conn.close()
    raise ToolError("轉址太多次", 508)


# ── 文字抽取 ──────────────────────────────────────────
class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "template", "svg", "head", "nav", "footer", "form", "iframe"}
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "blockquote", "pre"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.title, self._in_title = [], 0, "", False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag in self.SKIP and tag != "head":
            self.skip += 1
        if tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in self.SKIP and tag != "head" and self.skip:
            self.skip -= 1
        if tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, d):
        if self._in_title:
            self.title += d
        elif not self.skip:
            self.out.append(d)


def to_text(data: bytes, ctype: str) -> tuple[str, str]:
    kind, _, charset = ctype.partition(";")
    for enc in (charset or "utf-8", "utf-8", "big5", "gb18030"):
        try:
            raw = data.decode(enc)
            break
        except (UnicodeDecodeError, LookupError):
            continue
    else:
        raw = data.decode("utf-8", "replace")
    title = ""
    if "html" in kind:
        p = _Text()
        p.feed(raw)
        raw, title = "".join(p.out), p.title.strip()
    raw = re.sub(r"[ \t　]+", " ", raw)
    raw = re.sub(r"\n\s*\n+", "\n", raw).strip()
    return title, raw


def fetch(url: str, resolver=resolve_public) -> dict:
    final, data, ctype = http_get(url, "text/html,text/plain,application/json;q=0.9,*/*;q=0.5", resolver)
    title, text = to_text(data, ctype)
    cut = len(text) > MAX_TEXT
    return {"url": final, "title": title, "text": text[:MAX_TEXT], "truncated": cut}


# ── 搜尋 ──────────────────────────────────────────────
def _clip(s: str, n: int = 300) -> str:
    s = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()
    return s[:n]


def search_searxng(base: str, query: str, topic: str, n: int, getter=None) -> list[dict]:
    q = urllib.parse.urlencode({"q": query, "format": "json", "language": "zh-TW",
                                "categories": "news" if topic == "news" else "general"})
    url = base.rstrip("/") + "/search?" + q
    if getter:
        body = getter(url)
    else:   # SearXNG 在內網，直接連（網址來自管理者設定，不是使用者輸入）
        u = urllib.parse.urlsplit(url)
        c = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=TIMEOUT)
        try:
            c.request("GET", u.path + "?" + u.query, headers={"Accept": "application/json", "User-Agent": UA})
            body = c.getresponse().read(MAX_BYTES)
        finally:
            c.close()
    items = json.loads(body).get("results", [])[:n]
    return [{"title": _clip(i.get("title"), 120), "url": i.get("url", ""), "snippet": _clip(i.get("content")),
             **({"date": i["publishedDate"]} if i.get("publishedDate") else {})} for i in items]


def search_news_rss(query: str, n: int, getter=None) -> list[dict]:
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": query + " when:2d" if "when:" not in query else query, "hl": "zh-TW", "gl": "TW", "ceid": "TW:zh-Hant"})
    data = getter(url) if getter else http_get(url, "application/rss+xml,*/*")[1]
    out = []
    for it in ElementTree.fromstring(data).iter("item"):
        src = it.find("source")
        out.append({"title": _clip(it.findtext("title"), 150), "url": it.findtext("link") or "",
                    "snippet": _clip(it.findtext("description"), 200), "date": it.findtext("pubDate") or "",
                    **({"source": src.text} if src is not None and src.text else {})})
        if len(out) >= n:
            break
    return out


def search_wikipedia(query: str, n: int, getter=None) -> list[dict]:
    out = []
    for lang in ("zh", "en"):
        url = f"https://{lang}.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
            {"action": "query", "list": "search", "srsearch": query, "format": "json", "srlimit": n, "utf8": 1})
        data = getter(url) if getter else http_get(url, "application/json")[1]
        for i in json.loads(data).get("query", {}).get("search", []):
            out.append({"title": i["title"], "url": f"https://{lang}.wikipedia.org/wiki/" + urllib.parse.quote(i["title"].replace(" ", "_")),
                        "snippet": _clip(i.get("snippet"))})
        if out:
            break
    return out[:n]


def search(query: str, topic: str = "general", n: int = 5, getter=None) -> dict:
    query = (query or "").strip()
    if not query or len(query) > 300:
        raise ToolError("搜尋字串要 1–300 字")
    topic = "news" if topic == "news" else "general"
    n = max(1, min(int(n or 5), 8))
    base = os.environ.get("SEARXNG_URL", "").strip()
    try:
        if base:
            res, src = search_searxng(base, query, topic, n, getter), "searxng"
        elif topic == "news":
            res, src = search_news_rss(query, n, getter), "google-news-rss"
        else:
            res, src = search_wikipedia(query, n, getter), "wikipedia"
    except ToolError:
        raise
    except Exception as e:
        raise ToolError(f"搜尋來源失敗：{type(e).__name__}", 502)
    return {"query": query, "topic": topic, "source": src, "results": res}


# ── HTTP 服務 ─────────────────────────────────────────
class Limiter:
    """全站共用的簡單限流：每分鐘最多 N 次。"""
    def __init__(self, per_min: int = 40):
        self.per_min, self.hits, self.lock = per_min, [], threading.Lock()

    def ok(self) -> bool:
        now = time.time()
        with self.lock:
            self.hits = [t for t in self.hits if now - t < 60]
            if len(self.hits) >= self.per_min:
                return False
            self.hits.append(now)
            return True


LIMIT = Limiter(int(os.environ.get("TOOLS_PER_MIN", "40")))


class Handler(BaseHTTPRequestHandler):
    server_version = "omnis-tools"

    def log_message(self, fmt, *a):   # 記工具與長度，不記查詢內容（隱私）
        pass

    def _send(self, status: int, obj: dict):
        raw = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self._send(200, {"ok": True}) if self.path.rstrip("/").endswith("/health") else self._send(404, {"error": "not found"})

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 8192:
                raise ToolError("請求太大", 413)
            raw = self.rfile.read(n)          # 先讀完本體再回應，否則客戶端會收到連線重設
            key = os.environ.get("TOOLS_API_KEY", "")
            if key and self.headers.get("Authorization", "") != f"Bearer {key}":
                raise ToolError("需要金鑰", 401)
            if not LIMIT.ok():
                raise ToolError("查詢太頻繁，稍後再試", 429)
            body = json.loads(raw or b"{}")
            name = self.path.rstrip("/").rsplit("/", 1)[-1]
            if name == "search":
                out = search(body.get("query"), body.get("topic", "general"), body.get("max_results", 5))
            elif name == "fetch":
                out = fetch(str(body.get("url", "")))
            else:
                raise ToolError("沒有這個工具", 404)
            self._send(200, out)
        except ToolError as e:
            self._send(e.status, {"error": str(e)})
        except (ValueError, json.JSONDecodeError):
            self._send(400, {"error": "請求格式不對"})
        except Exception as e:   # 不把內部細節回給使用者
            self._send(500, {"error": f"工具內部錯誤（{type(e).__name__}）"})


def main():
    host, port = os.environ.get("TOOLS_HOST", "127.0.0.1"), int(os.environ.get("TOOLS_PORT", "8791"))
    ThreadingHTTPServer((host, port), Handler).serve_forever()


if __name__ == "__main__":
    main()
