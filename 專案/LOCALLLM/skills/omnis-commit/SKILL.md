---
name: omnis-commit
description: 要 commit 或整理改動時使用。依實驗室規則檢查改動、寫繁體中文 commit 訊息。
---
1. 看 `git status` 與 `git diff`，只處理自己改的檔案。別人也可能同時在改這個 repo。
2. 檢查有沒有混進不該提交的東西：`.env`、金鑰、`_private/`、個人資料、本機路徑、log。
3. 訊息格式：`類型(應用): 做了什麼`。類型用 feat、fix、docs、chore。內文寫為什麼改、怎麼驗證的。
4. 先把要提交的檔案清單和訊息給使用者看，同意後才 commit。不要 push。
