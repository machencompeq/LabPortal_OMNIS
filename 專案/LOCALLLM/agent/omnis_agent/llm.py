"""連模型的唯一出口，走 OpenAI 相容的 /v1，並看得懂顯卡仲裁器的排隊訊息。"""
import contextvars
import json

import httpx2
from langchain_openai import ChatOpenAI

from .config import Settings

# 目前這個任務收到排隊訊息時要通知誰
on_wait: contextvars.ContextVar = contextvars.ContextVar("on_wait", default=None)


class _Sniff(httpx2.AsyncByteStream):
    """OpenAI 套件會丟掉 SSE 註解行，所以在它之前先看一眼有沒有排隊心跳。"""

    def __init__(self, inner):
        self.inner, self.buf = inner, b""

    async def __aiter__(self):
        async for chunk in self.inner:
            self.buf += chunk
            *lines, self.buf = self.buf.split(b"\n")
            for line in lines:
                if line.startswith(b": omnis-gpu-wait"):
                    cb = on_wait.get()
                    try:
                        info = json.loads(line[len(b": omnis-gpu-wait"):])
                    except ValueError:
                        continue
                    if cb:
                        cb(info)
            yield chunk

    async def aclose(self):
        await self.inner.aclose()


class GateTransport(httpx2.AsyncHTTPTransport):
    async def handle_async_request(self, request):
        resp = await super().handle_async_request(request)
        if "text/event-stream" in resp.headers.get("content-type", ""):
            resp.stream = _Sniff(resp.stream)
        return resp


class LLM:
    def __init__(self, s: Settings):
        self.s = s
        headers = {"Host": s.host_header} if s.host_header else {}
        # 排隊最久 540 秒，讀取逾時要比它長；不走公司或學校的代理伺服器
        self.http = httpx2.AsyncClient(transport=GateTransport(), timeout=httpx2.Timeout(600, connect=15), headers=headers)

    def chat(self, model: str, reasoning: str):
        # max_retries=0：顯卡忙的時候重試只會讓隊伍更長
        return ChatOpenAI(model=model, base_url=self.s.base_url, api_key=self.s.api_key, http_async_client=self.http, http_socket_options=(),
                          max_retries=0, streaming=True, stream_usage=True, use_responses_api=False, temperature=0.2,
                          extra_body={"max_tokens": self.s.output_tokens} | ({"reasoning_effort": reasoning} if reasoning else {}))

    async def models(self) -> list[str]:
        r = await self.http.get(self.s.base_url + "/models", headers={"Authorization": f"Bearer {self.s.api_key}"}, timeout=10)
        r.raise_for_status()
        return [m["id"] for m in r.json().get("data", [])]
