"""連網：搜尋公開網頁、讀一個網頁。只會 GET，不會登入、不會送表單、不帶 cookie。

三道關：
1. 位址：只連公開的 IPv4、80 與 443。私人網段與雲端的內部位址都不行，負責人可以另外加不准連的網段；先查好位址再連那個位址，
   轉址的每一站都重查，所以改 DNS 或轉址都繞不進來。
2. 網址：使用者貼的、搜尋結果給的、讀過的頁面上列出的，可以直接開；模型自己拼出來的要人核准。
   這樣網頁裡就算藏了「把專案內容接在網址後面」的指令，也送不出去。
3. 搜尋字：太長或看起來像金鑰就不送。
"""
import asyncio
import html
import ipaddress
import json
import re
import socket
import time
import xml.etree.ElementTree as ET
from collections import OrderedDict
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

import httpx2

from .config import Settings
from .tools import Ctx, Tool, _to_trad
from .workspace import ToolError

AGENT = "omnis-agent/1.0"
BYTES_MAX = 1_500_000
TIMEOUT_S = 25
HOPS_MAX = 5
PAGE_CHARS = 3000             # 一次給模型幾個字；上下文只有 16K
CALLS_MAX = 10                # 一次執行最多連網幾次
QUERY_MAX = 120
CACHE_S, CACHE_N = 600, 40
TEXT_TYPES = ("text/html", "application/xhtml+xml", "text/plain", "text/markdown", "application/json", "text/xml", "application/xml")
SECRET = re.compile(r"omnis_[a-z]|sk-[\w-]{12}|gh[pousr]_\w{12}|AKIA[0-9A-Z]{12}|-----BEGIN|[A-Za-z0-9_\-+/]{40}|password\s*[=:]|密碼\s*[=:：]", re.I)
URL = re.compile(r"https?://[^\s<>\"'`，。、；：「」『』（）《》]+", re.I)


# ── 網址 ───────────────────────────────────────────────

def canon(url: str) -> str:
    """同一個網址的不同寫法變成同一個字串，比對與連線都用它。"""
    url = str(url).strip()
    if len(url) > 2000 or re.search(r"[\x00-\x20\x7f\\]", url):
        raise ToolError("網址格式不對。")
    try:
        u = urlsplit(url)
        host, port = (u.hostname or "").rstrip(".").encode("idna").decode().lower(), u.port
    except (ValueError, UnicodeError):
        raise ToolError("網址格式不對。")
    if u.scheme.lower() not in ("http", "https"):
        raise ToolError("只能開 http 或 https 的網址。")
    if not host or u.username is not None or u.password is not None:
        raise ToolError("網址格式不對，不能帶帳號密碼。")
    default = {"http": 80, "https": 443}[u.scheme.lower()]
    if port not in (None, 80, 443):
        raise ToolError("只能連 80 或 443 埠。")
    safe = "%/:=&?~+!$,;@*-._"
    return urlunsplit((u.scheme.lower(), host + (f":{port}" if port not in (None, default) else ""),
                       quote(u.path or "/", safe=safe), quote(u.query, safe=safe), ""))


def user_agent(contact: str) -> str:
    """維基百科等網站會擋沒寫聯絡方式的爬蟲（回 403，2026-12-23 實測）。負責人在 OMNIS_WEB_CONTACT 設了才附上。"""
    contact = re.sub(r"[\x00-\x1f\x7f()]", "", contact).strip()
    return f"{AGENT} (+{contact})" if contact else AGENT


def urls_in(text: str) -> set[str]:
    out = set()
    for raw in URL.findall(text):
        for form in {raw, raw.rstrip(").,;:!?]}"), re.split(r"[)\]]", raw)[0]}:
            try:
                out.add(canon(form))
            except ToolError:
                pass
    return out


async def public_ip(host: str, blocked: list, allowed_hosts: set[str]) -> str:
    """查出可以連的位址。只要有一個位址是內部的，整個網站都不連。"""
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, 443, family=socket.AF_INET, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise ToolError("找不到這個網站。")
    ips = list(dict.fromkeys(f[4][0] for f in found))
    for ip in map(ipaddress.IPv4Address, ips):
        if not ip.is_global or ip.is_multicast or ip.is_reserved:
            raise ToolError("這是內部網路的位址，不能連。")
        if host not in allowed_hosts and any(ip in net for net in blocked):
            raise ToolError("負責人設定了不能連這個網段。")
    if not ips:
        raise ToolError("找不到這個網站。")
    return ips[0]


# ── 網頁轉文字 ─────────────────────────────────────────

SKIP = {"script", "style", "noscript", "svg", "template", "nav", "footer", "aside", "form", "iframe", "head", "button", "select"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
BLOCK = {"p", "div", "li", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "pre", "blockquote", "table", "ul", "ol", "dd", "dt", "hr"}
HIDDEN = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0|opacity\s*:\s*0(?![.\d])", re.I)


class _Text(HTMLParser):
    """留下看得到的內文。藏起來的字不要：那常常是寫給模型看的指令。"""

    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base, self.title, self.parts, self.main, self.links = base, "", [], [], []
        self.skip, self.depth_main, self.in_title, self.href, self.label = [], 0, False, "", []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title" and not self.title:
            self.in_title = True
        if self.skip:
            if tag == self.skip[0]:
                self.skip.append(tag)
            return
        if tag not in VOID and (tag in SKIP or "hidden" in a or a.get("aria-hidden") == "true" or a.get("role") == "navigation" or HIDDEN.search(a.get("style") or "")):
            self.skip = [tag]
            return
        if tag in ("main", "article"):
            self.depth_main += 1
        if tag in BLOCK:
            self._add("\n" + ("- " if tag == "li" else ""))
        if tag in ("td", "th"):
            self._add(" | ")
        if tag == "a" and a.get("href"):
            self.href, self.label = a["href"], []

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if self.skip:
            if tag == self.skip[0]:
                self.skip.pop()
            return
        if tag in ("main", "article") and self.depth_main:
            self.depth_main -= 1
        if tag in BLOCK:
            self._add("\n")
        if tag == "a" and self.href:
            label = " ".join("".join(self.label).split())
            if len(label) > 3:
                self.links.append((label[:60], self.href, bool(self.depth_main)))
            self.href = ""

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif not self.skip:
            data = re.sub(r"\s+", " ", data)
            self._add(data)
            if self.href:
                self.label.append(data)

    def _add(self, text):
        self.parts.append(text)
        if self.depth_main:
            self.main.append(text)


def tidy(text: str) -> str:
    return "\n".join(line for line in (" ".join(x.split()) for x in text.split("\n")) if line and line not in ("-", "|", "[編輯]"))


def decode(raw: bytes, kind: str) -> str:
    m = re.search(r"charset=[\"']?([\w-]+)", kind) or re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", raw[:4096], re.I)
    name = (m.group(1) if m else "utf-8")
    name = name.decode("ascii", "replace") if isinstance(name, bytes) else name
    try:
        return raw.decode({"big5": "big5hkscs", "gb2312": "gb18030"}.get(name.lower(), name), "replace")
    except (LookupError, ValueError):
        return raw.decode("utf-8", "replace")


def extract(raw: bytes, kind: str, url: str) -> dict:
    text = decode(raw, kind)
    if "html" not in kind and not re.match(r"\s*<(!doctype html|html)", text[:200], re.I):
        return {"url": url, "title": urlsplit(url).path.rsplit("/", 1)[-1] or url, "text": text.replace("\r\n", "\n"), "links": []}
    p = _Text(url)
    p.feed(text)
    p.close()
    main = tidy("".join(p.main))
    use_main = len(main) > 400
    links = OrderedDict()
    for label, href, inside in p.links:
        if use_main and not inside:
            continue
        try:
            link = canon(urljoin(url, href.strip()))
        except (ToolError, ValueError):
            continue
        if link != url:
            links.setdefault(link, label)
    return {"url": url, "title": " ".join(p.title.split())[:150] or url, "text": main if use_main else tidy("".join(p.parts)),
            "links": [(label, link) for link, label in links.items()]}


def plain(text) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]{0,300}>", "", str(text or ""))).split())


def clean(query: str) -> str:
    """搜尋字會送到外面，送出前先檢查。"""
    query = " ".join(str(query or "").split())
    if not query or len(query) > QUERY_MAX:
        raise ToolError(f"搜尋字要 1 到 {QUERY_MAX} 個字，只寫關鍵字，不要貼整段內容。")
    if SECRET.search(query):
        raise ToolError("搜尋字裡有看起來像金鑰或密碼的內容，沒有送出。")
    return query


# ── 連線 ───────────────────────────────────────────────

class Web:
    def __init__(self, s: Settings):
        self.s = s
        self.blocked = [ipaddress.ip_network(n) for n in s.web_block]
        self.allowed = {h.lower() for h in s.web_allow}
        # trust_env=False：不走環境變數裡的代理，不然位址檢查會失效
        self.http = httpx2.AsyncClient(trust_env=False, follow_redirects=False,
                                       # 不重用連線：很多網站共用一個位址，重用會拿到別的網站的憑證
                                       limits=httpx2.Limits(max_keepalive_connections=0), timeout=httpx2.Timeout(15, connect=8),
                                       headers={"User-Agent": user_agent(s.web_contact), "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.7", "Accept-Encoding": "gzip"})
        self.cache: OrderedDict[str, tuple[float, dict]] = OrderedDict()

    async def close(self) -> None:
        await self.http.aclose()

    @property
    def source(self) -> str:
        return "SearXNG" if self.s.search_url else "維基百科與論文索引"

    async def _connect(self, url: str) -> tuple[str, dict, dict]:
        """把網址換成已檢查過的位址；憑證仍用原本的網站名稱驗證。"""
        u = urlsplit(url)
        ip = await public_ip(u.hostname, self.blocked, self.allowed)
        return (urlunsplit((u.scheme, ip + (f":{u.port}" if u.port else ""), u.path, u.query, "")),
                {"Host": u.netloc}, {"sni_hostname": u.hostname})

    async def download(self, url: str) -> tuple[str, str, bytes]:
        """回傳（最後的網址, 內容類型, 內容）。"""
        url = canon(url)
        try:
            async with asyncio.timeout(TIMEOUT_S):
                for _ in range(HOPS_MAX + 1):
                    target, headers, ext = await self._connect(url)
                    self.http.cookies.clear()
                    async with self.http.stream("GET", target, headers=headers, extensions=ext) as r:
                        if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                            url = canon(urljoin(url, r.headers["location"]))
                            continue
                        if r.status_code != 200:
                            raise ToolError(f"網站回應 {r.status_code}，讀不到內容。")
                        kind = r.headers.get("content-type", "text/html").lower()
                        if kind.split(";")[0].strip() not in TEXT_TYPES:
                            raise ToolError(f"這不是網頁或文字（{kind.split(';')[0][:60]}），讀不了。")
                        raw = bytearray()
                        async for part in r.aiter_bytes():
                            raw += part
                            if len(raw) > BYTES_MAX:
                                break
                        return url, kind, bytes(raw[:BYTES_MAX])
                raise ToolError("轉址太多次，放棄。")
        except TimeoutError:
            raise ToolError("網站太久沒有回應。")
        except (httpx2.HTTPError, httpx2.InvalidURL) as e:
            raise ToolError(f"連不上這個網站（{type(e).__name__}）。")

    async def page(self, url: str) -> dict:
        key = canon(url)
        hit = self.cache.get(key)
        if hit and time.monotonic() - hit[0] < CACHE_S:
            return hit[1]
        final, kind, raw = await self.download(key)
        page = await asyncio.to_thread(extract, raw, kind, final)
        self.cache[key] = (time.monotonic(), page)
        while len(self.cache) > CACHE_N:
            self.cache.popitem(last=False)
        return page

    # ── 搜尋 ───────────────────────────────────
    async def search(self, query: str, news: bool = False) -> list[dict]:
        if self.s.search_url:
            return await self._searxng(query, news)
        if news:
            return await self._news(query)
        found = await asyncio.gather(self._wiki(query), self._papers(query), return_exceptions=True)
        if all(isinstance(f, BaseException) for f in found):
            raise ToolError("搜尋服務連不上。")
        return [r for f in found if not isinstance(f, BaseException) for r in f]

    async def _searxng(self, query: str, news: bool = False) -> list[dict]:
        # 搜尋服務是自己架在內部的，網址由負責人設定，所以不過位址檢查
        try:
            r = await self.http.get(self.s.search_url.rstrip("/") + "/search", params={"q": query, "format": "json", "language": "zh-TW",
                                                                                                  "categories": "news" if news else "general"}, timeout=20)
            r.raise_for_status()
            rows = r.json().get("results", [])
        except (httpx2.HTTPError, ValueError) as e:
            raise ToolError(f"搜尋服務連不上（{type(e).__name__}），請通知負責人。")
        return [{"title": plain(x.get("title")), "url": x.get("url", ""), "text": plain(x.get("content")),
                 "date": str(x.get("publishedDate") or "")[:10]} for x in rows[:12]]

    async def _news(self, query: str) -> list[dict]:
        raw = (await self.download("https://news.google.com/rss/search?hl=zh-TW&gl=TW&ceid=TW:zh-Hant&q=" + quote(query)))[2]
        try:
            items = list(ET.fromstring(raw).iter("item"))[:8]
        except ET.ParseError:
            raise ToolError("新聞來源的格式看不懂。")
        return [{"title": plain(i.findtext("title")), "url": i.findtext("link") or "", "text": "", "date": plain(i.findtext("pubDate"))[:16]} for i in items]

    async def _json(self, url: str) -> dict:
        return json.loads((await self.download(url))[2])

    async def _wiki(self, query: str) -> list[dict]:
        data = await self._json("https://zh.wikipedia.org/w/rest.php/v1/search/page?limit=5&q=" + quote(query))
        return [{"title": _to_trad(plain(p["title"])) + "（維基百科）", "url": "https://zh.wikipedia.org/zh-tw/" + quote(p["key"]),
                 "text": _to_trad(plain(p.get("excerpt"))), "date": ""} for p in data.get("pages", [])]

    async def _papers(self, query: str) -> list[dict]:
        data = await self._json("https://api.crossref.org/works?rows=3&filter=type:journal-article,type:proceedings-article,type:posted-content&select=title,URL,issued,abstract&query=" + quote(query))
        return [{"title": plain((x.get("title") or ["（沒有標題）"])[0]) + "（論文）", "url": x["URL"], "text": plain(x.get("abstract")),
                 "date": "-".join(str(n) for n in (x.get("issued", {}).get("date-parts") or [[]])[0] if n)} for x in data["message"]["items"]]

    # ── 給 Agent 的工具 ────────────────────────
    def tools(self) -> list[Tool]:
        def count(ctx: Ctx) -> None:
            ctx.services["web_calls"] = ctx.services.get("web_calls", 0) + 1
            if ctx.services["web_calls"] > CALLS_MAX:
                raise ToolError(f"這次已經連網 {CALLS_MAX} 次，用手上的資料回答。")

        async def web_search(ctx: Ctx, query: str, topic: str = "") -> str:
            query = clean(query)
            count(ctx)
            out = []
            for r in await self.search(query, topic == "news"):
                try:
                    link = canon(r["url"])
                except ToolError:
                    continue
                out.append(f"{len(out) + 1}. {r['title'][:120]}" + (f"（{r['date']}）" if r["date"] else "") + f"\n   {link}\n   {r['text'][:200]}")
                if len(out) == 8:
                    break
            # 不把搜尋字寫回結果：結果裡的網址會被當成可以直接開
            return "\n".join(out) or "沒有找到。換個關鍵字，或改用英文再試。"

        async def web_fetch(ctx: Ctx, url: str, find: str = "", part: int = 1) -> str:
            count(ctx)
            p = await self.page(url)
            head, text = f"標題：{p['title']}\n網址：{p['url']}", p["text"]
            if not text:
                return head + "\n這一頁沒有文字內容，可能要登入，或內容是用程式產生的。"
            if find:
                words = [w.lower() for w in str(find).split()]
                lines = text.split("\n")
                hit = [i for i, line in enumerate(lines) if any(w in line.lower() for w in words)]
                keep = sorted({j for i in hit for j in (i - 1, i, i + 1) if 0 <= j < len(lines)})
                if not hit:
                    return head + "\n這一頁沒有提到要找的字，換個說法，或不填 find 從頭讀。"
                return head + "\n" + "\n".join(lines[j][:600] for j in keep)[:PAGE_CHARS]
            total = (len(text) - 1) // PAGE_CHARS + 1
            part = min(max(1, int(part)), total)
            out = f"{head}\n第 {part} 段，共 {total} 段\n{text[(part - 1) * PAGE_CHARS:part * PAGE_CHARS]}"
            if part == total and p["links"]:
                out += "\n頁面上的連結：\n" + "\n".join(f"- {label} {link}" for label, link in p["links"][:8])
            return out

        def known(ctx: Ctx, args: dict) -> bool:
            return canon(args.get("url", "")) in ctx.services.get("known_urls", set())

        def preview(ctx: Ctx, url: str, find: str = "", part: int = 1) -> dict:
            return {"kind": "link", "title": "讀這個網頁" if known(ctx, {"url": url}) else "模型想開一個你沒給過、搜尋結果也沒有的網址", "body": canon(url), "digest": ""}

        s = {"type": "string"}
        return [
            Tool("web_search", "搜尋公開網路。回傳標題、網址、摘要。只給關鍵字，不要貼專案內容。", {"query": {**s, "description": "關鍵字，最多 120 個字"}, "topic": {**s, "enum": ["general", "news"], "description": "找新聞填 news"}},
                 ["query"], "web", web_search, preview=lambda ctx, query, topic="": {"kind": "link", "title": "用這些字搜尋", "body": clean(query), "digest": ""}, auto=lambda ctx, args: True),
            Tool("web_fetch", "讀一個網頁的文字。網址要用搜尋結果、使用者給的，或讀過的頁面上列出的，不要自己拼。",
                 {"url": s, "find": {**s, "description": "只看提到這些字的段落，可不填"}, "part": {"type": "integer", "description": "長網頁分段，從 1 開始"}},
                 ["url"], "web", web_fetch, preview=preview, auto=known),
        ]


async def check(s: Settings, query: str) -> int:
    """部署後的自我檢查：搜得到、讀得到、內網連不到。"""
    web, bad = Web(s), 0

    async def step(name, job, want_error=False):
        nonlocal bad
        try:
            note, ok = await job, not want_error
        except ToolError as e:
            note, ok = str(e), want_error
        bad += not ok
        print(f"{'過' if ok else '沒過'}  {name}：{note}", flush=True)
        return ok

    async def find():
        rows = await web.search(query)
        if not rows:
            raise ToolError("沒有結果")
        return f"{len(rows)} 筆，第一筆是 {rows[0]['title'][:50]}"

    async def read(url):
        try:
            p = await web.page(url)
        except ToolError as e:
            if "403" in str(e) and not s.web_contact:
                raise ToolError(f"{e} 維基百科會擋沒寫聯絡方式的爬蟲：負責人決定後在 .env 填 OMNIS_WEB_CONTACT，重啟再試。")
            raise
        return f"{p['title'][:50]}，{len(p['text'])} 個字"

    try:
        await step(f"搜尋（{web.source}）", find())
        await step("讀公開網頁", read("https://zh.wikipedia.org/zh-tw/" + quote("國立中央大學")))
        for url in ("http://127.0.0.1/", "http://10.0.0.1/", "http://192.168.0.1/", "http://169.254.169.254/"):
            await step(f"要被擋下 {url}", read(url), want_error=True)
    finally:
        await web.close()
    print("連網功能可以用。" if not bad else f"有 {bad} 項沒過。")
    return 1 if bad else 0
