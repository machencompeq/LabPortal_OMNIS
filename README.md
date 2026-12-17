# LabPortal_OMNIS
全名：Operational Monitoring & Network Intelligence System

實驗室入口網站（Portal）。核心是一張「應用對帳表」：實驗室有哪些應用、分在哪一類、誰負責、入口在哪、彼此怎麼依賴、還缺哪些資料。

## 從這裡開始

| 要看什麼 | 打開 |
|---|---|
| 整個專案：應用進度、所有文件、待辦、要決定的事 | `docs/專案總覽.html` |
| 現在要做的介面（AI 和同學照這張做） | `照圖施工單.md` |
| 設計與成品並排比對 | `designs/omnis-ui/並排比對.html` |
| 所有介面設計 | `designs/omnis-ui/OMNIS介面前端設計.html` |
| 全部自動測試 | `python 工具/test_all.py` |

兩個 HTML 都是單一檔案，瀏覽器直接開。改了文件或 `apps.js` 之後，跑 `python 工具/專案總覽.py` 重新產生總覽。

## 檔案

| 檔案 | 用途 |
|---|---|
| `portal/apps.js` | **對帳表正本，唯一要維護的檔案。** 25 列應用、5 個分類、4 種狀態都定義在這裡。 |
| `portal/index.html` | Portal 介面。開啟時讀 `apps.js`，自動長出分類磚、側欄樹、麵包屑、計數、待補欄位、依賴關係。不用改它。 |
| `portal/logo.svg` | OMNIS 商標（環＋五個節點＋中心點：一個「O」，也是監控中樞連著各分類）。頁面內嵌同一份。 |
| `專案/<應用>/` | 每個應用一個資料夾，各自有 `docx/`。另有專案資料夾的放 `捷徑.md`；在 Portal 內開發的，程式與文件都放這裡。規則與對照表見 [專案/README.md](專案/README.md)。地端 LLM 在 `專案/LOCALLLM/`。 |
| `portal/content/<id>.js` | 各應用自己的內容：後端所在、後台與入口、下載、紀錄、對話視窗。結構與範例見 [docs/內容檔格式.md](docs/內容檔格式.md)。目前有 TOOL-01、TOOL-02、LEARNING-01、WEBAPP-04 四個範例檔（標了 sample）。 |

直接用瀏覽器打開 `portal/index.html` 就能看（檔案協定下「複製」按鈕可能被瀏覽器擋，用 `python -m http.server` 開 localhost 就正常）。

## 怎麼維護對帳表

只改 `portal/apps.js`，存檔後重新整理頁面。

- **新增應用**：在 `OMNIS_APPS` 陣列裡複製一段 `{ ... }`，改 `id`（分類－兩位數，往下編號、不重用）、`cat`、`name`，其餘欄位可以先留空。
- **補資料**：頁面右上「只看待補」或左欄「待補對帳」會列出還有欄位空白的列；點進明細會告訴你缺哪幾欄。`brief`（說明）、`owner`（負責人）、`url`（入口）三欄空白就算待補。
- **改狀態**：`status` 填 `運作中` / `開發中` / `規劃中` / `停用`。
- **標依賴**：`deps` 填其他應用的 `id`；明細抽屜會顯示「依賴」與「被誰用」兩個方向。
- **機密應用**：`confidential: true`，卡片與表格會出現紅色「機密．地端」標記（COMPEQ、麥味登已標）。
- **新增分類**：在 `OMNIS_CATEGORIES` 加一個 key，給 `label`、`desc`、`color`、`icon`、`parent`。`parent: null` 是第一層（首頁的圖示磚）。
- **再分一層**：新分類的 `parent` 填上層的 key（例：`{ parent: "TOOL", label: "語音", icon: "mic" }`），應用的 `cat` 填最底層那個 key。層數不限，麵包屑、側欄、計數會自動長出來。
- **圖示**：`icon` 可用 wrench、book、globe、factory、server、mic、map、chart、shield、layers、folder、cpu、bell、users。要新圖示就在 index.html 的 `ICONS` 加一筆 SVG path。
- **匯出**：頁面「複製 Markdown」會把目前篩選到的列複製成 Markdown 表格，可直接貼到筆記或訊息。
- **資料錯誤**：id 重複、分類不存在、依賴指到不存在的 id，頁面會跳提示並把細節印在瀏覽器主控台（F12）。

## 介面怎麼用

- 三層：首頁是分類圖示磚（第一層），點進去是該分類的應用（第二層），點應用進應用頁（第三層：基本資料、後端所在、後台與入口、下載、紀錄、對話）。網址會跟著變（`#/TOOL/TOOL-02`），瀏覽器上一頁可以回去。
- 紀錄區塊依 `path` 分組（聲鏈用月份、蒸餾筆記用學期／課程／週、旅遊用年／月），可搜尋；標了 `pack: true` 的區塊有「打包下載」：勾多筆、選要包的內容（原檔、合併 Markdown、圖片），瀏覽器直接產 zip。
- 旅遊紀錄填 `budget`、`spent` 會顯示預估／實際花費與差額；任何紀錄填 `images` 會顯示縮圖。
- 地端 LLM 頁有對話視窗：選專案後直接跟 VM 上的模型談，對話存在瀏覽器本機。VM 的 API 要允許 Portal 來源的跨來源請求（CORS）。
- 左上角三條線打開側欄（預設收合）：首頁、應用對帳表、分類樹、待補欄位。
- 分類頁可切「卡片／表格」；「應用對帳表」頁是全部應用的一張總表，可依狀態篩、只看待補、複製 Markdown。
- 按 `/` 直接跳到搜尋，搜尋結果會顯示所在分類；`Esc` 關閉明細或側欄。

## 設計代幣（之後做其他頁面請沿用）

| 代幣 | 值 | 用途 |
|---|---|---|
| 底色 | `#F7F8FA` | 淺灰 |
| 面 | `#FFFFFF` | 卡片、表格、頂欄 |
| 主文字 | `#1A222C` | 藍黑墨 |
| 次文字 | `#6B7580` | 說明、標籤 |
| 互動主色 | `#0E7C86` | 連結、焦點框 |
| 警示 | `#B4600F` | 待補、開發中 |
| 危險 | `#A83A3A` | 機密標記 |
| 正常 | `#1F7A5C` | 運作中 |
| 分類色 | TOOL `#B4600F`、LEARNING `#1F7A5C`、WEBAPP `#5B4BB5`、INDUSTRY `#A83A3A`、SYSTEM `#2F5F9E` | 只用在分類圖示與卡片上緣短線，10% 透明當圖示底色 |
| 字體 | IBM Plex Sans + Noto Sans TC，fallback Microsoft JhengHei | 數字開 `tnum` 對齊 |
| 圓角 | 6px（按鈕、輸入框）、12px（磚、卡片、表格） | |
| 動畫 | 180ms；`prefers-reduced-motion` 時 0ms | |

## 著作權

© 2026 Ming-An Chen. All rights reserved. 未經授權請勿複製、散布或改作。
