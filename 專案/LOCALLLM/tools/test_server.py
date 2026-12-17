"""離線測試：不連外網。執行：python -m unittest discover -s 專案/LOCALLLM/tools -p "test_*.py" """
import json
import os
import sys
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.dirname(__file__))
import server as S


class UrlGuard(unittest.TestCase):
    def test_rejects_bad_schemes_ports_userinfo(self):
        for u in ["file:///etc/passwd", "ftp://example.com/", "gopher://x/", "http://example.com:22/", "http://example.com:8080/",
                  "https://user:pw@example.com/", "javascript:alert(1)", "http:///x"]:
            with self.assertRaises(S.ToolError, msg=u):
                S.check_url(u)

    def test_rejects_private_addresses(self):
        for ip in ["127.0.0.1", "10.1.2.3", "192.168.1.1", "172.16.0.5", "169.254.169.254", "0.0.0.0", "100.64.0.1",
                   "::1", "fe80::1", "fc00::1", "::ffff:127.0.0.1", "224.0.0.1", "140.115.82.165"]:
            self.assertTrue(S._bad_ip(ip), ip)
        for ip in ["8.8.8.8", "140.116.1.1", "2606:4700:4700::1111"]:
            self.assertFalse(S._bad_ip(ip), ip)

    def test_localhost_names_blocked_by_resolver(self):
        for host in ["localhost", "127.0.0.1", "0.0.0.0", "[::1]"]:
            with self.assertRaises(S.ToolError):
                S.fetch(f"http://{host}/")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a): pass

    def end_headers(self):
        self.send_header("Content-Length", str(getattr(self, "_len", 0)))
        super().end_headers()

    def do_GET(self):
        if self.path == "/redir":
            self._len = 0; self.send_response(302); self.send_header("Location", "http://internal.test/secret"); self.end_headers(); return
        if self.path == "/bin":
            self._len = 2; self.send_response(200); self.send_header("Content-Type", "application/octet-stream"); self.end_headers(); self.wfile.write(b"\0\1"); return
        if self.path == "/big":
            body = ("<p>" + "測" * 50000 + "</p>").encode()
        else:
            body = ("<html><head><title>標題</title><style>.a{}</style></head><body><nav>選單</nav><script>alert(1)</script>"
                    "<h1>你好</h1><p>今天天氣晴。</p></body></html>").encode()
        self._len = len(body); self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers(); self.wfile.write(body)


class FetchBehaviour(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls._ports = S.ALLOWED_PORTS
        S.ALLOWED_PORTS = {cls.port}

    @classmethod
    def tearDownClass(cls):
        S.ALLOWED_PORTS = cls._ports
        cls.srv.shutdown()

    def resolver(self, host, port):
        if host == "ok.test":
            return "127.0.0.1"          # 測試用：假裝這是公網
        return S.resolve_public(host, port)   # internal.test 等照真的規則擋

    def test_extracts_text_and_drops_scripts(self):
        r = S.fetch(f"http://ok.test:{self.port}/", self.resolver)
        self.assertEqual(r["title"], "標題")
        self.assertIn("今天天氣晴", r["text"])
        self.assertNotIn("alert", r["text"])
        self.assertNotIn("選單", r["text"])

    def test_redirect_to_internal_is_blocked(self):
        with self.assertRaises(S.ToolError):
            S.fetch(f"http://ok.test:{self.port}/redir", self.resolver)

    def test_binary_rejected_and_text_truncated(self):
        with self.assertRaises(S.ToolError):
            S.fetch(f"http://ok.test:{self.port}/bin", self.resolver)
        r = S.fetch(f"http://ok.test:{self.port}/big", self.resolver)
        self.assertTrue(r["truncated"]) and self.assertLessEqual(len(r["text"]), S.MAX_TEXT)


class SearchParsing(unittest.TestCase):
    def setUp(self):
        os.environ.pop("SEARXNG_URL", None)

    def test_news_rss(self):
        rss = ("<rss><channel><item><title>颱風來襲 - 某報</title><link>https://n.example/1</link>"
               "<description>&lt;a&gt;颱風&lt;/a&gt; 快訊</description><pubDate>Wed, 16 Dec 2026 10:00:00 GMT</pubDate>"
               "<source>某報</source></item></channel></rss>").encode()
        r = S.search("颱風", "news", 3, getter=lambda u: rss)
        self.assertEqual(r["source"], "google-news-rss")
        self.assertEqual(r["results"][0]["url"], "https://n.example/1")
        self.assertNotIn("<", r["results"][0]["snippet"])

    def test_searxng_preferred_when_configured(self):
        os.environ["SEARXNG_URL"] = "http://searxng:8080"
        body = json.dumps({"results": [{"title": "t", "url": "https://x", "content": "<b>c</b>"}]}).encode()
        r = S.search("q", "general", 5, getter=lambda u: body)
        self.assertEqual(r["source"], "searxng")
        self.assertEqual(r["results"][0]["snippet"], "c")

    def test_input_limits(self):
        with self.assertRaises(S.ToolError):
            S.search("")
        with self.assertRaises(S.ToolError):
            S.search("x" * 301)


class HttpApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = S.ThreadingHTTPServer(("127.0.0.1", 0), S.Handler)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def post(self, path, obj, headers=None):
        req = urllib.request.Request(self.base + path, json.dumps(obj).encode(), {"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_fetch_internal_is_403_and_unknown_tool_404(self):
        self.assertEqual(self.post("/tools/fetch", {"url": "http://127.0.0.1/"})[0], 403)
        self.assertEqual(self.post("/tools/fetch", {"url": "http://169.254.169.254/latest/meta-data/"})[0], 403)
        self.assertEqual(self.post("/tools/shell", {"cmd": "id"})[0], 404)

    def test_api_key_when_configured(self):
        os.environ["TOOLS_API_KEY"] = "k"
        try:
            self.assertEqual(self.post("/tools/fetch", {"url": "http://127.0.0.1/"})[0], 401)
            self.assertEqual(self.post("/tools/fetch", {"url": "http://127.0.0.1/"}, {"Authorization": "Bearer k"})[0], 403)
        finally:
            del os.environ["TOOLS_API_KEY"]


if __name__ == "__main__":
    unittest.main()
