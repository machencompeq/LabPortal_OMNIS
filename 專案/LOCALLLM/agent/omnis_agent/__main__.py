"""python -m omnis_agent serve｜member｜disable｜key｜keys｜revoke｜toolcheck｜bench｜webcheck"""
import argparse
import sys

from .config import Settings
from .keys import APPS, ROLES, KeyStore


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="omnis_agent", description="OMNIS Agent 服務")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("serve", help="啟動服務")
    c.add_argument("--host", default="127.0.0.1")
    c.add_argument("--port", type=int, default=8790)
    c = sub.add_parser("member", help="新增或修改白名單成員")
    c.add_argument("handle", help="成員代號，小寫英數，會出現在金鑰名稱裡")
    c.add_argument("name", help="顯示名稱")
    c.add_argument("--role", choices=list(ROLES), default="member")
    c = sub.add_parser("disable", help="停用成員，他的金鑰立刻失效")
    c.add_argument("handle")
    c = sub.add_parser("key", help="發金鑰，只會顯示這一次")
    c.add_argument("handle")
    c.add_argument("--app", choices=list(APPS), default="all")
    c.add_argument("--purpose", default="login", help="用途代號，例如 opencode-nb")
    c.add_argument("--level", default="", help="R0 到 R4，不填就用角色的上限")
    c.add_argument("--days", type=int, default=180)
    sub.add_parser("keys", help="列出所有金鑰（看不到祕密）")
    c = sub.add_parser("revoke", help="撤銷一把金鑰")
    c.add_argument("id")
    c = sub.add_parser("bench", help="跑 10 題基準，需要真的模型")
    c.add_argument("--label", required=True)
    c.add_argument("--model", default="auto")
    c.add_argument("--agent", default="ask")
    c.add_argument("--exam", default="", help="考卷名稱，不填就跟 agent 同名；連網的考卷是 web")
    c = sub.add_parser("toolcheck", help="檢查模型會不會好好用工具，換模型前先跑這個")
    c.add_argument("--model", action="append", default=[], help="可以寫很多次來比較；名稱後面加 -think 就開思考。不填就用自動規則的預設")
    c.add_argument("--times", type=int, default=5, help="每題問幾次")
    c = sub.add_parser("webcheck", help="檢查連網：搜得到、讀得到、內網連不到")
    c.add_argument("query", nargs="?", default="國立中央大學")
    a = p.parse_args()
    s = Settings()
    if a.cmd == "serve":
        import uvicorn
        from .server import create
        uvicorn.run(create(s), host=a.host, port=a.port, log_level="warning", access_log=False)
        return 0
    if a.cmd == "bench":
        from .bench import main as bench
        return bench(s, a.agent, a.model, a.label, a.exam)
    if a.cmd == "toolcheck":
        from .toolcheck import main as toolcheck
        return toolcheck(s, a.model, max(1, a.times))
    if a.cmd == "webcheck":
        import asyncio
        from .web import check
        return asyncio.run(check(s, a.query))
    k = KeyStore(s.data_dir / "keys.db")
    try:
        if a.cmd == "member":
            k.add_member(a.handle, a.name, a.role)
            print(f"已加入 {a.handle}（{a.name}，{a.role}）")
        elif a.cmd == "disable":
            k.disable_member(a.handle)
            print(f"已停用 {a.handle}")
        elif a.cmd == "key":
            print(k.issue(a.handle, a.app, a.purpose, a.level, a.days))
        elif a.cmd == "keys":
            for r in k.list_keys():
                print(r["id"], r["label"], r["level"], "已撤銷" if r["revoked"] else "")
        elif a.cmd == "revoke":
            print("已撤銷" if k.revoke(a.id) else "沒有這把金鑰")
    except ValueError as e:
        print(f"錯誤：{e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
