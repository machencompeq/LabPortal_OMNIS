# 網站對話工具服務（唯讀）

讓網站對話（`portal/chat.js`）的模型能查即時資料。只有三個工具，**全部唯讀**，沒有 shell、沒有讀寫本機檔案：

| 工具 | 在哪裡跑 | 做什麼 |
|---|---|---|
| `get_current_time` | 瀏覽器 | 回傳現在的日期時間（瀏覽器時鐘） |
| `web_search` | 本服務 `/tools/search` | `SEARXNG_URL` 有設就用 SearXNG；沒設時新聞走 Google News RSS，一般查詢走維基百科 |
| `fetch_url` | 本服務 `/tools/fetch` | 讀公開網頁或 JSON 的文字，上限 6000 字 |

流程：模型回 `tool_calls` → chat.js 呼叫 `/tools/*` → 結果以 `role: tool` 接回對話 → 最多 4 輪。只有 `portal/content/TOOL-01.js` 裡標 `tools: true` 的模型會帶工具。

## 安全
- 讀網頁只准 http/https 的 80/443；解析後只要有一個位址是內網、回送、鏈路本地、保留、CGNAT 或校內網段就拒絕；連線釘在檢查過的 IP；轉址每一跳重查。
- 限時 10 秒、1.5 MB、只收 HTML／文字／JSON／XML；全站每分鐘 40 次。
- 結果帶「不可信資料」標記，提示語要求模型不要照做網頁裡的指示。這只能降低風險，小模型仍可能被騙；工具沒有寫入能力，所以最壞是答錯。
- 搜尋字串會送到外部（Google News、維基百科或 SearXNG 的上游）。不要在網站對話貼機密。

## 測試與本機執行
```
python -m unittest discover -s 專案/LOCALLLM/tools -p "test_*.py"    # 離線，11 項
python 專案/LOCALLLM/tools/server.py                                   # 127.0.0.1:8791
```
## 部署（VM，尚未做）
1. `docker compose up -d --build`（在本資料夾；與 NPM 同網路 `proxy`）。
2. 把 `deploy/vm/tools-location.conf` 貼進 NPM omnis 網域，`__LLM_API_KEY__` 換成 `/v1/` 用的那把。
3. `agent/docker-compose.yml` 的 `omnis-search` 起來後，打開 `SEARXNG_URL`，一般搜尋才是全網搜尋。
## 還原
刪掉 `portal/content/TOOL-01.js` 裡的 `tools: {…}` 設定，網站對話就回到沒有工具；容器可 `docker compose down`。
