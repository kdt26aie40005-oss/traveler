// 待ち時間ゲーム「おやつキャッチ」（機能7の一部・公開時は隠す）
// - 相棒を指で左右に動かして、落ちてくるおやつを受け止める。雨雲に当たるとハートが減る
// - 時間制限はなし（せかさない）。1回1〜2分で終わる
// - 経験値は増えない（成長は実際に旅先へ行ったときだけ）。最高得点だけスマホの中に保存
const Game = (() => {
  const LIVES = 3;
  const W_CHARA = 0.22;        // 相棒の幅（画面の幅に対する割合）
  const START_SPEED = 0.22;    // 落ちる速さ（画面の高さ／秒）
  const SPEED_UP = 0.006;      // 1点ごとに速くなる量
  const MAX_SPEED = 0.6;
  // 落ちてくる物（w：出やすさ）
  const ITEMS = [
    { e: "🍃", pt: 1, w: 5 },
    { e: "🍙", pt: 1, w: 3 },
    { e: "🌸", pt: 3, w: 1 },
    { e: "☁️", pt: 0, w: 2, bad: true }
  ];
  // 性格ごとの好物（受け止めると2点）
  const FAVORITE = { nonbiri: "🍵", tanken: "🧭", gourmet: "🍡" };
  const LINES = {
    start: ["おやつ、いっぱい受け止めるよ！", "落ちてくるのを、ぜんぶキャッチ！"],
    end: ["たのしかった〜！ またあそぼうね。", "おなかいっぱい！ ありがとう。", "いい運動になったね！"],
    best: ["新記録だ！ すごいね！"]
  };

  let el, cv, ctx, raf, last, st, imgs = {}, onExit, state;

  function svgImage(svg) {
    const img = new Image();
    // 大きさを書いておかないと、iPhoneで描けないことがある
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg.replace("<svg ", '<svg width="200" height="210" '));
    return img;
  }

  function open(appState, charaSvg, tiredSvg, exit) {
    state = appState; onExit = exit;
    if (!state.game) state.game = { best: 0 };
    imgs.happy = svgImage(charaSvg);
    imgs.tired = svgImage(tiredSvg);
    el = document.createElement("div");
    el.className = "game";
    el.setAttribute("role", "dialog");
    el.setAttribute("aria-label", "おやつキャッチ");
    document.body.appendChild(el);
    document.body.classList.add("noscroll");
    document.addEventListener("visibilitychange", onHide);
    showTitle();
  }

  function close() {
    stop();
    document.removeEventListener("visibilitychange", onHide);
    document.body.classList.remove("noscroll");
    el.remove();
    onExit && onExit();
  }

  const pick = a => a[Math.floor(Math.random() * a.length)];
  const fav = () => FAVORITE[state.persona];

  function showTitle(result) {
    stop();
    const best = state.game.best;
    const isBest = result && result.best;
    el.innerHTML = `<div class="game-panel">
      <h2>おやつキャッチ</h2>
      <img class="game-chara" src="${imgs.happy.src}" alt="">
      ${result ? `<p class="game-score">${result.score}点</p>
        <p class="buddy-say">「${pick(isBest ? LINES.best : LINES.end)}」</p>`
      : `<p class="buddy-say">「${pick(LINES.start)}」</p>
        <ul class="game-rule">
          <li>指で左右に動かして、落ちてくるおやつを受け止めよう</li>
          <li>🍃🍙 1点　🌸 3点${fav() ? `　${fav()} 好物で2点` : ""}</li>
          <li>☁️ 雨雲に当たると ❤ が減るよ（${LIVES}つ）</li>
        </ul>`}
      <p class="small">最高得点：${best}点</p>
      <p class="small">⚠ 歩きながら遊ばないでね。立ち止まっているときだけ。</p>
      <div class="actions">
        <button class="btn" id="game-start">${result ? "もう一回" : "はじめる"}</button>
        <button class="btn ghost" id="game-close">やめる</button>
      </div></div>`;
    el.querySelector("#game-start").addEventListener("click", start);
    el.querySelector("#game-close").addEventListener("click", close);
  }

  function start() {
    el.innerHTML = `<div class="game-bar"><span id="game-pt">0点</span><span id="game-life" aria-label="のこり"></span>
      <button class="btn small ghost" id="game-pause">いったん止める</button></div>
      <canvas class="game-cv"></canvas>`;
    cv = el.querySelector("canvas");
    ctx = cv.getContext("2d");
    resize();
    st = { x: 0.5, score: 0, lives: LIVES, items: [], spawn: 0, hurt: 0, paused: false, pops: [] };
    const move = e => {
      const r = cv.getBoundingClientRect();
      st.x = Math.min(1 - W_CHARA / 2, Math.max(W_CHARA / 2, (e.clientX - r.left) / r.width));
    };
    cv.addEventListener("pointerdown", move);
    cv.addEventListener("pointermove", move);
    el.querySelector("#game-pause").addEventListener("click", togglePause);
    window.addEventListener("resize", resize);
    window.addEventListener("keydown", onKey);
    updateBar();
    last = performance.now();
    raf = requestAnimationFrame(loop);
  }

  function stop() {
    cancelAnimationFrame(raf); raf = null;
    window.removeEventListener("resize", resize);
    window.removeEventListener("keydown", onKey);
  }

  function onKey(e) {
    if (e.key === "ArrowLeft") st.x = Math.max(W_CHARA / 2, st.x - 0.06);
    if (e.key === "ArrowRight") st.x = Math.min(1 - W_CHARA / 2, st.x + 0.06);
  }
  function onHide() { if (document.hidden && st && raf && !st.paused) togglePause(); }

  function togglePause() {
    st.paused = !st.paused;
    el.querySelector("#game-pause").textContent = st.paused ? "つづける" : "いったん止める";
    if (!st.paused) { last = performance.now(); raf = requestAnimationFrame(loop); }
  }

  function resize() {
    if (!cv) return;
    const r = cv.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
    cv.width = Math.round(r.width * dpr); cv.height = Math.round(r.height * dpr);
  }

  function choose() {
    const list = fav() ? [...ITEMS, { e: fav(), pt: 2, w: 2 }] : ITEMS;
    let r = Math.random() * list.reduce((a, x) => a + x.w, 0);
    return list.find(x => (r -= x.w) < 0) || list[0];
  }

  function updateBar() {
    el.querySelector("#game-pt").textContent = `${st.score}点`;
    const life = el.querySelector("#game-life");
    life.textContent = "❤".repeat(st.lives) + "♡".repeat(LIVES - st.lives);
    life.setAttribute("aria-label", `のこり${st.lives}`);
  }

  function loop(now) {
    if (st.paused) return;
    const dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    const W = cv.width, H = cv.height;
    const speed = Math.min(MAX_SPEED, START_SPEED + st.score * SPEED_UP);
    // 新しい物を落とす（速くなるほど間隔も短く）
    st.spawn -= dt;
    if (st.spawn <= 0) {
      st.items.push({ ...choose(), x: 0.08 + Math.random() * 0.84, y: -0.05, rot: Math.random() * 6 });
      st.spawn = Math.max(0.45, 1.1 - st.score * 0.012);
    }
    const cw = W * W_CHARA, ch = cw * 1.05;
    const cx = st.x * W, cy = H - ch * 0.55;
    for (const it of st.items) {
      it.y += speed * dt * (it.bad ? 0.85 : 1);
      const ix = it.x * W, iy = it.y * H;
      // 相棒の頭〜体のあたりに入ったら受け止めた
      if (!it.done && Math.abs(ix - cx) < cw * 0.45 && iy > cy - ch * 0.4 && iy < cy + ch * 0.2) {
        it.done = true;
        if (it.bad) {
          st.lives--; st.hurt = 0.8;
          navigator.vibrate?.(60);
        } else {
          st.score += it.pt;
          st.pops.push({ x: ix, y: iy, t: 0.7, text: `+${it.pt}` });
        }
        updateBar();
      }
    }
    st.items = st.items.filter(it => !it.done && it.y < 1.1);
    st.hurt = Math.max(0, st.hurt - dt);
    st.pops.forEach(p => { p.t -= dt; p.y -= 40 * dt * (window.devicePixelRatio || 1); });
    st.pops = st.pops.filter(p => p.t > 0);

    // 描く
    ctx.clearRect(0, 0, W, H);
    const size = W * 0.1;
    ctx.font = `${size}px system-ui, "Apple Color Emoji", "Segoe UI Emoji", sans-serif`;
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    for (const it of st.items) ctx.fillText(it.e, it.x * W, it.y * H);
    const img = st.hurt > 0 ? imgs.tired : imgs.happy;
    if (img.complete) ctx.drawImage(img, cx - cw / 2, cy - ch / 2, cw, ch);
    ctx.font = `bold ${size * 0.5}px system-ui, sans-serif`;
    ctx.fillStyle = "#2f6f4f";
    for (const p of st.pops) { ctx.globalAlpha = Math.min(1, p.t * 2); ctx.fillText(p.text, p.x, p.y); }
    ctx.globalAlpha = 1;

    if (st.lives <= 0) return end();
    raf = requestAnimationFrame(loop);
  }

  function end() {
    const best = st.score > state.game.best;
    if (best) state.game.best = st.score;
    Store.save();
    showTitle({ score: st.score, best });
  }

  return { open };
})();
