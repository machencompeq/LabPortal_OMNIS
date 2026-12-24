"""假的 OpenAI 相容模型，測試用：不需要顯卡、不需要金鑰。

使用者訊息裡每一行 `CALL <工具名> <JSON 參數>` 會依序變成一次工具呼叫，
全部做完後回「完成：」加上最後一個工具結果的開頭。其他文字直接回「收到：…」。
  GPUWAIT  先送兩行仲裁器的排隊心跳再開始回答
  GPUBUSY  送出仲裁器的「顯卡忙」錯誤
  BADCALL  第一次回 500，模擬 Ollama 讀不懂 gpt-oss 寫的工具參數；BADCALLS 是每次都這樣
  LOADFAIL 第一次回模型載入失敗（Ollama 的 llama-server 當掉）；LOADFAILS 是每次都這樣
  FORGET   第一次直接回答，不查資料（測 Agent 會不會要求先讀檔）
  STUBBORN 不管有沒有給工具，一直叫同一個工具（gpt-oss 在最後一步的毛病）

單獨執行：python fake_llm.py 8799
"""
import json
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SEEN: list[dict] = []  # 收到的請求，測試可以檢查
HEADERS: list[dict] = []


def text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(p.get("text", "") for p in content if isinstance(p, dict))
    return ""


def decide(body: dict) -> dict:
    msgs = body.get("messages", [])
    users = [i for i, m in enumerate(msgs) if m["role"] == "user" and "CALL " in text_of(m["content"])]
    plain = [i for i, m in enumerate(msgs) if m["role"] == "user"]
    last = plain[-1] if plain else 0
    ask = text_of(msgs[last]["content"]) if msgs else ""
    start = last
    if "CALL " not in ask and users and "FORGET" in text_of(msgs[users[-1]]["content"]):
        start, ask = users[-1], text_of(msgs[users[-1]]["content"]).replace("FORGET", "")
    calls = re.findall(r"CALL (\S+) (\{.*\})", ask)
    results = [m for m in msgs[start:] if m["role"] == "tool"]
    if "FORGET" in ask and not results:
        return {"text": "我猜是這樣。"}
    stubborn = [re.findall(r"CALL (\S+) (\{.*\})", text_of(m["content"])) for m in msgs if m["role"] == "user" and "STUBBORN" in text_of(m["content"])]
    if stubborn and stubborn[0]:
        name, args = stubborn[0][0]
        return {"call": (name, args, f"call_{len(msgs)}")}
    if body.get("tools") and len(results) < len(calls):
        name, args = calls[len(results)]
        return {"call": (name, args, f"call_{len(msgs)}_{len(results)}")}
    if results:
        return {"text": "完成：" + text_of(results[-1]["content"])[:600]}
    return {"text": "收到：" + ask[-200:]}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _json(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/debug/seen":
            return self._json(200, SEEN)
        self._json(200, {"object": "list", "data": [{"id": "qwen3:14b", "object": "model"}, {"id": "gemma4:12b", "object": "model"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        SEEN.append(body)
        HEADERS.append(dict(self.headers))
        ask = " ".join(text_of(m["content"]) for m in body.get("messages", []) if m["role"] == "user")
        if "BADCALLS" in ask or "BADCALL" in ask and not (len(SEEN) > 1 and SEEN[-2]["messages"] == body["messages"]):
            return self._json(500, {"error": {"message": "error parsing tool call: raw='{\"path\":\"a\"}]', err=invalid character", "type": "api_error"}})
        if "LOADFAILS" in ask or "LOADFAIL" in ask and not (len(SEEN) > 1 and SEEN[-2]["messages"] == body["messages"]):
            return self._json(500, {"error": {"message": "llama-server process has terminated: exit status 0xc0000409", "type": "api_error"}})
        out = decide(body)
        usage = {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110}
        msg = {"role": "assistant", "content": out.get("text")}
        finish = "stop"
        if "call" in out:
            name, args, cid = out["call"]
            msg["tool_calls"] = [{"index": 0, "id": cid, "type": "function", "function": {"name": name, "arguments": args}}]
            finish = "tool_calls"
        if not body.get("stream"):
            if "GPUBUSY" in ask:
                return self._json(503, {"error": {"message": "顯卡忙：生圖使用中", "type": "gpu_busy"}})
            return self._json(200, {"id": "x", "object": "chat.completion", "created": 1, "model": body.get("model"),
                                    "choices": [{"index": 0, "message": msg, "finish_reason": finish}], "usage": usage})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()

        def send(line):
            self.wfile.write((line + "\n\n").encode())
            self.wfile.flush()

        def chunk(delta, fin=None, use=None):
            obj = {"id": "x", "object": "chat.completion.chunk", "created": 1, "model": body.get("model"),
                   "choices": [{"index": 0, "delta": delta, "finish_reason": fin}]}
            if use:
                obj["usage"] = use
            send("data: " + json.dumps(obj, ensure_ascii=False))

        try:
            if "GPUWAIT" in ask:
                for pos in (2, 1):
                    send(": omnis-gpu-wait " + json.dumps({"holder": "生圖", "position": pos}, ensure_ascii=False))
                    time.sleep(0.05)
            if "GPUBUSY" in ask:
                send("data: " + json.dumps({"error": {"message": "顯卡忙：生圖使用中", "type": "gpu_busy"}}, ensure_ascii=False))
                send("data: [DONE]")
                return
            if "call" in out:
                chunk({"role": "assistant", "tool_calls": msg["tool_calls"]})
            else:
                for i in range(0, len(msg["content"]), 12):
                    chunk({"role": "assistant", "content": msg["content"][i:i + 12]})
                    if "SLOW" in ask:
                        time.sleep(0.3)
            chunk({}, finish, usage)
            send("data: [DONE]")
        except (BrokenPipeError, ConnectionError):
            pass
        finally:
            self.close_connection = True


def start(port: int = 0) -> tuple[ThreadingHTTPServer, str]:
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}/v1"


if __name__ == "__main__":
    _, url = start(int(sys.argv[1]) if len(sys.argv) > 1 else 8799)
    print("假模型：", url, flush=True)
    threading.Event().wait()
