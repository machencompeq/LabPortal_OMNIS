/* 自動化排程與通知中樞（SYSTEM-05）：排程總表與保留時段 */
window.OMNIS_CONTENT = window.OMNIS_CONTENT || {};
(() => {
  const DOC = "https://github.com/machencompeq/LabPortal_OMNIS/blob/main/專案/Scheduler/";
  const job = (title, when, where, load, project, summary) =>
    ({ title, date: "2026-12-14", path: [where], when, load, project, summary });
  window.OMNIS_CONTENT["SYSTEM-05"] = {
    server: {
      host: "主機 DESKTOP-UM87FMH（Windows 工作排程器）＋ VM 140.115.82.165（crontab）",
      role: "所有專案的定時工作登記在同一張表；指定保留時段時其他資源全部讓路",
      url: "",
      notes: "保留時段寫在 專案/Scheduler/保留時段.json：主機馬上生效，VM 在 git push 後 30 分鐘內生效。",
    },
    sections: [
      { kind: "records", label: "保留時段", hint: "時段內只有主人照常用；其他專案（連主人自己的部署、備份）都等", items: [
        { title: "目前沒有保留時段", date: "2026-12-14", path: ["保留時段"],
          summary: "例：SDGS 每週二 13:20–15:10。時段內 Ollama 停、VoxLink 不轉錄、EEClass 同步延後。VM 的部署、備份與 EEClass 爬蟲還沒接上，要負責人同意。" },
      ] },
      { kind: "records", label: "定時工作", hint: "新增工作前先找空檔：同一時間最多一個重工作；03:00–05:30 是備份時段", items: [
        job("Start hcsi-web VM", "開機／登入", "主機", "常駐", "CardLearn", "正式站 VM，約 12 GB RAM。"),
        job("Ollama 地端 LLM", "登入", "主機", "常駐", "LOCALLLM", "只聽本機；保留時段自動停、結束自動開。"),
        job("VoxLink 轉錄", "登入", "主機", "常駐", "VoxLink", "向 VM 領工作，GPU 照規則用；保留時段讓路。"),
        job("CardLearn 備份複製到本機", "05:00", "主機", "重", "CardLearn", "從 VM 拉備份到主機磁碟。"),
        job("EEClass 同步到 Datacenter", "07:40、17:40", "主機", "輕", "EEClass", "平常幾秒；遇保留時段會等。"),
        job("EEClass 爬蟲", "07:00、11:00、17:00、22:00", "VM", "中", "EEClass", "eeclass 容器內排程。"),
        job("cardlearn/backup.sh", "03:30", "VM", "重", "CardLearn", "資料庫與錄音備份。"),
        job("cardlearn/sync-railway.sh", "04:10", "VM", "重", "CardLearn", "資料庫同步到 Railway 備援。"),
        job("cardlearn/deploy.sh", "每小時 :15", "VM", "輕", "CardLearn", "有更新時才重建。"),
        job("omnis git pull", "每 30 分", "VM", "輕", "OMNIS", "Portal 自動更新。"),
        job("stack/backup-github.sh", "每小時 :00", "VM", "輕", "共用", ""),
        job("stack/backup-npm.sh", "週日 03:00", "VM", "輕", "共用", ""),
        job("cardlearn/renew-cert.sh", "週一 04:40", "VM", "輕", "共用", "https 憑證更新。"),
        job("cardlearn/update-geoip.sh", "每月 3 日 05:10", "VM", "輕", "CardLearn", ""),
      ] },
      { kind: "links", label: "文件", items: [
        { label: "排程總表與保留時段", url: DOC + "docx/排程總表.md", note: "怎麼登記、怎麼指定保留時段" },
        { label: "保留時段檢查程式", url: DOC + "reservation.py", note: "各專案用它判斷要不要讓路" },
      ] },
    ],
  };
})();
