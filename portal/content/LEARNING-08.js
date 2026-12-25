/* 3D 建模的應用內容（真實內容） */
window.OMNIS_CONTENT = window.OMNIS_CONTENT || {};
window.OMNIS_CONTENT["LEARNING-08"] = {
  sections: [
    { kind: "records", label: "現在能做的", hint: "", items: [
      { title: "上傳照片做 3D 人像", date: "2026-12-25", path: ["寫實人像"], status: "上線",
        summary: "用手機或電腦選 20 張以上、繞著人拍的照片，或一支影片。顯卡主機排隊跑十二步，頁面上看得到做到哪裡；做完可以拖著轉 360 度、放大看臉、下載模型。同一個名稱會排成第 2 版、第 3 版。",
        url: "https://omnis.140-115-82-165.sslip.io/m3d/" },
      { title: "OMNIS 系統架構場景", date: "2026-12-23", path: ["OMNIS", "系統架構"], status: "已完成",
        summary: "用 Blender 算出來的沙盤：伺服器、資料庫、顯示卡、路由器、手機、雲，加上立體纜線。模型是腳本產生的，沒有 .blend 檔，改腳本就能重算。",
        url: "https://github.com/machencompeq/LabPortal_OMNIS/blob/main/工具/架構圖示.py" },
    ] },
    { kind: "records", label: "人像的三條路線", hint: "最後都進同一個 Blender 算圖和驗收", items: [
      { title: "相簿上傳：20 張以上，繞著人拍", date: "2026-12-25", path: ["寫實人像", "路線一"], status: "上線",
        summary: "直接從照片重建，每個角度都是拍到的。模擬的手機照片整輪跑通；真的手機照片還沒試。" },
      { title: "少數幾張：1 張，或 5 到 10 張", date: "2026-12-25", path: ["寫實人像", "路線二"], status: "開發中",
        summary: "沒拍到的角度由模型補，每一張真照片當成份量最重的一張拿去訓練。流程接好了，還缺補角度的生成工具。" },
      { title: "縫合：頭和全身分開做，在 Blender 接起來", date: "2026-12-25", path: ["寫實人像", "路線三"], status: "規劃中",
        summary: "做出來的是有骨架的網格。前兩條路線的外表綁在這副骨架上，就能換姿勢、換光。" },
    ] },
    { kind: "records", label: "接下來", hint: "", items: [
      { title: "臉要超細緻", date: "2026-12-25", path: ["進行中"], status: "開發中",
        summary: "頭用照片原本的解析度另外訓練一個模型，再接回身體。" },
      { title: "加場景", date: "2026-12-24", path: ["進行中"], status: "開發中",
        summary: "一句話加背景和道具：模型寫清單，程式算位置並檢查有沒有浮空、卡住、擋到鏡頭。用假模型測過，還沒接到頁面上。" },
      { title: "其他 3D 檔案也放進來", date: "2026-12-24", path: ["規劃"], status: "規劃中",
        summary: ".blend 原始檔，匯出的 glb、obj、fbx、stl，貼圖和腳本，跟著模型放在一起。" },
    ] },
  ],
};
