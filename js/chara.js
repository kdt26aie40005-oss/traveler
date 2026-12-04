// 旅の相棒キャラ（仮名：あなぽ）— オリジナルキャラのデモ用の絵
// 成長段階：Lv1〜2 芽 / Lv3〜4 双葉 / Lv5〜 花
const Store = (() => {
  const KEY = "anaba-sanpo-demo";
  const DEF = { exp: 0, photos: 0, costumes: [], wearing: null, lastShot: {}, settings: { fontScale: 1, logo: true, chara: true } };
  let mem = null;
  function load() {
    if (mem) return mem;
    try { mem = Object.assign(structuredClone(DEF), JSON.parse(localStorage.getItem(KEY) || "{}")); }
    catch (e) { mem = structuredClone(DEF); }
    mem.settings = Object.assign({}, DEF.settings, mem.settings);
    return mem;
  }
  function save() { try { localStorage.setItem(KEY, JSON.stringify(mem)); } catch (e) { /* 保存できない環境では画面を閉じるまで保持 */ } }
  function reset() { mem = structuredClone(DEF); try { localStorage.removeItem(KEY); } catch (e) {} }
  return { load, save, reset };
})();

const Chara = (() => {
  const NAME = "あなぽ";
  const EXP_PER_LV = 30;
  const COSTUMES = {
    ajisai: { name: "あじさい帽子", note: "鎌倉限定・穴場で撮るともらえる" }
  };

  const lv = s => Math.floor(s.exp / EXP_PER_LV) + 1;
  const stage = s => (lv(s) >= 5 ? 3 : lv(s) >= 3 ? 2 : 1);

  function svg(state, opts = {}) {
    const st = stage(state);
    const happy = opts.mood !== "tired";
    const wearing = state.wearing;
    const top =
      st === 1 ? `<path d="M100 52 C100 38 100 30 100 24" stroke="#3f8f4a" stroke-width="5" fill="none" stroke-linecap="round"/>
                  <ellipse cx="112" cy="24" rx="14" ry="8" fill="#5cb85c" transform="rotate(-25 112 24)"/>`
    : st === 2 ? `<path d="M100 52 C100 38 100 30 100 22" stroke="#3f8f4a" stroke-width="5" fill="none" stroke-linecap="round"/>
                  <ellipse cx="114" cy="22" rx="16" ry="9" fill="#5cb85c" transform="rotate(-25 114 22)"/>
                  <ellipse cx="86" cy="22" rx="16" ry="9" fill="#6cc76c" transform="rotate(25 86 22)"/>`
    : `<path d="M100 52 C100 36 100 28 100 22" stroke="#3f8f4a" stroke-width="5" fill="none" stroke-linecap="round"/>
       <ellipse cx="116" cy="32" rx="14" ry="7" fill="#5cb85c" transform="rotate(-25 116 32)"/>
       <g fill="#ffb3c1">${[0, 72, 144, 216, 288].map(a => `<circle cx="${100 + 9 * Math.cos(a * Math.PI / 180)}" cy="${16 + 9 * Math.sin(a * Math.PI / 180)}" r="7"/>`).join("")}</g>
       <circle cx="100" cy="16" r="5" fill="#ffd166"/>`;
    const hat = wearing === "ajisai"
      ? `<g>${[[78, 58, "#8e9fe8"], [92, 50, "#a68be0"], [108, 50, "#7fb3e8"], [122, 58, "#b49be6"], [100, 60, "#9aa8f0"], [86, 64, "#c0a6ee"], [114, 64, "#8ec1ee"]]
          .map(([x, y, c]) => `<circle cx="${x}" cy="${y}" r="11" fill="${c}"/>`).join("")}</g>` : "";
    const mouth = happy
      ? `<path d="M88 128 Q100 140 112 128" stroke="#3b2f2f" stroke-width="4" fill="none" stroke-linecap="round"/>`
      : `<path d="M90 134 L110 134" stroke="#3b2f2f" stroke-width="4" stroke-linecap="round"/>`;
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 210" role="img" aria-label="${NAME}">
      <ellipse cx="100" cy="200" rx="52" ry="7" fill="rgba(0,0,0,.15)"/>
      <ellipse cx="78" cy="190" rx="16" ry="10" fill="#7fbf7a"/>
      <ellipse cx="122" cy="190" rx="16" ry="10" fill="#7fbf7a"/>
      <path d="M100 50 C150 50 172 92 170 132 C168 172 140 192 100 192 C60 192 32 172 30 132 C28 92 50 50 100 50Z" fill="#a8dca0" stroke="#5c9e58" stroke-width="4"/>
      ${top}${hat}
      <ellipse cx="80" cy="112" rx="9" ry="12" fill="#3b2f2f"/><circle cx="83" cy="107" r="3.5" fill="#fff"/>
      <ellipse cx="120" cy="112" rx="9" ry="12" fill="#3b2f2f"/><circle cx="123" cy="107" r="3.5" fill="#fff"/>
      <ellipse cx="64" cy="132" rx="10" ry="6" fill="#f4a6a6" opacity=".7"/>
      <ellipse cx="136" cy="132" rx="10" ry="6" fill="#f4a6a6" opacity=".7"/>
      ${mouth}
    </svg>`;
  }

  // 撮影1回ぶんの経験値を計算して反映する
  // nearSpot: 近くのスポット（なければnull）, lvl: そのスポットのいまの混雑
  function addShot(state, nearSpot, lvl) {
    const today = Crowd.ymd(new Date());
    const result = { gained: 0, reasons: [], newCostume: null, levelUp: false };
    const before = lv(state);
    if (nearSpot && state.lastShot[nearSpot.id] === today) {
      result.reasons.push(`「${nearSpot.name}」での成長は今日はもう済んでいます（1日1回まで）`);
    } else {
      let g = 10;
      result.reasons.push("撮影 +10");
      if (nearSpot && !nearSpot.famous) { g += 10; result.reasons.push("穴場で撮影 +10"); }
      if (nearSpot && lvl && lvl.key === "low") { g += 5; result.reasons.push("空いている時間 +5"); }
      if (!nearSpot) result.reasons.push("（位置情報がないか、スポットから離れているため基本の経験値のみ）");
      if (nearSpot) state.lastShot[nearSpot.id] = today;
      state.exp += g;
      result.gained = g;
      if (nearSpot && !nearSpot.famous && !state.costumes.includes("ajisai")) {
        state.costumes.push("ajisai");
        result.newCostume = COSTUMES.ajisai;
      }
    }
    state.photos += 1;
    result.levelUp = lv(state) > before;
    Store.save();
    return result;
  }

  return { NAME, EXP_PER_LV, COSTUMES, lv, stage, svg, addShot };
})();
