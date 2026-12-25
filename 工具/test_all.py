"""一次跑完所有自動測試，最後印一張表。

python 工具/test_all.py            全部
python 工具/test_all.py 排程 權限   只跑名稱含這些字的

標準函式庫的測試直接用目前的 Python。需要套件的測試，各自建一個虛擬環境，放在系統的快取資料夾，不放進 repo。
全部用假資料與假模型，不碰顯卡、不連正式站、不需要金鑰。
"""
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APPS = ROOT / "專案"
CACHE = Path(os.environ.get("OMNIS_TEST_CACHE") or Path.home() / ".cache" / "omnis-tests")

#        名稱                              資料夾                   指令                                          套件清單
SUITES = [
    ("排程：保留時段",                     "Scheduler",             ["unittest", "discover", "-s", "tests"],      None),
    ("排程：顯卡仲裁器",                   "LOCALLLM/host",         ["unittest", "test_gpu_gate"],                None),
    ("排程：借用顯卡",                     "ComputeQueue",          ["unittest", "discover", "-s", "tests"],      None),
    ("生圖服務",                           "LOCALLLM/imagegen",     ["unittest", "test_server"],                  None),
    ("Agent：主流程",                      "LOCALLLM/agent",        ["pytest", "-q", "tests/test_agent.py"],      "requirements.txt"),
    ("Agent：MCP、外掛、Skills",           "LOCALLLM/agent",        ["pytest", "-q", "tests/test_extensions.py"], "requirements.txt"),
    ("Agent：權限與登入",                  "LOCALLLM/agent",        ["pytest", "-q", "tests/test_permissions.py"], "requirements.txt"),
    ("Agent：資安",                        "LOCALLLM/agent",        ["pytest", "-q", "tests/test_security.py"],   "requirements.txt"),
    ("Agent：連網、工作階段",              "LOCALLLM/agent",        ["pytest", "-q", "tests/test_web.py"],        "requirements.txt"),
    ("Agent：模式、網站對話工具",          "LOCALLLM/agent",        ["pytest", "-q", "tests/test_modes.py"],      "requirements.txt"),
    ("EEClass 課程包",                     "EEClass/pack",          ["pytest", "-q", "tests"],                    "requirements.txt"),
    ("整合後台",                           "OmnisAdmin",            ["pytest", "tests"]      ,                    "requirements.txt"),
    ("VoxLink",                            "VoxLink",               ["pytest", "-q", "tests"],                    "requirements-server.txt"),
    ("3D 建模",                            "Modeling3D",            ["unittest", "discover", "-s", "tests"],      "host/requirements.txt"),
]


def python_for(folder: Path, reqs: str | None) -> str:
    if not reqs:
        return sys.executable
    env = CACHE / folder.relative_to(APPS).as_posix().replace("/", "-")
    exe = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    files = [folder / reqs] + [f for f in [folder / "requirements-dev.txt"] if f.exists()]
    stamp, want = env / "reqs.txt", "\n".join(f.read_text(encoding="utf-8") for f in files)
    if not exe.exists() or not stamp.exists() or stamp.read_text(encoding="utf-8") != want:
        print(f"  準備環境 {env.name}（第一次要幾分鐘）", flush=True)
        args = [a for f in files for a in ("-r", str(f))] + ["pytest", "httpx"]
        if shutil.which("uv"):
            subprocess.run(["uv", "venv", "-q", "--clear", "-p", "3.12", str(env)], check=True)
            subprocess.run(["uv", "pip", "install", "-q", "-p", str(exe), *args], check=True)
        else:
            subprocess.run([sys.executable, "-m", "venv", "--clear", str(env)], check=True)
            subprocess.run([str(exe), "-m", "pip", "install", "-q", *args], check=True)
        stamp.write_text(want, encoding="utf-8")
    return str(exe)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    words, rows = sys.argv[1:], []
    for name, folder, cmd, reqs in SUITES:
        if words and not any(w in name for w in words):
            continue
        print(f"▶ {name}", flush=True)
        began = time.monotonic()
        try:
            exe = python_for(APPS / folder, reqs)
            p = subprocess.run([exe, "-m", *cmd], cwd=APPS / folder, env={**os.environ, "PYTHONUTF8": "1"}, capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=900)
            text, ok = p.stdout + p.stderr, p.returncode == 0
        except (subprocess.SubprocessError, OSError) as e:
            text, ok = str(e), False
        count = re.search(r"Ran (\d+) tests?|(\d+) passed", text)
        rows.append((name, ok, (count[1] or count[2]) if count else "0", time.monotonic() - began))
        if not ok:
            print(text[-3000:])
    print()
    for name, ok, n, s in rows:
        print(f"{'通過' if ok else '失敗'}  {n:>4} 項  {s:5.0f} 秒  {name}")
    print(f"\n共 {sum(int(r[2]) for r in rows if r[1])} 項通過，{sum(not r[1] for r in rows)} 組失敗。")
    return 0 if rows and all(r[1] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
