/* NoteDistill 筆記蒸餾器的應用內容（範例資料，換成真的後把 sample 刪掉） */
window.OMNIS_CONTENT = window.OMNIS_CONTENT || {};
window.OMNIS_CONTENT["LEARNING-01"] = {
  sample: true,
  server: { host: "VM-llm（與地端 LLM 共用）", role: "蒸餾排程", url: "http://vm-llm.lab.local:8100", notes: "逐字稿來自 TOOL-02 聲鏈，模型用 TOOL-01 地端 LLM" },
  sections: [
    { kind: "links", label: "後台與入口", items: [
      { label: "蒸餾佇列", url: "http://vm-llm.lab.local:8100/queue", note: "本週待蒸餾的逐字稿與進度" },
      { label: "筆記資料夾", url: "file://nas/notedistill", note: "依 學期/課程/週 存放" },
    ] },
    { kind: "records", label: "蒸餾筆記", hint: "學期 → 課程 → 週，一週一份；可勾多週打包", pack: true, items: [
      { title: "第 14 週：Transformer 與注意力", date: "2026-12-11", path: ["114-1", "機器學習", "第 14 週"], source: "逐字稿 2026-12-10", tags: ["Transformer"], url: "#", summary: "自注意力把序列中每個位置對其他位置的關聯算成權重；位置編碼補上順序資訊；多頭讓模型同時看不同關係。" },
      { title: "第 13 週：RNN 與 LSTM", date: "2026-12-04", path: ["114-1", "機器學習", "第 13 週"], source: "逐字稿 2026-12-03", tags: ["RNN", "LSTM"], url: "#", summary: "梯度消失是 RNN 記不住長距離的原因；LSTM 用三個閘門決定記什麼、忘什麼、輸出什麼。" },
      { title: "第 12 週：CNN 實作", date: "2026-11-27", path: ["114-1", "機器學習", "第 12 週"], source: "逐字稿 2026-11-26", tags: ["CNN"], url: "#", summary: "卷積核大小、步幅、padding 怎麼影響輸出尺寸；池化層的取捨。" },
      { title: "第 14 週：永續報告書架構", date: "2026-12-12", path: ["114-1", "永續發展", "第 14 週"], source: "逐字稿 2026-12-11", tags: ["SDGs", "ESG"], url: "#", summary: "GRI 與 SASB 的差別；台灣上市公司的揭露時程。" },
      { title: "第 13 週：碳盤查流程", date: "2026-12-05", path: ["114-1", "永續發展", "第 13 週"], source: "逐字稿 2026-12-04", tags: ["碳盤查"], url: "#", summary: "範疇一、二、三的界線與常見錯誤。" },
      { title: "第 16 週：期末總整理", date: "2026-06-20", path: ["113-2", "資料庫系統", "第 16 週"], source: "逐字稿 2026-06-19", tags: ["正規化", "索引"], url: "#", summary: "三個正規化步驟的判斷順序；什麼時候該加索引、什麼時候不該。" },
    ] },
  ],
};
