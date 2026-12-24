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
      { title: "頁面設計草稿做好，等負責人看", date: "2026-12-24", path: ["進行中"], status: "等決定",
        summary: "總覽、單一模型、驗收並排三頁。層級是專案、模型、版本，不分學期。" },
      { title: "加場景的程式做好，還沒接真模型", date: "2026-12-24", path: ["進行中"], status: "開發中",
        summary: "一句話加背景和道具：模型寫清單，程式算位置並檢查有沒有浮空、卡住、擋到鏡頭。用假模型測過。" },
      { title: "寫實人像：流程試跑通過，等影片實測", date: "2026-12-24", path: ["進行中"], status: "等決定",
        summary: "用玩具資料確認訓練工具和 Blender 5.3 接得起來。真的人像要在顯卡主機用一段繞頭影片實測。" },
    ] },
  ],
};
