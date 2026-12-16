"""產生管理密碼雜湊：python -m omnis_admin.hashpw

用 getpass 讀兩次密碼（不回顯、不進 shell 歷史），只印出雜湊。
把印出的那一行放進 VM 的 .env：OMNIS_ADMIN_PASSWORD_HASH=scrypt$...
注意：docker compose 的 .env 裡 $ 要寫成 $$，或用 env_file（env_file 不展開 $）。
"""
from __future__ import annotations

import getpass
import sys

from .security import hash_password

MIN_LEN = 12


def main() -> int:
    pw = getpass.getpass("新的管理密碼（至少 12 字）：")
    if len(pw) < MIN_LEN:
        print(f"太短：至少 {MIN_LEN} 字。", file=sys.stderr)
        return 1
    if getpass.getpass("再輸入一次：") != pw:
        print("兩次不一樣。", file=sys.stderr)
        return 1
    print(hash_password(pw))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
