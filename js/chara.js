// 旅の相棒キャラ（仮名：あなぽ）— オリジナルキャラのデモ用の絵
// 成長段階：Lv1〜2 芽 / Lv3〜4 双葉 / Lv5〜 花
// ※保存の仕組み（Store）は js/store.js

const Chara = (() => {
  const NAME = "あなぽ";
  const EXP_PER_LV = 30;
  // 地域限定の衣装（region：地域パックの id。その地域の穴場で撮るともらえる）
  const COSTUMES = {
    marine: { name: "マリン帽", note: "神戸限定・穴場で撮るともらえる", region: "kobe-sannomiya" },
    ajisai: { name: "あじさい帽子", note: "鎌倉限定・穴場で撮るともらえる", region: "kamakura-demo" }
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
          .map(([x, y, c]) => `<circle cx="${x}" cy="${y}" r="11" fill="${c}"/>`).join("")}</g>`
      : wearing === "marine"
      ? `<g><path d="M64 64 Q100 22 136 64 Z" fill="#fff" stroke="#24406b" stroke-width="3"/>
           <rect x="62" y="58" width="76" height="10" rx="5" fill="#24406b"/>
           <path d="M100 36 v12 M94 44 q6 6 12 0" stroke="#d9485f" stroke-width="2.5" fill="none" stroke-linecap="round"/></g>`
      : "";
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

  // ---------- 性格（絵は使わず、プログラムと文章で作る） ----------
  // likes：好きな場所（スポットの type、hidden＝穴場）。好きな場所で撮ると成長ボーナス
  const PERSONAS = {
    nonbiri: {
      name: "のんびり型", mark: "🍵", likes: ["temple", "nature"],
      desc: "静かな場所でゆっくり過ごすのが好き。お寺や自然の中で撮ると、よく育ちます。",
      greet: ["今日はゆっくり歩こうね。", "空いているお寺で、ひと休みしたいな。", "急がなくて大丈夫。のんびり行こう。"],
      shot: ["落ち着くね〜。", "いい景色。もう少しここにいたいな。", "静かでいい場所だね。"]
    },
    tanken: {
      name: "たんけん型", mark: "🔍", likes: ["nature", "hidden"],
      desc: "まだ知らない場所を見つけるのが好き。穴場や自然の中で撮ると、よく育ちます。",
      greet: ["今日はどんな穴場が見つかるかな？", "知らない道、行ってみようよ！", "地図にない発見をしよう！"],
      shot: ["新しい発見だ！", "ここ、穴場だね！", "次はどこへ行く？"]
    },
    gourmet: {
      name: "グルメ型", mark: "🍡", likes: ["street", "food"],
      desc: "おいしいものが大好き。グルメのお店や、通り・商店街で撮ると、よく育ちます。",
      greet: ["おなかすいたな〜。名物はなんだろう？", "食べ歩き、空いているうちに行こう！", "今日のおやつは何にする？"],
      shot: ["いいにおいがする！", "おいしそう！", "次はあまいものがいいな。"]
    }
  };
  const TYPE_NAMES = { shrine: "神社", temple: "お寺", street: "通り・商店街", nature: "自然", museum: "美術館・資料館", history: "史跡", food: "グルメのお店" };
  const persona = s => PERSONAS[s.persona] || null;
  // そのスポットが、性格の好きな場所か（好きな理由の言葉を返す。好きでなければnull）
  // typeOnly：場所の種類だけで判定（ホームの印・並び順用。穴場一覧で全部に印が付かないように）
  function liked(s, spot, typeOnly = false) {
    const p = persona(s);
    if (!p || !spot) return null;
    if (p.likes.includes(spot.type)) return TYPE_NAMES[spot.type];
    if (!typeOnly && p.likes.includes("hidden") && !spot.famous) return "穴場";
    return null;
  }
  // セリフは日付や回数で順番に変える（同じセリフが続かないように）
  const pick = (arr, n) => arr[((n % arr.length) + arr.length) % arr.length];

  // 撮影1回ぶんの経験値を計算して反映する
  // v：Fair.judge の結果（grow・spot・band・quiet・similar・notes）
  const BASE = 10, BONUS_HIDDEN = 10, BONUS_QUIET = 5, BONUS_LIKE = 5;
  const TWILIGHT_RATE = 0.25;   // 朝夕はボーナスの1/4だけ（通常10・ボーナス20なら12〜13）
  function addShot(state, v) {
    const result = { gained: 0, reasons: [], newCostume: null, levelUp: false };
    const before = lv(state);
    if (v.grow) {
      const s = v.spot;
      let bonus = 0;
      result.reasons.push(`「${s.name}」で撮影 +${BASE}`);
      if (!s.famous) { bonus += BONUS_HIDDEN; result.reasons.push(`穴場で撮影 +${BONUS_HIDDEN}`); }
      if (v.quiet) { bonus += BONUS_QUIET; result.reasons.push(`落ち着いた時間（平日・朝） +${BONUS_QUIET}`); }
      const like = liked(state, s);
      if (like) { bonus += BONUS_LIKE; result.reasons.push(`${persona(state).name}の好きな場所（${like}） +${BONUS_LIKE}`); }
      let g = BASE + bonus;
      if (v.band.key === "twilight" && bonus) {
        g = BASE + Math.round(bonus * TWILIGHT_RATE);
        result.reasons.push(`朝・夕方の時間帯のため、ボーナスは少しだけ（合計 +${g}）`);
      }
      if (v.similar) {
        g = Math.ceil(g / 2);
        result.reasons.push(`最近の写真とよく似ているため半分に（合計 +${g}）`);
      }
      state.exp += g;
      result.gained = g;
      // 限定衣装：その地域の穴場で、昼か朝夕に撮るともらえる（v.region＝撮影した地域パックの id）
      const limited = Object.keys(COSTUMES).find(k => COSTUMES[k].region === v.region && !state.costumes.includes(k));
      if (!s.famous && limited) {
        state.costumes.push(limited);
        result.newCostume = COSTUMES[limited];
      }
    }
    // 性格に合わせた一言（成長したときだけ）
    const p = persona(state);
    if (p && v.grow) result.line = pick(p.shot, state.photos);
    state.photos += 1;
    result.levelUp = lv(state) > before;
    Store.save();
    return result;
  }

  return { NAME, EXP_PER_LV, COSTUMES, PERSONAS, persona, liked, pick, lv, stage, svg, addShot };
})();
