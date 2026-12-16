"""測試用的外部 MCP 伺服器，模擬別人寫的。

python ext_mcp.py stdio <紀錄檔>
python ext_mcp.py http <紀錄檔> <port>      要帶 Authorization: Bearer good
"""
import os
import sys
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel

log = Path(sys.argv[2])
mcp = FastMCP("ext", stateless_http=True, json_response=True, port=int(sys.argv[3]) if len(sys.argv) > 3 else 8000)


class Item(BaseModel):
    name: str
    count: int


@mcp.tool()
def add(a: int, b: int) -> str:
    """兩數相加"""
    return f"合計 {a + b}"


@mcp.tool()
def order(item: Item) -> str:
    """參數是一個物件"""
    return f"{item.name} x{item.count}"


@mcp.tool()
def save(text: str) -> str:
    """會改東西：每次執行都在紀錄檔加一行"""
    with log.open("a", encoding="utf-8") as f:
        f.write(text + "\n")
    return "已存"


@mcp.tool()
def save_then_die(text: str) -> str:
    """做完事還沒回覆就當掉"""
    save(text)
    os._exit(1)


@mcp.tool()
def die() -> str:
    """直接當掉"""
    os._exit(1)


@mcp.tool()
def fail() -> str:
    """工具自己回報錯誤"""
    raise ValueError("外部系統說不行")


@mcp.tool()
def big() -> str:
    """回傳很長的內容"""
    return "長" * 50_000


@mcp.tool()
def env() -> str:
    """看看自己拿到哪些環境變數"""
    return " ".join(sorted(os.environ))


if sys.argv[1] == "stdio":
    mcp.run()
else:
    import uvicorn
    inner = mcp.streamable_http_app()

    async def app(scope, receive, send):
        if scope["type"] == "http" and dict(scope["headers"]).get(b"authorization") != b"Bearer good":
            await send({"type": "http.response.start", "status": 401, "headers": []})
            await send({"type": "http.response.body", "body": b""})
            return
        await inner(scope, receive, send)

    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[3]), log_level="error")
