/* 旅遊的應用內容：各次旅遊規劃依 年／月 收納，點一筆開那次的手冊或紀錄
   （url 目前是佔位，手冊上線後換成真網址；換好後把 sample 刪掉） */
window.OMNIS_CONTENT = window.OMNIS_CONTENT || {};
window.OMNIS_CONTENT["WEBAPP-04"] = {
  sample: true,
  sections: [
    { kind: "records", label: "旅遊規劃", hint: "年 → 月，一次旅行一張卡；點開看行程手冊", items: [
      { title: "小琉球＋東港 6 天", date: "2027-01-29", path: ["2027", "1 月"], days: "6 天", place: "屏東東港、小琉球", tags: ["離島", "機車環島"], url: "#", summary: "3D 互動手冊：真實地形地圖、沿路線排程、潮汐提醒、交通船時刻。",
        budget: 18000, spent: null },
      { title: "（範例）台南兩日", date: "2026-10-10", path: ["2026", "10 月"], days: "2 天", place: "台南", tags: ["美食"], url: "#", summary: "範例資料，示範同一年多次旅行怎麼排。",
        budget: 6000, spent: 6850 },
      { title: "（範例）日本東京 5 天", date: "2026-04-03", path: ["2026", "4 月"], days: "5 天", place: "東京", tags: ["海外", "賞櫻"], url: "#", summary: "範例資料。",
        budget: 45000, spent: 41200 },
    ] },
  ],
};
