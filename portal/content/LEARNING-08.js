/* 3D 建模的應用內容（真實內容；還不能上傳，所以只放已經有的一筆與規劃） */
window.OMNIS_CONTENT = window.OMNIS_CONTENT || {};
window.OMNIS_CONTENT["LEARNING-08"] = {
  sections: [
    { kind: "records", label: "已經有的", hint: "目前放在 repo 裡，之後搬進這個應用", items: [
      { title: "OMNIS 系統架構場景", date: "2026-12-23", path: ["OMNIS", "系統架構"], status: "已完成",
        summary: "用 Blender 算出來的沙盤：伺服器、資料庫、顯示卡、路由器、手機、雲，加上立體纜線。模型是腳本產生的，沒有 .blend 檔，改腳本就能重算。",
        url: "https://github.com/machencompeq/LabPortal_OMNIS/blob/main/工具/架構圖示.py" },
    ] },
    { kind: "records", label: "打算放什麼", hint: "還沒做，等負責人回覆", items: [
      { title: "原始檔", date: "2026-12-24", path: ["規劃"], status: "規劃中",
        summary: "Blender 的 .blend 或其他建模軟體的工作檔。每改一次留一版，可以回到舊版。" },
      { title: "匯出的模型", date: "2026-12-24", path: ["規劃"], status: "規劃中",
        summary: "glb、obj、fbx、stl。glb 可以直接在網頁上轉動來看。" },
      { title: "貼圖、算好的圖、腳本", date: "2026-12-24", path: ["規劃"], status: "規劃中",
        summary: "跟著模型放在一起，不用另外找。每個模型自動有一張縮圖。" },
      { title: "寫實人像", date: "2026-12-24", path: ["規劃"], status: "規劃中",
        summary: "繞著人拍一圈影片，重建成特寫也像照片的 3D 人像，在 Blender 裡算圖。要先在顯卡主機實測跑不跑得動。" },
    ] },
    { kind: "records", label: "進度", hint: "", items: [
      { title: "規劃寫好，等負責人決定", date: "2026-12-24", path: ["進行中"], status: "等決定",
        summary: "層級是專案、模型、版本，不分學期。建議併進學習資料庫，多一種「3D 建模」分類。還沒有設計稿，也還沒有程式。" },
    ] },
  ],
};
