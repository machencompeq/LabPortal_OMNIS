/* 證照的應用內容（真實內容；還沒有成績與教材，所以只放官方網站與規劃） */
window.OMNIS_CONTENT = window.OMNIS_CONTENT || {};
window.OMNIS_CONTENT["LEARNING-07"] = {
  sections: [
    { kind: "records", label: "先放這兩張", hint: "考試日期、報名期限、費用以官網為準", items: [
      { title: "多益（TOEIC 聽力與閱讀）", date: "2026-12-24", path: ["多益"], status: "規劃中",
        summary: "職場英語能力測驗。聽力 100 題、閱讀 100 題，各 495 分，總分 990。", url: "https://www.toeic.com.tw/" },
      { title: "iPAS 產業人才能力鑑定", date: "2026-12-24", path: ["iPAS"], status: "規劃中",
        summary: "經濟部辦的能力鑑定，分很多項，例如 AI 應用規劃師、資訊安全工程師、巨量資料分析師。要考哪一項還沒決定。", url: "https://www.ipas.org.tw/" },
    ] },
    { kind: "links", label: "官方網站", items: [
      { label: "多益官方網站", url: "https://www.toeic.com.tw/", note: "報名、考試日期、成績查詢" },
      { label: "iPAS 官方網站", url: "https://www.ipas.org.tw/", note: "各鑑定項目的科目、簡章、考古題公告" },
    ] },
    { kind: "records", label: "進度", hint: "", items: [
      { title: "規劃寫好，等負責人決定", date: "2026-12-24", path: ["進行中"], status: "等決定",
        summary: "要放教材、題庫、模擬考成績、考期倒數。建議併進學習資料庫，多一種「證照」分類。還沒有設計稿，也還沒有程式。" },
    ] },
  ],
};
