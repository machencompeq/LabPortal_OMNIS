# 專案：每個應用一個資料夾

`portal/apps.js` 對帳表裡的每個應用，在 `專案/` 底下都有一個資料夾（例如 `專案/LOCALLLM/`）。資料夾名稱用英文短名，應用 ID 寫在資料夾裡的文件。每個資料夾都有自己的 `docx/` 放文件。

## 規則

1. **應用在 Portal 外另開專案資料夾**（例如 SDGsCardGame、Kronos）：資料夾放 `捷徑.md`，寫明本機路徑、Git、正式環境。開發一律在原專案資料夾進行，不在這裡複製程式。
2. **應用直接在 Portal 裡開發**：資料夾就是它的專屬開發資料夾。入口是 `README.md`，文件放 `docx/`，程式與其他內容也都放在這個資料夾。
3. **新增應用**：先在 `apps.js` 加一列，再依 1 或 2 在 `專案/` 底下開資料夾。
4. **專案搬家或改成獨立 repo**：把 `README.md` 換成 `捷徑.md`（或反過來），並更新路徑。
5. **機密應用**（COMPEQ、麥味登）：資料只放地端，不進 git；資料夾只放說明。
6. **不要放進 `portal/`**：那是網站根目錄，VM 會直接對外提供裡面的檔案。
7. **用 GPU、LLM 或定時工作的應用**：一律照 [ComputeQueue/docx/GPU使用規則.md](ComputeQueue/docx/GPU使用規則.md)，定時工作先登記在 [Scheduler/docx/排程總表.md](Scheduler/docx/排程總表.md)。只有一張 GPU，各自亂排會互相擠爆。

進度、文件、待辦集中在 [docs/專案總覽.html](../docs/專案總覽.html)。新增或改文件後跑 `python 工具/專案總覽.py` 重新產生。

## 對照表

| ID | 應用 | 資料夾 | 類型 |
|---|---|---|---|
| TOOL-01 | 地端 LLM 模型 | [LOCALLLM](LOCALLLM/) | Portal 內開發 |
| TOOL-02 | VoxLink（聲鏈） | [VoxLink](VoxLink/) | Portal 內開發 |
| TOOL-03 | 課程知識鏈轉 SKILLS | [CourseSkills](CourseSkills/) | Portal 內開發 |
| TOOL-04 | 地端 OCR 與掃描件結構化提取器 | [OCR](OCR/) | Portal 內開發 |
| LEARNING-01 | NoteDistill（筆記蒸餾器） | [NoteDistill](NoteDistill/) | Portal 內開發 |
| LEARNING-02 | SKILLS / PLUGIN 包 | [SkillsPlugin](SkillsPlugin/)，內容在 `LOCALLLM/skills` 與 `skills-open` | Portal 內開發 |
| LEARNING-03 | 過去課程 SKILLS | [PastCourseSkills](PastCourseSkills/) | Portal 內開發 |
| LEARNING-04 | EEClass 課程包與行事曆 | [EEClass](EEClass/) | 捷徑 |
| LEARNING-05 | 計劃案 | [Proposals](Proposals/) | 捷徑 |
| LEARNING-06 | 學習資料庫（歷年課程） | [VoxLink](VoxLink/) | Portal 內開發 |
| LEARNING-07 | 證照（多益、iPAS） | [Certification](Certification/) | Portal 內開發 |
| LEARNING-08 | 3D 建模 | [Modeling3D](Modeling3D/)（程式；寫實人像的規劃在它的 `docx/寫實人像建模規劃.md`）；3D 資料怎麼存的規劃在 [VoxLink](VoxLink/) 的 `docx/學習資料庫規劃.md` | Portal 內開發 |
| WEBAPP-01 | SDGS | [SDGS](SDGS/) | 捷徑 |
| WEBAPP-02 | STATAI | [STATAI](STATAI/) | 捷徑 |
| WEBAPP-03 | 股市／期貨／比特幣 研究報告 | [MarketReport](MarketReport/) | 捷徑 |
| WEBAPP-04 | 旅遊 | [Travel](Travel/) | Portal 內開發 |
| WEBAPP-05 | 試衣間 | [FittingRoom](FittingRoom/) | Portal 內開發 |
| INDUSTRY-01 | COMPEQ | [COMPEQ](COMPEQ/) | Portal 內開發（機密） |
| INDUSTRY-02 | 麥味登 | [MaiWeiDeng](MaiWeiDeng/) | Portal 內開發（機密） |
| SYSTEM-01 | 監控分析 | [Monitoring](Monitoring/) | Portal 內開發 |
| SYSTEM-02 | 權限系統（RBAC） | [RBAC](RBAC/) | Portal 內開發 |
| SYSTEM-03 | 算力排程與任務佇列 | [ComputeQueue](ComputeQueue/) | Portal 內開發 |
| SYSTEM-04 | SKILLS / MCP 註冊市集 | [SkillMarket](SkillMarket/) | Portal 內開發 |
| SYSTEM-05 | 自動化排程與通知中樞 | [Scheduler](Scheduler/) | Portal 內開發 |
| SYSTEM-06 | 產學工作區隔離與稽核 | [IndustryIsolation](IndustryIsolation/) | Portal 內開發 |
| SYSTEM-07 | 微服務狀態與容器控制台 | [ContainerConsole](ContainerConsole/) | Portal 內開發 |
| SYSTEM-08 | OMNIS 整合後台 | [OmnisAdmin](OmnisAdmin/) | Portal 內開發 |
