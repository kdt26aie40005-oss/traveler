// さんぽガチャ（機能9）：自分では選ばない場所との「偶然の出会い」
// - 通常のおすすめとは別枠。穴場を中心に、ときどき有名スポットや、興味のないジャンルも当たる
// - 抽選・履歴・お気に入りはすべてスマホの中だけ（AI・外部のサービスは使わない）
// - ガチャは無料（有料にしない）
const Gacha = (() => {
  const MODES = {
    omakase: { name: "おまかせ", desc: "どこが出るかはお楽しみ" },
    discover: { name: "新発見", desc: "いつもは選ばない種類の場所が出やすい" },
    near: { name: "近場", desc: "歩いて15分以内から" }
  };
  const MAX_MIN = { omakase: 40, discover: 40, near: 15 };   // 歩いて何分までを抽選に入れるか
  const W_FAMOUS = 0.6;       // 有名スポットの当たりやすさ（混雑を強めないよう低め。鎌倉で約4%、三宮で約8%）
  const W_RECENT = 0.15;      // 最近出た場所の当たりやすさ
  const RECENT_N = 8;         // 「最近」とみなす件数
  const STAY_H = 1;           // 閉まるまでこれ以上時間がある場所だけ
  const DAY = [7, 18];        // この時間帯だけ抽選する（夜は終日開いている場所でも出さない）
  const HIST_MAX = 30;        // 履歴に残す件数
  const BONUS_EXP = 15;       // 当たった場所でチェックインしたときの経験値

  // 種類ごとの「楽しみ方のヒント」（どの場所でも当てはまる言い方にする）
  const TIPS = {
    temple: [
      "山門や本堂の軒下に、彫刻や飾りがないか探してみよう。",
      "境内の木や花に名札があれば、名前を1つ覚えて帰ろう。",
      "ベンチがあれば5分だけ座って、聞こえる音を数えてみよう。",
      "御朱印をいただけるか、受付で聞いてみよう（ないお寺もあります）。"
    ],
    shrine: [
      "狛犬の表情を見比べてみよう。口が開いている・閉じているの違いがあるかも。",
      "鳥居や灯籠に彫られた、奉納された年を探してみよう。",
      "大きな木があれば見上げてみよう。どれくらい昔からあるのかな。",
      "手水の作法を調べてから、やってみよう。"
    ],
    museum: [
      "入る前に「これだけはじっくり見る」作品を1つ決めてみよう。",
      "ポストカードがあれば、旅の記念に1枚選んでみよう。",
      "休館日や開館時間は、行く前に公式の情報で確かめよう。"
    ],
    nature: [
      "景色の中に、知っている建物や山を探してみよう。",
      "相棒と一緒に、空と景色の写真を撮ってみよう。",
      "歩きやすい靴で。足元に気をつけて行こう。"
    ],
    history: [
      "案内板があれば読んでみよう。ここで何があったのか想像してみよう。",
      "昔の人がなぜこの場所を選んだのか、考えてみよう。",
      "お墓や史跡は静かに見学しよう。"
    ],
    street: [
      "空いている時間に、気になるお店を1軒だけ選んで入ってみよう。",
      "看板や建物のデザインで、気になったものを撮ってみよう。"
    ],
    food: [
      "名物を1つだけ選んで、ゆっくり味わってみよう。",
      "お店の創業の年や、昔の写真が飾られていないか探してみよう。",
      "行列ができていたら無理をせず、近くの穴場を先に回ろう。営業時間はお店の情報で確かめてね。"
    ]
  };
  const TYPE_LABEL = { temple: "お寺", shrine: "神社", museum: "美術館・資料館", nature: "景色・自然", history: "史跡", street: "通り・商店街", food: "グルメ" };

  function data(state) {
    if (!state.gacha) state.gacha = { hist: [], favs: [], today: null };
    return state.gacha;
  }

  // 抽選の候補と重み
  // ctx：{ spots, origin, hour, walkMin(a,b), likes（性格の好きな種類。なければ []） }
  function candidates(state, mode, ctx) {
    const g = data(state);
    if (ctx.hour < DAY[0] || ctx.hour >= DAY[1]) return [];
    const recent = new Set(g.hist.slice(0, RECENT_N).map(h => h.id));
    return ctx.spots.map(s => {
      const min = ctx.walkMin(ctx.origin, s);
      if (min > MAX_MIN[mode]) return null;
      if (ctx.hour < s.open[0] || ctx.hour > s.open[1] - STAY_H) return null;   // 閉まっている・もうすぐ閉まる
      let w = 1;
      if (s.famous) w *= W_FAMOUS;
      if (recent.has(s.id)) w *= W_RECENT;
      if (mode === "discover" && ctx.likes.length) w *= ctx.likes.includes(s.type) ? 0.3 : 1.6;
      if (mode === "near") w *= 1 + (MAX_MIN.near - min) / MAX_MIN.near;   // 近いほど少し出やすく
      return { s, min, w };
    }).filter(Boolean);
  }

  function draw(state, mode, ctx, rand = Math.random) {
    const list = candidates(state, mode, ctx);
    if (!list.length) return null;
    const total = list.reduce((a, x) => a + x.w, 0);
    let r = rand() * total;
    const hit = list.find(x => (r -= x.w) < 0) || list[list.length - 1];
    const g = data(state);
    g.hist.unshift({ id: hit.s.id, t: Date.now(), mode });
    g.hist = g.hist.slice(0, HIST_MAX);
    g.today = { ymd: Crowd.ymd(new Date()), id: hit.s.id, done: false };   // 今日のボーナスは最後に引いた場所だけ
    // スポットごとの楽しみ方（地域パックの tips）があれば、それを使う。なければ種類ごとの共通のヒント
    const tips = hit.s.tips && hit.s.tips.length ? hit.s.tips : TIPS[hit.s.type] || TIPS.nature;
    return { ...hit, tip: tips[Math.floor(rand() * tips.length)], pool: list.length };
  }

  // チェックインした場所が、今日ガチャで当たった場所なら経験値（1日1回）
  function bonus(state, spotId) {
    const t = data(state).today;
    if (!t || t.done || t.id !== spotId || t.ymd !== Crowd.ymd(new Date())) return 0;
    t.done = true;
    state.exp += BONUS_EXP;
    return BONUS_EXP;
  }

  function toggleFav(state, id) {
    const g = data(state);
    g.favs = g.favs.includes(id) ? g.favs.filter(x => x !== id) : [id, ...g.favs];
    return g.favs.includes(id);
  }
  const isFav = (state, id) => data(state).favs.includes(id);

  // 紹介文が取り込んだときの仮の文なら、表示しない
  const hasDesc = s => !!s.desc && !s.desc.includes("くわしい紹介はまだありません");

  return { MODES, TYPE_LABEL, BONUS_EXP, data, candidates, draw, bonus, toggleFav, isFav, hasDesc };
})();
