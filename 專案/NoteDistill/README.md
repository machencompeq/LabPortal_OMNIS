# NoteDistill（筆記蒸餾器）（LEARNING-01）

把逐字稿提煉成高純度的核心知識。

本應用直接在 LabPortal_OMNIS 內開發，程式、文件、設計都放在這個資料夾。
之後若改到獨立專案資料夾，把這份 README 換成 `捷徑.md`，並寫明新位置。

## 文件
- `docx/知識蒸餾規劃.md`：功能、流程、資料格式、工作單
- 介面設計：`designs/omnis-ui/OMNIS介面前端設計.html` 的「知識蒸餾」

## 狀態
- 對帳表：`portal/apps.js` 的 `LEARNING-01`
- 目前：規劃與介面設計完成，等審

## 輸入來源

VoxLink 只是其中一個來源。每個來源都轉成同一種「蒸餾輸入」再進佇列，蒸餾流程不認來源：

| 欄位 | 說明 |
|---|---|
| `source_type` | `voxlink`、`ocr`（TOOL-04 講義／板書掃描）、`upload`（自己上傳的 PDF、投影片、Markdown 筆記）……之後可再加 |
| `source_id`、`version` | 來源端的編號與版本；版本變了就重新蒸餾，舊筆記留為舊版 |
| `owner_id` | 誰的資料；不同人的來源不混在一份筆記 |
| `path` | `學期 / 課程 / 第 N 週`；同一週的多個來源合成一份筆記 |
| `content` | Markdown 全文；有時間戳或頁碼的話一起帶，筆記可以回指 |

撤回：來源端刪除或關掉蒸餾時送撤回，筆記裡那個來源的內容要拿掉；整份筆記只剩它時就隱藏。

### VoxLink 逐字稿
- 只接 VoxLink 一部分產出：已定稿、已確認課程的登入帳號錄音，且使用者沒關掉「送去蒸餾」（預設開）。不接音檔、partial 文字、訪客錄音。
- 由 NoteDistill 拉：`GET /api/v1/handoff/notedistill?since=` 定期拉取，再逐筆取回定稿 Markdown 與時間戳。規則見 [VoxLink 架構規劃：交給 NoteDistill](../VoxLink/docx/架構規劃.md#交給-notedistilllearning-01的輸出)。

### 其他來源
- TOOL-04 OCR、手動上傳的格式與串接方式，等那兩個應用開始規劃時再補。
