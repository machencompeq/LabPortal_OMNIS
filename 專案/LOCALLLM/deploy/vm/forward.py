"""把主機 Ollama 的反向 SSH 通道（VM 上的 unix socket）轉成 docker 網路上的 TCP，讓 NPM 容器連得到。

主機用 ssh -R /home/hcsi/llm-bridge/sock/ollama.sock:127.0.0.1:11434 把 Ollama 接到 VM 的 socket 檔；
這個容器在 proxy 網路上聽 0.0.0.0:11435（沒有對外 port，只有同網路的容器連得到），轉到那個 socket。
API key 由 NPM 檢查。不需要改 VM 的 sshd 或防火牆。
"""
import os
import socket
import threading

LISTEN = ("0.0.0.0", int(os.environ.get("BRIDGE_PORT", "11435")))
SOCK = os.environ.get("TUNNEL_SOCK", "/sock/ollama.sock")


def pipe(src, dst):
    try:
        while data := src.recv(65536):
            dst.sendall(data)
    except OSError:
        pass
    finally:
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            s.close()


def handle(client):
    upstream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        upstream.settimeout(10)
        upstream.connect(SOCK)
        upstream.settimeout(None)
    except OSError:
        upstream.close()
        client.close()   # 主機通道沒連上（主機關機或通道斷線）：NPM 會回 502
        return
    threading.Thread(target=pipe, args=(client, upstream), daemon=True).start()
    threading.Thread(target=pipe, args=(upstream, client), daemon=True).start()


srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(LISTEN)
srv.listen(64)
print(f"forward {LISTEN} -> unix:{SOCK}", flush=True)
while True:
    conn, _ = srv.accept()
    threading.Thread(target=handle, args=(conn,), daemon=True).start()
