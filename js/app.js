// 穴場さんぽ デモ — 画面の動き
(async () => {
  let R = null;   // 使っている地域パック（起動時にスマホの中から読み込む）
  let state = await Store.load();
  const $ = (sel, el = document) => el.querySelector(sel);
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // ---------- 機能のON/OFF ----------
  // 公開版にするときは true にする（devOnly の機能＝公開時は隠す機能が、画面から消える）
  const RELEASE = false;
  // 機能を増やしたら、ここに足す（設定画面に自動で並ぶ）
  const FEATURES = [
    { key: "chara", name: "キャラと撮影", note: "旅の相棒と一緒に写真を撮って育てる。OFFにするとカメラのタブが消えます" },
    { key: "gacha", name: "さんぽガチャ", note: "自分では選ばない場所を、ガチャで1つ提案。OFFにするとホームのガチャが消えます" },
    { key: "walk", name: "歩いた距離と旅の記録", note: "撮影・チェックインした場所から、歩いた距離や行ったスポットを記録。OFFにすると「きろく」のタブが消えます" },
    { key: "survey", name: "混雑アンケート", note: "スポットの近くで「いまの混み具合」を教えてもらい、混雑予測をよくするために使います。送るかどうかは選べます" },
    { key: "predict", name: "混雑予測（試作）", note: "学習したデータと、時間帯・曜日・季節・天気予報から、スポットの詳細に混み具合の予測を出す。後の版で使う予定の試作です", devOnly: true },
    { key: "game", name: "待ち時間ゲーム", note: "相棒と遊べる「おやつキャッチ」。キャラと撮影がONのときだけ使えます。経験値は増えません" },
    { key: "prep", name: "持ち物チェックリスト", note: "旅の日数・季節・メンバー・天気予報から持ち物を出し、詰めた物にチェック。OFFにすると「準備」のタブが消えます" }
  ].filter(f => !(RELEASE && f.devOnly));
  const on = key => FEATURES.some(f => f.key === key) && state.settings.features[key] !== false;

  // アプリの軸の言葉（仮）
  const CATCH = "定番の混雑を避けて、まだ知らない場所へ。";

  // ---------- 共通の計算 ----------
  function distM(a, b) {
    const r = 6371000, t = Math.PI / 180;
    const dLat = (b.lat - a.lat) * t, dLng = (b.lng - a.lng) * t;
    const x = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * t) * Math.cos(b.lat * t) * Math.sin(dLng / 2) ** 2;
    return 2 * r * Math.asin(Math.sqrt(x));
  }
  // 道のりは直線の約1.3倍、分速80mで計算（目安）
  const walkMin = (a, b) => Math.max(1, Math.round(distM(a, b) * 1.3 / 80));

  let origin = null;   // 距離を測る起点（最初は地域パックの基準の駅）
  let viewHour = RELEASE ? new Date().getHours() + new Date().getMinutes() / 60 : clampHour(new Date().getHours() + new Date().getMinutes() / 60);
  function clampHour(h) { return Math.min(17, Math.max(8, Math.floor(h))) + 0.5; }
  const today = () => { const d = new Date(); d.setHours(0, 0, 0, 0); return d; };

  // 有名スポットの代わりになる穴場（その時間に開いていて、徒歩20分以内。性格の好きな種類→近い順）
  function alternatives(spot, hour, n = 2) {
    return R.spots
      .filter(s => !s.famous && s.id !== spot.id && Crowd.isOpen(s, hour))
      .map(s => ({ s, min: walkMin(spot, s) }))
      .filter(x => x.min <= 20)
      .sort((a, b) => (!!Chara.liked(state, b.s, true) - !!Chara.liked(state, a.s, true)) || a.min - b.min)
      .slice(0, n);
  }
  const likeMark = s => Chara.liked(state, s, true) ? ` <span class="like" title="${esc(Chara.persona(state).name)}の好きな場所">${Chara.persona(state).mark}</span>` : "";

  // ---------- タブ ----------
  let current = "home";
  function showTab(name) {
    current = name;
    settleSurvey();   // 撮影後のカードで快適度を聞いている途中なら、快適度なしで確定する
    document.querySelectorAll(".tab").forEach(t => t.classList.toggle("active", t.id === "tab-" + name));
    document.querySelectorAll(".tabbar button").forEach(b => b.setAttribute("aria-current", b.dataset.tab === name ? "page" : "false"));
    if (name === "home") renderHome();
    if (name === "map") renderMap();
    if (name === "camera") renderCamera();
    if (name === "settings") renderSettings();
    if (name === "trips") renderTrips();
    if (name === "prep") renderPrep();
    if (name !== "camera") stopCamera();
    window.scrollTo(0, 0);
  }
  document.querySelectorAll(".tabbar button").forEach(b => b.addEventListener("click", () => showTab(b.dataset.tab)));

  // ---------- ホーム ----------
  function renderHome() {
    const d = today();
    const h = Math.floor(viewHour);
    const famous = R.spots.filter(s => s.famous);
    const hidden = R.spots.filter(s => !s.famous && Crowd.isOpen(s, viewHour))
      .map(s => ({ s, min: walkMin(origin, s) }))
      .filter(x => x.min <= 30)
      .sort((a, b) => (!!Chara.liked(state, b.s, true) - !!Chara.liked(state, a.s, true)) || a.min - b.min)
      .slice(0, 6);
    const hours = [];
    for (let i = 8; i <= 17; i++) hours.push(`<option value="${i + 0.5}" ${h === i ? "selected" : ""}>${i}時台</option>`);
    const quiet = Crowd.quietTime(d, viewHour);

    $("#tab-home").innerHTML = `
      <div class="hero">
        <p class="catch">${esc(CATCH)}</p>
        <p class="sub">${esc(R.name)}・${d.getMonth() + 1}月${d.getDate()}日（${"日月火水木金土"[d.getDay()]}）<br>
          <span class="fresh">地域パックのデータの時点：${Packs.dateJa(R.updated)}</span></p>
        ${RELEASE ? "" : `<label class="hour-pick">見る時間（デモ用） <select id="hour">${hours.join("")}</select></label>`}
      </div>
      <p class="demo-note" role="note">デモ版：人気度・混みやすい傾向・営業時間などは仮の値です。</p>
      ${packUpdate ? `<p class="pack-note" role="note">「${esc(R.name)}」の地域パックに新しい版があります。設定の「地域パック」から更新できます。</p>` : ""}
      ${Packs.isOld(R) ? `<p class="pack-note" role="note">地域パックのデータが古くなっています（${Packs.dateJa(R.updated)}時点）。営業時間などが変わっている可能性があります。</p>` : ""}
      <p class="time-hint ${quiet ? "quiet" : "busy"}">${quiet
        ? `<span aria-hidden="true">🍃</span> ${h}時台は、比較的落ち着きやすい時間帯です（${Crowd.isDayOff(d) ? "朝の時間" : "平日"}）。`
        : `<span aria-hidden="true">👥</span> 土日・祝日の${h}時台は、有名スポットが混みやすい時間帯です。穴場がおすすめ。`}</p>

      ${on("gacha") ? `<section class="gacha-entry" aria-labelledby="gacha-h">
        <h2 id="gacha-h">さんぽガチャ <small>自分では選ばない場所へ</small></h2>
        <div class="gacha-modes">
          ${Object.entries(Gacha.MODES).map(([k, m]) => `<button class="gacha-mode" data-gacha="${k}"><b>${esc(m.name)}</b><span>${esc(m.desc)}</span></button>`).join("")}
        </div>
      </section>` : ""}

      <h2>有名スポットと、代わりの穴場</h2>
      <ul class="cards">
        ${famous.map(s => {
          const alt = alternatives(s, viewHour, 1)[0];
          const busy = Crowd.busyTime(s, d, viewHour);
          return `<li class="card">
            <button class="card-main" data-spot="${s.id}">
              <span class="name">${esc(s.name)}<br><span class="small">${esc(Crowd.trendShort(s))}</span></span>
              ${busy ? `<span class="tag tag-busy">混みやすい時間帯</span>` : ""}
            </button>
            ${alt ? `<button class="alt" data-spot="${alt.s.id}">
              <span class="arrow" aria-hidden="true">→</span> 代わりに <b>${esc(alt.s.name)}</b>${likeMark(alt.s)}
              <span class="walk">徒歩${alt.min}分</span></button>` : ""}
          </li>`;
        }).join("")}
      </ul>

      <h2>歩いて行ける穴場 <small>（${esc(origin.name)}から・${h}時台に開いている所）</small></h2>
      <ul class="cards">
        ${hidden.map(x => `<li class="card"><button class="card-main" data-spot="${x.s.id}">
          <span class="name">${esc(x.s.name)}${likeMark(x.s)}</span>
          <span class="walk">徒歩${x.min}分</span></button></li>`).join("")}
      </ul>
      <button class="btn ghost" id="use-gps">現在地からの距離にする</button>

      ${on("chara") ? `<h2>旅の相棒</h2>
      <div class="buddy" role="button" tabindex="0" id="buddy">
        <div class="buddy-pic">${Chara.svg(state)}</div>
        <div><b>${Chara.NAME}</b>（仮）${personaTag()} Lv.${Chara.lv(state)}<br>
        ${Chara.persona(state) ? `<span class="buddy-say">「${esc(Chara.pick(Chara.persona(state).greet, d.getDate()))}」</span><br>` : ""}
        <span class="small">穴場や、平日・朝の落ち着いた時間に撮ると、よく育ちます。</span>
        <div class="bar" aria-label="次のレベルまで"><i style="width:${(state.exp % Chara.EXP_PER_LV) / Chara.EXP_PER_LV * 100}%"></i></div></div>
      </div>
      ${on("game") ? `<button class="btn ghost" id="play-game">${Chara.NAME}とあそぶ（おやつキャッチ）</button>` : ""}` : ""}
    `;
    $("#hour")?.addEventListener("change", e => { viewHour = parseFloat(e.target.value); renderHome(); });
    $("#use-gps").addEventListener("click", useGps);
    $("#buddy")?.addEventListener("click", () => showTab("camera"));
    $("#play-game")?.addEventListener("click", () => Game.open(state, Chara.svg(state), Chara.svg(state, { mood: "tired" }), renderHome));
    $("#tab-home").querySelectorAll("[data-gacha]").forEach(b => b.addEventListener("click", () => openGacha(b.dataset.gacha)));
    // 初めて開いたときは、性格を決める質問を出す（スキップしたら出さない）
    if (on("chara") && !state.flags.personaAsked) openPersona();
    $("#tab-home").querySelectorAll("[data-spot]").forEach(b => b.addEventListener("click", () => openSpot(b.dataset.spot)));
  }

  function useGps() {
    if (!navigator.geolocation) return toast("この端末では位置情報が使えません");
    navigator.geolocation.getCurrentPosition(p => {
      const here = { lat: p.coords.latitude, lng: p.coords.longitude };
      noteFix({ ...here, acc: p.coords.accuracy });   // アンケートを上に出すかの判定にだけ使う（メモリの中だけ）
      if (distM(here, R.base) > 15000) {
        toast(`${R.name}から離れているため、${R.base.name}からの距離で表示します`);
        return;
      }
      origin = { name: "現在地", ...here, isGps: true };
      renderHome();
    }, () => toast("位置情報が許可されませんでした。距離は駅からの目安で表示します"), { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 });
  }

  // ---------- スポットの詳細 ----------
  function openSpot(id) {
    const s = R.spots.find(x => x.id === id);
    const alts = alternatives(s, viewHour, 3);
    const trend = Crowd.trend(s);
    const gq = encodeURIComponent(`${s.name} ${R.name}`);
    settleSurvey();   // 前のスポットで快適度を聞いている途中なら、快適度なしで確定する
    // 近くにいると分かっているときは、アンケートを画面の上の方に出す（答えやすくする）
    const svTop = on("survey") && surveyNear(s);
    $("#sheet-body").innerHTML = `
      <h2 class="sheet-title">${esc(s.name)} ${s.famous ? '<span class="tag">有名</span>' : '<span class="tag tag-hidden">穴場</span>'}</h2>
      ${svTop ? `<section class="survey" id="survey"></section>` : ""}
      <p>${esc(s.desc)}</p>
      <p class="small">営業・参拝の目安：${fmtH(s.open[0])}〜${fmtH(s.open[1])}${s.hoursGuess ? "（未確認・公式の情報で確かめてください）" : ""}／${esc(origin.name)}から徒歩${walkMin(origin, s)}分
      ${s.facilities.length ? `<br>設備：${s.facilities.map(esc).join("・")}` : ""}</p>

      ${trend.length ? `<h3>混みやすい傾向</h3>
        <ul class="trend">${trend.map(t => `<li>${esc(t)}</li>`).join("")}</ul>
        <p class="small">一般的な傾向で、確実ではありません。お祭りやイベントの日は、ふだんより混むことがあります。正確な今の混雑は、Googleマップで確かめてください。</p>` : ""}

      ${on("survey") && !svTop ? `<section class="survey" id="survey"></section>` : ""}
      ${on("predict") ? `<section class="pred" id="pred"></section>` : ""}

      ${alts.length ? `<h3>歩いて行ける穴場</h3><ul class="cards">${alts.map(a => `<li class="card"><button class="card-main" data-spot="${a.s.id}">
        <span class="name">${esc(a.s.name)}${likeMark(a.s)}</span><span class="walk">徒歩${a.min}分</span></button></li>`).join("")}</ul>` : ""}

      <div class="actions">
        ${on("walk") ? `<button class="btn" id="checkin">ここに来た（チェックイン）</button>` : ""}
        <button class="btn" id="show-on-map">地図で見る</button>
        <a class="btn ghost" target="_blank" rel="noopener" href="https://www.google.com/maps/search/?api=1&query=${gq}">Googleマップで今の混雑を見る</a>
        <a class="btn ghost" target="_blank" rel="noopener" href="https://www.google.com/maps/dir/?api=1&destination=${s.lat},${s.lng}&travelmode=transit">バスで行く（Googleマップ）</a>
        <button class="btn ghost small" id="report">情報が違う</button>
      </div>`;
    openSheet();
    $("#sheet-body").querySelectorAll("[data-spot]").forEach(b => b.addEventListener("click", () => openSpot(b.dataset.spot)));
    $("#show-on-map").addEventListener("click", () => { closeSheet(); showTab("map"); focusSpot = s.id; renderMap(); });
    $("#report").addEventListener("click", () => openReport(s));
    $("#checkin")?.addEventListener("click", () => checkin(s));
    if (on("predict")) renderPredict(s, 0);
    if (on("survey")) renderSurvey(s);
  }

  // ---------- 混雑アンケート ----------
  // アンケート専用の「最後に取れた本物の現在地」（メモリの中だけ。保存も送信もしない。state.lastFix とは別）
  // 10分以内・誤差100m以下で、スポットから150m以内なら、詳細画面の上にアンケートを出す（撮影後のカードも同じ条件）
  const NEAR_M = 150, ACC_LIMIT = 100;   // スポットの近くとみなす距離（スポットに r がなければ）・許す誤差。変えない
  const SURVEY_FIX_MIN = 10, SURVEY_FIX_ACC = ACC_LIMIT;
  let surveyFix = null;
  // 開発用の試験モード（RELEASE=false の開発版だけ。メモリの中だけで持ち、読み込み直すとOFFに戻る）
  // 本物の位置の代わりに「近く・遠い・誤差が大きい・ブラウザで拒否・取れない」を選んで、アンケートの画面の動きを確かめる。
  // 距離・誤差の判定は本物と同じ処理を通る（制限を外すのではなく、試す位置を選ぶ）。
  // 試験の回答は state.survey.test にだけ入れ、本物の記録・送信待ち・60分の間隔・撮影後のカードには一切使わない
  // 使えるのは「RELEASE が false」かつ「パソコンの中で開いている（localhost など）」ときだけ。
  // 公開サイト（github.io）は RELEASE が false のままでも、ここで止まる
  let testGeo = "";
  const DEV_HOST = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);
  const testAllowed = () => !RELEASE && DEV_HOST;
  const testOn = () => testAllowed() && !!testGeo;   // 使う直前にも毎回、条件を確かめる
  const TEST_GEO = { near: "スポットの近く（約30m）", far: "スポットから遠い（約1.1km）", inaccurate: "誤差が大きい（約250m）", browser: "ブラウザで拒否されている", unavailable: "位置が取れない" };
  function testFix(s) {
    if (testGeo === "near") return { lat: s.lat + 0.0003, lng: s.lng, acc: 15 };
    if (testGeo === "far") return { lat: s.lat + 0.01, lng: s.lng, acc: 15 };
    if (testGeo === "inaccurate") return { lat: s.lat, lng: s.lng, acc: 250 };
    return geoErr(testGeo);
  }
  const noteFix = f => { if (f && !f.error && f.acc != null) surveyFix = { lat: f.lat, lng: f.lng, acc: f.acc, t: Date.now() }; };
  // デモ用の撮影場所・時刻を選んでいる間は、アンケートを出さない・記録しない・送らない（現地にいない回答が混ざらないように）
  const demoOn = () => !!(demoSpot || demoTime);
  function surveyNear(s) {
    const f = surveyFix;
    return !!f && !demoOn() && Date.now() - f.t <= SURVEY_FIX_MIN * 60000 && f.acc <= SURVEY_FIX_ACC && distM(f, s) <= (s.r || 150);
  }
  // 快適度を聞いている途中の回答を「快適度なし」で確定して、送る（画面を閉じた・タブを変えたとき）
  function settleSurvey() {
    if (!Survey.closeOpen(state)) return;
    Store.save();
    Survey.flush(state).then(n => { if (n) Store.save(); });
  }
  const lvMarks = v => `<span class="sv-n" aria-hidden="true">${"●".repeat(v)}${"○".repeat(5 - v)}</span>`;

  const testBanner = () => testOn() ? `<p class="test-banner" role="note">🧪 試験モード（${esc(TEST_GEO[testGeo])}）：回答は試験用の記録にだけ保存し、送信しません</p>` : "";

  // el：アンケートを出す場所（詳細画面の #survey、撮影後の #cam-survey）
  // problem：答えられなかった理由（geoProblem の戻り値）。お知らせではなく、アンケート欄の中に残す
  function renderSurvey(s, done, el = $("#survey"), problem = null) {
    if (!el) return;
    const card = el.id === "cam-survey";
    if (demoOn()) {
      el.innerHTML = card ? "" : `<h3>いまの混み具合</h3>
        <p class="small">デモ用の撮影場所・時刻を選んでいる間は、混雑アンケートはお休みです（カメラの画面の「デモ用」で「実際の現在地を使う」「今の時刻」に戻すと答えられます）。</p>`;
      return;
    }
    const wait = testOn() ? 0 : Survey.waitMin(state, s.id);   // 試験モードは、本物の回答の間隔に関係しない
    if (done) {
      el.innerHTML = `<h3>${card ? `${esc(s.name)}の混み具合` : "いまの混み具合"}</h3>${testBanner()}
        ${on("chara") ? `<div class="buddy small-buddy"><div class="buddy-pic">${Chara.svg(state)}</div>
          <span class="buddy-say">「${esc(Survey.thanks(Survey.data(state).list.length))}」</span></div>` : `<p>ありがとうございました。</p>`}
        <p class="small">${esc(done)}</p>`;
      return;
    }
    el.innerHTML = `<h3>${card ? `${esc(s.name)}の、いまの混み具合は？` : "いまの混み具合を教えてください"}</h3>${testBanner()}
      ${problem ? `<div class="survey-why" role="alert"><p>${esc(problem.text)}</p>${problem.html || ""}</div>` : ""}
      ${wait ? `<p class="small">このスポットには少し前に答えてもらいました。あと${wait}分ほどたつと、また答えられます。</p>`
      : `<p class="small">${card ? "1回押すだけです。答えなくてもかまいません。" : `スポットの近く（${s.r || NEAR_M}m以内）にいるときだけ答えられます。`}答えは、混雑の情報をよくするために使います。</p>
        <div class="survey-btns">${Survey.LEVELS.map(l => `<button class="btn ghost survey-btn" data-lv="${l.v}">${lvMarks(l.v)}${esc(l.label)}</button>`).join("")}</div>`}`;
    el.querySelectorAll("[data-lv]").forEach(b => b.addEventListener("click", () => answerSurvey(s, +b.dataset.lv, el)));
  }

  // アンケートで初めて位置情報を使う前の説明（詳細画面は置き換えず、アンケート欄の中に出す）
  // 戻り値：true＝使う（設定をONにする）／false＝今はやめておく（このアンケートだけ中止。設定は変えない）
  function askSurveyGeo(el) {
    return new Promise(res => {
      el.innerHTML = `<h3>混雑アンケートで、位置情報を使います</h3>
        <p>回答が本当にその場所からのものかを確かめるため、<b>混み具合のボタンを押したときに1回だけ</b>、スポットの近く（${NEAR_M}m以内）にいるかを調べます。</p>
        <ul class="small">
          <li>現在地は送りません。近くにいるかの確認は、このスマホの中だけで行います。</li>
          <li>「今はやめておく」を選ぶと、このアンケートだけを中止します。撮影やチェックインなど、ほかの機能の設定は変わりません。</li>
        </ul>
        <p class="small">このあと、スマホから「位置情報の利用を許可しますか？」と聞かれたら「許可」を選んでください。</p>
        <div class="actions">
          <button class="btn" id="sv-geo-yes">位置情報を使う</button>
          <button class="btn ghost" id="sv-geo-no">今はやめておく</button>
        </div>`;
      el.querySelector("#sv-geo-yes").addEventListener("click", () => res(true));
      el.querySelector("#sv-geo-no").addEventListener("click", () => res(false));
    });
  }

  // 初めて答えるときだけ、送るかどうかを聞く（答えは設定から変えられる）
  function askSurveySend(s, level, el) {
    el.innerHTML = `<h3>回答を送ってもいいですか？</h3>
      <p>送ってもらった回答は、みんなの混雑の情報をよくするために使います。</p>
      <ul class="small">
        <li>送るのは：地域・スポット・日時・混み具合・過ごしやすさ（答えたときだけ）・天気予報・アプリの予測・アプリの版</li>
        <li><b>現在地・名前など、あなたを特定する情報は送りません。</b>近くにいるかの確認は、スマホの中だけで行います。</li>
        <li>送らない場合も、回答はスマホの中に記録されます。設定からいつでも変えられます。</li>
      </ul>
      <div class="actions">
        <button class="btn" id="sv-yes">送って協力する</button>
        <button class="btn ghost" id="sv-no">送らずにスマホにだけ保存</button>
      </div>`;
    const go = send => { Survey.data(state).send = send; Store.save(); answerSurvey(s, level, el); };
    el.querySelector("#sv-yes").addEventListener("click", () => go(true));
    el.querySelector("#sv-no").addEventListener("click", () => go(false));
  }

  async function answerSurvey(s, level, el = $("#survey")) {
    if (demoOn()) return renderSurvey(s, null, el);
    const test = testOn();
    // 試験モードは、送信の確認・位置情報の説明・60分の間隔を飛ばす（何も送らず、本物の記録にも入れないため）
    if (!test) {
      if (Survey.waitMin(state, s.id)) return renderSurvey(s, null, el);
      if (Survey.data(state).send === null) return askSurveySend(s, level, el);
      if (state.settings.useGeo == null) {
        // 「今はやめておく」：このアンケートだけ中止。設定（撮影・チェックインの位置情報）は変えない
        if (!(await askSurveyGeo(el))) return renderSurvey(s, null, el, { text: "アンケートを中止しました。撮影やチェックインの位置情報の設定は変わっていません。" });
        state.settings.useGeo = true; Store.save();
      }
    }
    // 近くにいるか：試験モードは選んだ試験用の位置、本物は現在地（近くと確かめたばかりなら取り直さない）
    // どちらも同じ checkNear を通るので、距離（150m）と誤差（100m）の制限は同じように効く
    const c = test ? await checkNear(s, "survey", testFix(s))
      : surveyNear(s) ? { fix: surveyFix } : await checkNear(s, "survey");
    if (!c.fix || demoOn()) return renderSurvey(s, null, el, c.fix ? null : geoProblem(c, s));   // 理由をアンケート欄に残す
    const now = new Date();
    const h = now.getHours();
    const wx = navigator.onLine && !test ? await Predict.weather(R, now) : null;
    const w = wx?.[h];
    const p = R.model ? Predict.estimate(R.model, s, now, h + 0.5, w || {}) : null;
    // 混み具合を押した時点で記録する（このあと快適度の画面を閉じても、この回答は残る）
    const ans = {
      region: R.id, spot: s.id, t: now.getTime(), level,
      weather: w?.rain ? "雨" : "", temp: w?.temp != null ? Math.round(w.temp * 10) / 10 : "",
      pred: p ? p.level.key : "", version: APP_VERSION
    };
    const a = test ? Survey.recordTest(state, ans) : Survey.record(state, ans);
    Store.save();
    if (!el.isConnected) {   // 現在地を調べている間に、アンケートの画面が閉じられていたとき
      settleSurvey();
      return toast(test ? "試験用の記録に保存しました（送信しません）" : "混み具合を記録しました。ありがとうございます");
    }
    askComfort(s, a, el);
  }

  // 快適度（任意）：押すか「答えずに終わる」で確定。どちらでも混み具合の回答はもう記録してある
  function askComfort(s, a, el) {
    const lv = Survey.LEVELS.find(l => l.v === a.level);
    el.innerHTML = `<h3>過ごしやすさも教えてください（任意）</h3>${a.test ? testBanner() : ""}
      <p class="small">混み具合「${esc(lv.label)}」を記録しました。よければ、いまの過ごしやすさも1つ選んでください。答えなくてもかまいません。</p>
      <div class="survey-btns">${Survey.COMFORT.map(c => `<button class="btn ghost survey-btn" data-cf="${c.v}">${lvMarks(c.v)}${esc(c.label)}</button>`).join("")}</div>
      <div class="actions"><button class="btn ghost small" id="sv-skip">答えずに終わる</button></div>`;
    const key = { spot: a.spot, t: a.t };
    el.querySelectorAll("[data-cf]").forEach(b => b.addEventListener("click", () => finishSurvey(s, key, +b.dataset.cf, el, a.test)));
    el.querySelector("#sv-skip").addEventListener("click", () => finishSurvey(s, key, null, el, a.test));
  }

  async function finishSurvey(s, key, comfort, el, test = false) {
    Survey.setComfort(state, key, comfort);
    Store.save();
    if (test) return renderSurvey(s, "試験モードのため、試験用の記録にだけ保存しました（送信していません）。", el);
    const sv = Survey.data(state);
    let msg = "スマホにだけ保存しました（送信はOFFです。設定から変えられます）。";
    if (sv.send) {
      if (!Survey.configured()) msg = "デモ版のため、送信先が未設定です（スマホにだけ保存しました）。";
      else msg = (await Survey.flush(state)) ? "送信しました。" : "電波が戻ったら、まとめて送ります。";
      Store.save();
    }
    renderSurvey(s, msg, el);
  }

  // ---------- 混雑予測（試作・公開時は隠す） ----------
  const PRED_DAYS = 7;   // 何日先まで選べるか（天気予報がある範囲）
  async function renderPredict(s, dayIdx) {
    const el = $("#pred");
    if (!el) return;
    const model = R.model;
    if (!model) {
      el.innerHTML = `<h3>混雑予測（試作）</h3><p class="small">この地域には、学習した混雑データがまだありません。</p>`;
      return;
    }
    const date = today(); date.setDate(date.getDate() + dayIdx);
    el.innerHTML = `<h3>混雑予測（試作）</h3><p class="small">天気予報を確かめています…</p>`;
    const wx = navigator.onLine ? await Predict.weather(R, date) : null;
    if (!el.isConnected) return;   // 待っている間に別の画面に移ったとき
    const h = Math.floor(viewHour);
    const now = Predict.estimate(model, s, date, viewHour, wx?.[h] || {});
    const hrs = Predict.hourly(model, s, date, wx || {});
    const days = Array.from({ length: PRED_DAYS }, (_, i) => { const d = today(); d.setDate(d.getDate() + i); return d; });
    const md = d => `${d.getMonth() + 1}/${d.getDate()}（${"日月火水木金土"[d.getDay()]}）`;
    const ev = model.eval;
    el.innerHTML = `<h3>混雑予測（試作）</h3>
      ${model.sample ? `<p class="pred-warn" role="note">⚠ 見本（作り物）のデータで学習した試作です。実際の混雑とは関係ありません。</p>` : ""}
      <label class="small">日付 <select id="pred-day">${days.map((d, i) => `<option value="${i}" ${i === dayIdx ? "selected" : ""}>${md(d)}</option>`).join("")}</select></label>
      ${now ? `<div class="pred-now lv-${now.level.key}">
          <span>${md(date)} ${h}時台</span>
          <b><span aria-hidden="true">${now.level.marks}</span> ${now.level.label}</b></div>
        ${now.reasons.length ? `<ul class="pred-why">${now.reasons.map(r => `<li>${esc(r)}</li>`).join("")}</ul>` : ""}
        <p class="small">${esc(now.confText)}</p>`
      : `<p class="small">${h}時台の予測はありません（学習した時間帯の外、または閉まっている時間です）。</p>`}
      ${hrs.length ? `<ul class="pred-hours">${hrs.map(x => `<li${x.hour === h ? ' class="cur"' : ""}><span class="h">${x.hour}時</span>
          <span class="bar-wrap"><span class="pbar lv-${x.level.key}" style="width:${Math.round(8 + x.y * 92)}%"></span></span>
          <span class="hl"><span aria-hidden="true">${x.level.marks}</span> ${x.level.label}</span></li>`).join("")}</ul>` : ""}
      <p class="small">${wx ? `天気予報（${esc(Prep.credit.replace("天気予報：", ""))}）：${wx[h] ? `${h}時台 降水確率${wx[h].prob ?? "－"}%・${Math.round(wx[h].temp)}℃` : "あり"}`
        : "天気予報を取得できなかったため、天気の影響は入れていません（電波がない場合など）。"}<br>
        学習データ：${esc(model.dataFrom)}〜${esc(model.dataTo)}の${model.rows}件${ev ? `／当たり具合のテストで3段階が${Math.round(ev.acc * 100)}%一致` : ""}<br>
        予測は確実ではありません。お祭りやイベントの日は外れます。</p>`;
    $("#pred-day").addEventListener("change", e => renderPredict(s, +e.target.value));
  }
  const fmtH = h => h >= 24 ? "終日" : `${Math.floor(h)}:${String(Math.round((h % 1) * 60)).padStart(2, "0")}`;

  function openSheet() { $("#sheet").hidden = false; $("#sheet .sheet-inner").scrollTop = 0; document.body.classList.add("noscroll"); }
  function closeSheet() { $("#sheet").hidden = true; document.body.classList.remove("noscroll"); settleSurvey(); }
  $("#sheet .sheet-close").addEventListener("click", closeSheet);
  $("#sheet").addEventListener("click", e => { if (e.target.id === "sheet") closeSheet(); });

  // ---------- さんぽガチャ（機能9） ----------
  const reduceMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
  // デモ版はホームの「見る時間」で抽選（公開版は今の時刻）
  const gachaHour = () => RELEASE ? new Date().getHours() + new Date().getMinutes() / 60 : viewHour;

  function openGacha(mode) {
    const p = Chara.persona(state);
    const ctx = { spots: R.spots, origin, hour: gachaHour(), walkMin, likes: p ? p.likes.filter(t => t !== "hidden") : [] };
    const hit = Gacha.draw(state, mode, ctx);
    Store.save();
    if (!hit) {
      $("#sheet-body").innerHTML = `<h2 class="sheet-title">さんぽガチャ</h2>
        <p>${Math.floor(ctx.hour)}時台に開いている場所が、${esc(origin.name)}の近くに見つかりませんでした。</p>
        <p class="small">ガチャは7時〜18時に、閉まる直前でない場所から出ます。${mode === "near" ? "「おまかせ」なら、少し遠くまで探せます。" : "明るい時間にもう一度どうぞ。"}</p>`;
      return openSheet();
    }
    $("#sheet-body").innerHTML = `<div class="gacha-roll" aria-live="polite">
        <div class="capsule" aria-hidden="true"><span></span></div>
        <p>${esc(Gacha.MODES[mode].name)}で抽選中…</p></div>`;
    openSheet();
    setTimeout(() => showGachaResult(hit, mode), reduceMotion() ? 0 : 1300);
  }

  function gachaSay(hit, mode) {
    if (hit.s.famous) return "人気の場所だね。混んでいたら、近くの穴場にしようね。";
    if (Chara.liked(state, hit.s, true)) return "ここ、好きな感じ！ 行ってみたいな。";
    if (mode === "discover") return "いつもと違う場所も、きっと楽しいよ！";
    return "どんな場所かな？ 楽しみ！";
  }

  function showGachaResult(hit, mode) {
    const s = hit.s;
    const alts = s.famous ? alternatives(s, gachaHour(), 2) : [];
    const fav = Gacha.isFav(state, s.id);
    $("#sheet-body").innerHTML = `
      <p class="gacha-label">さんぽガチャ（${esc(Gacha.MODES[mode].name)}）の結果</p>
      <div class="gacha-result">
        <p class="gacha-type">${esc(Gacha.TYPE_LABEL[s.type] || "スポット")} ${s.famous ? '<span class="tag">有名</span>' : '<span class="tag tag-hidden">穴場</span>'}</p>
        <h2 class="gacha-name">${esc(s.name)}</h2>
        <p class="walk">${esc(origin.name)}から徒歩${hit.min}分（目安）</p>
      </div>
      ${Gacha.hasDesc(s) ? `<p>${esc(s.desc)}</p>` : ""}
      <div class="gacha-tip"><b>楽しみ方のヒント</b><br>${esc(hit.tip)}</div>
      ${on("chara") ? `<div class="buddy small-buddy"><div class="buddy-pic">${Chara.svg(state)}</div>
        <div><span class="buddy-say">「${esc(gachaSay(hit, mode))}」</span>
        ${on("walk") ? `<br><span class="small">今日ここでチェックインすると、${Chara.NAME}の経験値+${Gacha.BONUS_EXP}</span>` : ""}</div></div>` : ""}
      ${s.famous ? `<div class="notes" role="note"><p>人気の場所です。${esc(Crowd.trendShort(s))}。朝早い時間や平日は、比較的落ち着いていることが多いです（目安）。</p></div>
        ${alts.length ? `<h3>近くの穴場</h3><ul class="cards">${alts.map(a => `<li class="card"><button class="card-main" data-spot="${a.s.id}">
          <span class="name">${esc(a.s.name)}</span><span class="walk">徒歩${a.min}分</span></button></li>`).join("")}</ul>` : ""}` : ""}
      ${s.hoursGuess ? `<p class="small">営業・参拝の時間は未確認です。行く前に公式の情報で確かめてください。</p>` : ""}
      <div class="actions">
        <button class="btn" data-spot="${s.id}">くわしく見る</button>
        <button class="btn ghost" id="g-map">地図で見る</button>
        <button class="btn ghost" id="g-fav" aria-pressed="${fav}">${fav ? "★ お気に入り済み" : "☆ お気に入りに追加"}</button>
        <button class="btn ghost" id="g-again">もう一回引く</button>
      </div>
      <p class="small">候補${hit.pool}か所から抽選しました。夜や閉まる直前の場所は出ません。</p>
      ${gachaHistory()}`;
    $("#sheet .sheet-inner").scrollTop = 0;
    $("#sheet-body").querySelectorAll("[data-spot]").forEach(b => b.addEventListener("click", () => openSpot(b.dataset.spot)));
    $("#g-map").addEventListener("click", () => { closeSheet(); focusSpot = s.id; showTab("map"); });
    $("#g-fav").addEventListener("click", () => { Gacha.toggleFav(state, s.id); Store.save(); showGachaResult(hit, mode); });
    $("#g-again").addEventListener("click", () => openGacha(mode));
  }

  // これまでに出た場所（お気に入りを先に）
  function gachaHistory() {
    const g = Gacha.data(state);
    const seen = new Set();
    const ids = [...g.favs, ...g.hist.map(h => h.id)]
      .filter(id => !seen.has(id) && seen.add(id) && R.spots.some(s => s.id === id)).slice(0, 10);
    if (ids.length < 2) return "";
    return `<h3>これまでに出た場所</h3><ul class="cards">${ids.map(id => {
      const s = R.spots.find(x => x.id === id);
      return `<li class="card"><button class="card-main" data-spot="${id}"><span class="name">${g.favs.includes(id) ? "★ " : ""}${esc(s.name)}</span>
        <span class="walk">徒歩${walkMin(origin, s)}分</span></button></li>`;
    }).join("")}</ul>`;
  }

  // ---------- マップ ----------
  let map = null, markers = {}, focusSpot = null, spotBounds = null, tileLayer = null;
  const PIN = 40;              // スポットの印の大きさ（px）
  const LABEL_ZOOM = 15;       // この拡大率以上でスポット名を表示
  const TILE_STYLES = {
    pale: { url: "https://cyberjapandata.gsi.go.jp/xyz/pale/{z}/{x}/{y}.png", label: "見やすい地図" },
    std:  { url: "https://cyberjapandata.gsi.go.jp/xyz/std/{z}/{x}/{y}.png",  label: "くわしい地図" }
  };
  const TILE_ATTR = '<a href="https://maps.gsi.go.jp/development/ichiran.html" target="_blank" rel="noopener">国土地理院</a>｜スポット：<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">© OpenStreetMap contributors</a>';

  function setTileStyle(key) {
    if (tileLayer) tileLayer.remove();
    tileLayer = L.tileLayer(TILE_STYLES[key].url, { maxZoom: 18, attribution: TILE_ATTR }).addTo(map);
    state.settings.mapStyle = key; Store.save();
    // ボタンには「切り替え先」の名前を出す
    const b = $("#map-style");
    if (b) b.textContent = TILE_STYLES[key === "pale" ? "std" : "pale"].label;
  }

  function updateLabels() {
    map.getContainer().classList.toggle("hide-labels", map.getZoom() < LABEL_ZOOM);
  }

  // 地図の右上に置く、文字のボタン
  function mapButton(id, text, pos, onClick) {
    const C = L.Control.extend({
      onAdd() {
        const b = L.DomUtil.create("button", "map-btn");
        b.id = id; b.type = "button"; b.textContent = text;
        L.DomEvent.disableClickPropagation(b);
        L.DomEvent.on(b, "click", onClick);
        return b;
      }
    });
    new C({ position: pos }).addTo(map);
  }

  function renderMap() {
    if (typeof L === "undefined") {
      $("#map").innerHTML = `<p class="pad">地図を読み込めませんでした（オフライン中の可能性があります）。スポット一覧はホームから見られます。</p>`;
      return;
    }
    if (!map) {
      spotBounds = L.latLngBounds(R.spots.map(s => [s.lat, s.lng]));
      map = L.map("map", {
        zoomControl: true,
        minZoom: R.minZoom ?? 13,                  // 縮小の限界（地域パックで変えられる）
        maxBounds: spotBounds.pad(0.5),            // スポットのある範囲の外へは動かせない
        maxBoundsViscosity: 1.0
      }).setView(R.center, R.zoom);
      mapButton("map-style", "", "topright", () => setTileStyle(state.settings.mapStyle === "std" ? "pale" : "std"));
      mapButton("map-all", "全体", "topright", () => map.fitBounds(spotBounds, { padding: [PIN, PIN] }));
      setTileStyle(state.settings.mapStyle === "std" ? "std" : "pale");
      map.on("zoomend", updateLabels);
      updateLabels();
    }
    Object.values(markers).forEach(m => m.remove());
    markers = {};
    R.spots.forEach(s => {
      const open = Crowd.isOpen(s, viewHour);
      const icon = L.divIcon({
        className: "",
        html: `<div class="pin ${s.famous ? "famous" : "hidden-spot"} ${open ? "" : "closed"}"><span>${s.famous ? "★" : "穴"}</span></div>`,
        iconSize: [PIN, PIN], iconAnchor: [PIN / 2, PIN / 2], popupAnchor: [0, -PIN / 2]
      });
      const m = L.marker([s.lat, s.lng], { icon, title: s.name, zIndexOffset: s.famous ? 1000 : 0 }).addTo(map);   // 有名スポットを上に
      m.bindTooltip(esc(s.name), { permanent: true, direction: "bottom", offset: [0, PIN / 2], className: "pin-label" });
      m.bindPopup(`<b>${esc(s.name)}</b><br><span class="small">${s.famous ? esc(Crowd.trendShort(s)) : "穴場"}${open ? "" : "・この時間は閉まっています"}</span><br><button class="btn small" data-open="${s.id}">くわしく見る</button>`);
      m.on("popupopen", e => e.popup.getElement().querySelector("[data-open]").addEventListener("click", () => openSpot(s.id)));
      markers[s.id] = m;
    });
    $("#map-legend").innerHTML = `<span class="pin-key famous">★</span>有名　<span class="pin-key hidden-spot">穴</span>穴場（縮小すると点）　<span class="pin-key closed">－</span>${Math.floor(viewHour)}時台は閉まっている`;
    setTimeout(() => {
      map.invalidateSize();
      if (focusSpot && markers[focusSpot]) { map.setView(markers[focusSpot].getLatLng(), 16); markers[focusSpot].openPopup(); focusSpot = null; }
    }, 50);
  }

  // ---------- カメラ（キャラと一緒に撮る） ----------
  // mode：idle（起動前）／live（カメラの映像）／still（選んだ写真）
  let stream = null, mode = "idle", stillImg = null, withChara = true;
  // キャラの位置と大きさ：撮影枠に対する割合（cx・cy＝キャラの中心、w＝幅）、rot＝角度（度、右回りが＋）
  const POS_DEF = { cx: 0.82, cy: 0.86, w: 0.3, rot: 0 };
  const ROT_STEP = 15, ROT_SNAP = 4;   // ボタン1回で回す角度／まっすぐに吸い付く範囲
  const W_MIN = 0.12, W_MAX = 0.8;
  const CH_RATIO = 1.05;  // キャラの絵の 高さ÷幅
  const pos = () => state.camChara || (state.camChara = { ...POS_DEF });

  function renderCamera() {
    const el = $("#tab-camera");
    if (!on("chara")) {
      el.innerHTML = `<p class="pad">キャラ機能はOFFになっています。設定からONにできます。</p>`;
      return;
    }
    mode = "idle"; stillImg = null;
    el.innerHTML = `
      <div class="cam-wrap" id="cam-wrap">
        <video id="video" playsinline muted></video>
        <img id="still" alt="選んだ写真" hidden>
        <div class="cam-chara" id="cam-chara" role="img" aria-label="${Chara.NAME}（指で動かせます）">${Chara.svg(state)}</div>
        <button class="cam-shutter" id="cam-shot" hidden aria-label="撮影する"></button>
        <div class="cam-empty" id="cam-empty"><p>カメラを起動すると、${Chara.NAME}と一緒に撮影できます。</p></div>
      </div>
      <div class="cam-tools">
        <button class="btn ghost small" id="cam-toggle"></button>
        <span class="cam-size" id="cam-size">
          <button class="btn ghost small" id="cam-smaller" aria-label="キャラを小さく">小さく</button>
          <button class="btn ghost small" id="cam-bigger" aria-label="キャラを大きく">大きく</button>
          <button class="btn ghost small" id="cam-left" aria-label="キャラを左に回す">↺ 左に回す</button>
          <button class="btn ghost small" id="cam-right" aria-label="キャラを右に回す">↻ 右に回す</button>
          <button class="btn ghost small" id="cam-reset">元の位置</button>
        </span>
      </div>
      <p class="small cam-hint" id="cam-hint">${Chara.NAME}は指で動かせます。2本の指で広げる・つまむと大きさが、ひねると角度が変わります。</p>
      <p class="safety">⚠ 撮影は立ち止まって。歩きながらの操作はやめましょう。</p>
      <div class="actions">
        <button class="btn" id="cam-start">カメラを起動</button>
        <label class="btn ghost">写真を選ぶ<input type="file" accept="image/*" id="cam-file" hidden></label>
      </div>
      <div id="cam-result"></div>
      <div id="cam-extras"></div>
      ${demoBox()}`;
    $("#cam-start").addEventListener("click", startCamera);
    // 連打しても1枚だけ（写真ができるまで次を受け付けない）
    let busy = false;
    $("#cam-shot").addEventListener("click", async () => {
      if (busy) return;
      busy = true;
      try { await takePhoto(mode === "live" ? $("#video") : stillImg); } finally { busy = false; }
    });
    $("#cam-file").addEventListener("change", e => {
      const f = e.target.files[0]; e.target.value = ""; if (!f) return;
      const img = new Image();
      img.onload = () => showStill(img);
      img.src = URL.createObjectURL(f);
    });
    $("#cam-toggle").addEventListener("click", () => { withChara = !withChara; applyCharaPos(); });
    $("#cam-smaller").addEventListener("click", () => resizeChara(pos().w / 1.15));
    $("#cam-bigger").addEventListener("click", () => resizeChara(pos().w * 1.15));
    $("#cam-left").addEventListener("click", () => rotateChara((pos().rot || 0) - ROT_STEP));
    $("#cam-right").addEventListener("click", () => rotateChara((pos().rot || 0) + ROT_STEP));
    $("#cam-reset").addEventListener("click", () => { state.camChara = { ...POS_DEF }; applyCharaPos(); Store.save(); });
    setupCharaGestures();
    // 撮影場所を変えたら「歩いて移動した」扱いにする（移動の速さの判定に引っかからないように）
    $("#demo-spot").addEventListener("change", e => { demoSpot = e.target.value; state.lastFix = null; });
    $("#demo-time").addEventListener("change", e => { demoTime = e.target.value; });
    applyCharaPos();
    renderCamExtras();
  }

  // 画面のキャラに、今の位置・大きさ・表示／非表示を反映する
  function applyCharaPos() {
    const p = pos(), el = $("#cam-chara"), wrap = $("#cam-wrap");
    if (!el) return;
    // 枠からはみ出さないように中心を収める
    const hw = p.w / 2, hh = p.w * CH_RATIO * wrap.clientWidth / Math.max(1, wrap.clientHeight) / 2;
    p.cx = Math.min(1 - hw, Math.max(hw, p.cx));
    p.cy = Math.min(1 - hh, Math.max(hh, p.cy));
    el.style.left = p.cx * 100 + "%";
    el.style.top = p.cy * 100 + "%";
    el.style.width = p.w * 100 + "%";
    el.style.transform = `translate(-50%, -50%) rotate(${p.rot || 0}deg)`;
    el.hidden = !withChara;
    $("#cam-toggle").textContent = withChara ? "キャラなしで撮る" : `${Chara.NAME}と撮る`;
    $("#cam-size").hidden = !withChara;
    $("#cam-hint").hidden = !withChara;
  }
  // 角度は -180〜180度にそろえ、まっすぐの近くでは0度に吸い付かせる
  const normRot = r => { r = ((r + 180) % 360 + 360) % 360 - 180; return Math.abs(r) < ROT_SNAP ? 0 : r; };
  function rotateChara(r) {
    pos().rot = normRot(r);
    applyCharaPos(); Store.save();
  }
  function resizeChara(w) {
    pos().w = Math.min(W_MAX, Math.max(W_MIN, w));
    applyCharaPos(); Store.save();
  }

  // 指の操作：1本指でキャラを動かす、2本指で大きさを変える（枠のどこでも）
  function setupCharaGestures() {
    const wrap = $("#cam-wrap"), el = $("#cam-chara");
    const pts = new Map();
    let drag = null, pinch = null;
    const dist = () => { const [a, b] = [...pts.values()]; return Math.hypot(a.x - b.x, a.y - b.y); };
    const angle = () => { const [a, b] = [...pts.values()]; return Math.atan2(b.y - a.y, b.x - a.x) * 180 / Math.PI; };

    wrap.addEventListener("pointerdown", e => {
      if (!withChara || e.target.closest("#cam-shot")) return;   // シャッターを押したときはキャラを動かさない
      pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
      try { wrap.setPointerCapture(e.pointerId); } catch (err) { /* 取れない環境でも動かせるように */ }
      if (pts.size === 1 && el.contains(e.target)) {
        drag = { x: e.clientX, y: e.clientY, cx: pos().cx, cy: pos().cy };
        el.classList.add("dragging");
      } else if (pts.size === 2) {
        drag = null; el.classList.remove("dragging");
        pinch = { d: dist(), w: pos().w, a: angle(), rot: pos().rot || 0 };
      }
    });
    wrap.addEventListener("pointermove", e => {
      if (!pts.has(e.pointerId)) return;
      pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pinch && pts.size === 2) {
        pos().w = Math.min(W_MAX, Math.max(W_MIN, pinch.w * dist() / Math.max(1, pinch.d)));
        pos().rot = normRot(pinch.rot + angle() - pinch.a);
        applyCharaPos();
      } else if (drag) {
        const r = wrap.getBoundingClientRect();
        pos().cx = drag.cx + (e.clientX - drag.x) / r.width;
        pos().cy = drag.cy + (e.clientY - drag.y) / r.height;
        applyCharaPos();
      }
    });
    const end = e => {
      if (!pts.delete(e.pointerId)) return;
      if (pts.size < 2) pinch = null;
      if (pts.size === 0) {
        el.classList.remove("dragging");
        drag = null;
        Store.save();
      }
    };
    wrap.addEventListener("pointerup", end);
    wrap.addEventListener("pointercancel", end);
  }

  function renderCamExtras() {
    const box = $("#cam-extras");
    box.innerHTML = `
      <h3>衣装</h3>
      <div class="costumes">
        <button class="btn ghost small ${!state.wearing ? "on" : ""}" data-wear="">なし</button>
        ${Object.entries(Chara.COSTUMES).map(([k, c]) => state.costumes.includes(k)
          ? `<button class="btn ghost small ${state.wearing === k ? "on" : ""}" data-wear="${k}">${esc(c.name)}</button>`
          : `<span class="locked">🔒 ${esc(c.name)}（${esc(c.note)}）</span>`).join("")}
      </div>
      <p class="small">Lv.${Chara.lv(state)}・撮影${state.photos}枚。写真から位置情報は消してから保存・共有します。</p>`;
    box.querySelectorAll("[data-wear]").forEach(b => b.addEventListener("click", () => {
      state.wearing = b.dataset.wear || null; Store.save();
      $("#cam-chara").innerHTML = Chara.svg(state); renderCamExtras();
    }));
  }

  async function startCamera() {
    if (!navigator.mediaDevices?.getUserMedia) return toast("この環境ではカメラが使えません。「写真を選ぶ」をお使いください");
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
      const v = $("#video"); v.srcObject = stream; await v.play();
      mode = "live";
      $("#cam-wrap").style.aspectRatio = "";       // 撮影枠は3:4に戻す
      v.hidden = false; $("#still").hidden = true;
      $("#cam-empty").hidden = true; $("#cam-start").hidden = true;
      setShutter("live");
      applyCharaPos();
    } catch (e) {
      toast("カメラを使えませんでした。「写真を選ぶ」をお使いください");
    }
  }
  // 画面の中のシャッター：カメラのときは丸いボタン、選んだ写真のときは「✓」（この写真で作る）
  function setShutter(m) {
    const b = $("#cam-shot");
    b.hidden = false;
    b.classList.toggle("still", m === "still");
    b.textContent = m === "still" ? "✓" : "";
    b.setAttribute("aria-label", m === "still" ? "この写真で作る" : "撮影する");
  }
  function stopCamera() { if (stream) { stream.getTracks().forEach(t => t.stop()); stream = null; } }

  // 選んだ写真を撮影枠に出す（写真の縦横の比率に枠を合わせるので、切り取られない）
  function showStill(img) {
    stopCamera();
    if (stillImg) URL.revokeObjectURL(stillImg.src);
    stillImg = img; mode = "still";
    const s = $("#still");
    s.src = img.src; s.hidden = false; $("#video").hidden = true;
    $("#cam-wrap").style.aspectRatio = `${img.naturalWidth} / ${img.naturalHeight}`;
    $("#cam-empty").hidden = true;
    $("#cam-start").hidden = false; $("#cam-start").textContent = "カメラで撮る";
    setShutter("still");
    applyCharaPos();
    $("#cam-wrap").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function charaImage() {
    return new Promise(res => {
      const img = new Image();
      img.onload = () => res(img);
      img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(Chara.svg(state));
    });
  }

  // デモ用：現地にいなくても判定を試せるように、撮影場所と時刻を選べる（製品版では外す）
  let demoSpot = "", demoTime = "";
  function demoBox() {
    return `<details class="demo-box"><summary>デモ用：撮影場所と時刻を選ぶ</summary>
      <p class="small">${esc(R.name)}にいなくても、成長の判定を試せます。製品版にはありません。</p>
      <label>撮影場所 <select id="demo-spot"><option value="">実際の現在地を使う</option>
        ${R.spots.map(s => `<option value="${s.id}" ${demoSpot === s.id ? "selected" : ""}>${esc(s.name)}${s.famous ? "" : "（穴場）"}</option>`).join("")}
        <option value="far" ${demoSpot === "far" ? "selected" : ""}>スポットから離れた場所</option></select></label>
      <label>時刻 <select id="demo-time">
        ${[["", "今の時刻"], ["day", "昼（12時）"], ["twilight", "夕方（日の入り30分後）"], ["night", "夜（23時）"]]
          .map(([v, l]) => `<option value="${v}" ${demoTime === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
    </details>`;
  }
  function shotTime(lat, lng) {
    const now = new Date();
    if (demoTime === "day") now.setHours(12, 0, 0, 0);
    if (demoTime === "night") now.setHours(23, 0, 0, 0);
    if (demoTime === "twilight") return new Date(Fair.sunTimes(now, lat, lng).set.getTime() + 30 * 60000);
    return now;
  }

  // 位置情報を初めて使う前に、使い方を説明する（「使う」「使わない」を選んでもらう）
  // purpose："photo"（撮影。文とボタンは前の版のまま）／"checkin"（チェックイン）
  // ※ 混雑アンケートの説明は、詳細画面を置き換えずにアンケート欄の中に出す（askSurveyGeo）
  // 戻り値：true＝使う／false＝使わない（撮影のときだけ。設定に保存する）／null＝今回は使わない（次回また聞く）
  function askGeo(purpose = "photo") {
    const photo = purpose === "photo";
    return new Promise(res => {
      $("#sheet-body").innerHTML = photo ? `
        <h2 class="sheet-title">撮影の瞬間だけ、位置情報を使います</h2>
        <p>${Chara.NAME}の成長や限定衣装は、観光スポットの近くで撮ったときにもらえます。それを確かめるために、<b>撮影ボタンを押した瞬間に1回だけ</b>現在地を調べます。</p>
        <ul class="small">
          <li>現在地は外部に送りません。このスマホの中だけで判定します。</li>
          <li>写真には位置情報を残しません。</li>
          <li>使わなくても、撮影・保存・共有はできます（成長はお休みになります）。</li>
        </ul>
        <p class="small">このあと、スマホから「位置情報の利用を許可しますか？」と聞かれたら「許可」を選んでください。</p>
        <div class="actions">
          <button class="btn" id="geo-yes">位置情報を使う</button>
          <button class="btn ghost" id="geo-no">使わずに撮る</button>
        </div>` : `
        <h2 class="sheet-title">チェックインのときだけ、位置情報を使います</h2>
        <p>スポットの近く（${NEAR_M}m以内）にいるかを確かめるため、<b>「ここに来た」を押したときに1回だけ</b>現在地を調べます。</p>
        <ul class="small">
          <li>現在地は外部に送りません。このスマホの中の旅の記録にだけ保存します。</li>
          <li>「今はやめておく」を選んでも、撮影などほかの機能の設定は変わりません。</li>
        </ul>
        <p class="small">このあと、スマホから「位置情報の利用を許可しますか？」と聞かれたら「許可」を選んでください。</p>
        <div class="actions">
          <button class="btn" id="geo-yes">位置情報を使う</button>
          <button class="btn ghost" id="geo-no">今はやめておく</button>
        </div>`;
      openSheet();
      const done = v => { closeSheet(); res(v); };
      $("#geo-yes").addEventListener("click", () => done(true));
      $("#geo-no").addEventListener("click", () => done(photo ? false : null));
      // ×や外側を押して閉じたときは「今回は使わない」（次回また聞く）
      $("#sheet .sheet-close").addEventListener("click", () => res(null), { once: true });
      $("#sheet").addEventListener("click", e => { if (e.target.id === "sheet") res(null); });
    });
  }

  // 設定画面の「位置情報を使う」の下に、アプリ内の設定とブラウザの許可を合わせた今の状態を出す
  // （アプリ内でONでも、ブラウザで拒否されていれば「使えない」と分かるようにする）
  async function renderGeoStatus() {
    const el = $("#s-geo-status");
    if (!el) return;
    const use = state.settings.useGeo, perm = await geoPermission();
    if (!el.isConnected) return;
    let html;
    if (use === false) html = "OFFです。キャラの成長・限定衣装・チェックイン・混雑アンケートは使えません（撮影・保存・共有はできます）。";
    else if (perm === "denied") html = `<b class="warn">⚠ ブラウザで、このサイトの位置情報が拒否されています。</b>${use ? "アプリの設定はONですが、" : ""}このままでは位置情報を使えません。次の手順で許可してください。${GEO_BROWSER_HELP}`;
    else if (use == null) html = "まだ選んでいません（初めて使うときに確認します）。";
    else if (perm === "granted") html = "ONです（ブラウザでも許可されています）。";
    else if (perm === "prompt") html = "ONです。初めて使うときに、ブラウザから許可を聞かれます。";
    else html = "ONです（ブラウザの許可は、使うときに確かめます）。";
    el.innerHTML = html;
  }
  // ブラウザの許可が変わったら（サイトの設定で許可した、など）、設定画面の表示を直す
  navigator.permissions?.query?.({ name: "geolocation" }).then(p => { p.onchange = () => renderGeoStatus(); }).catch(() => {});

  // ---------- 位置情報の状態 ----------
  // アプリ内の設定（state.settings.useGeo）と、ブラウザの許可（Chrome などが管理）は別物。両方がそろって初めて使える
  // ブラウザの許可：granted（許可）／denied（拒否）／prompt（まだ聞いていない）／unknown（調べられない環境）
  async function geoPermission() {
    try {
      if (!navigator.permissions?.query) return "unknown";
      return (await navigator.permissions.query({ name: "geolocation" })).state;
    } catch (e) { return "unknown"; }
  }
  // 位置が取れなかった理由（reason）：
  //   app_off＝アプリ内の設定がOFF／browser＝ブラウザで拒否されている／cancel＝説明の画面で「使わない」・閉じた
  //   unavailable＝位置が取れない（スマホの位置情報がOFFなど）／timeout＝時間切れ
  // error は前の版と同じ "denied"／"unavailable"（撮影の判定 Fair.judge はこれだけを見る。撮影の動きは変えない）
  const geoErr = reason => ({ error: ["unavailable", "timeout"].includes(reason) ? "unavailable" : "denied", reason });

  // 本物の現在地を取る（デモ用の撮影場所を選んでいるときは、その位置）
  async function getFix(purpose = "photo") {
    if (demoSpot === "far") return { lat: R.base.lat - 0.02, lng: R.base.lng - 0.02, acc: 15 };
    if (demoSpot) { const s = R.spots.find(x => x.id === demoSpot); return { lat: s.lat + 0.0003, lng: s.lng, acc: 15 }; }
    if (state.settings.useGeo == null) {
      if (purpose === "survey") return geoErr("cancel");   // アンケートは、アンケート欄の中で先に聞く（askSurveyGeo）
      const ok = await askGeo(purpose);
      if (ok === null) return geoErr("cancel");   // 閉じた・今はやめておく：次回また聞く（設定は変えない）
      state.settings.useGeo = ok; Store.save();
    }
    if (!state.settings.useGeo) return geoErr("app_off");
    if (!navigator.geolocation) return geoErr("unavailable");
    // ブラウザで拒否済みなら、聞き直しても確認は出ない（Android の Chrome など）。すぐに理由を返す
    if (await geoPermission() === "denied") return geoErr("browser");
    return new Promise(res => navigator.geolocation.getCurrentPosition(
      p => { const f = { lat: p.coords.latitude, lng: p.coords.longitude, acc: p.coords.accuracy }; noteFix(f); res(f); },
      e => res(geoErr(e.code === 1 ? "browser" : e.code === 3 ? "timeout" : "unavailable")),
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }));
  }

  // 位置が取れなかった・近くにいなかった理由の説明（アンケート欄・チェックインのお知らせで使う）
  const GEO_BROWSER_HELP = `<ul class="small geo-steps">
      <li><b>Android（Chrome）</b>：アドレスバーの左のアイコン（⚙ や 🔒）を押す →「権限」または「サイトの設定」→「位置情報」→「許可」→ このページを読み込み直す</li>
      <li><b>iPhone（Safari）</b>：設定アプリ →「プライバシーとセキュリティ」→「位置情報サービス」→「Safari のWebサイト」→「このAppの使用中」→ このページを読み込み直す</li>
    </ul><p class="small">※ 手順は機種やバージョンによって少し違うことがあります。</p>`;
  function geoProblem(p, spot) {
    switch (p.reason) {
      case "app_off": return { text: "位置情報がOFFになっています。設定の「位置情報を使う」をONにしてください。" };
      case "browser": return { text: "ブラウザ（Chrome・Safari など）で、このサイトの位置情報が許可されていません。次の手順で許可してください。", html: GEO_BROWSER_HELP };
      case "cancel": return { text: "位置情報を使わなかったため、今回は進めませんでした。設定は変わっていません。" };
      case "timeout": return { text: "現在地の取得に時間がかかりました。空が見える場所で、少し待ってからもう一度お試しください。" };
      case "inaccurate": return { text: `現在地の誤差が大きいため（約${Math.round(p.acc)}m）、確かめられませんでした。空が見える場所でお試しください。` };
      case "far": return { text: `「${spot.name}」から約${Math.round(p.d)}m離れています。スポットの近く（${spot.r || NEAR_M}m以内）まで行ってから押してください。` };
      default: return { text: "現在地をうまく取れませんでした。スマホの位置情報（GPS）がONになっているか確かめて、もう一度お試しください。" };
    }
  }

  async function takePhoto(src) {
    if (!src) return;
    const w = src.videoWidth || src.naturalWidth, h = src.videoHeight || src.naturalHeight;
    if (!w) return;
    // 画面に見えている範囲だけを切り取る（カメラの映像は枠より広いことがある）
    const wrap = $("#cam-wrap");
    const W = wrap.clientWidth, H = wrap.clientHeight;
    const k = Math.max(W / w, H / h);          // 枠いっぱいに映すときの倍率（object-fit: cover と同じ）
    const sw = W / k, sh = H / k, sx = (w - sw) / 2, sy = (h - sh) / 2;
    const scale = Math.min(1, 1600 / Math.max(sw, sh));
    const c = document.createElement("canvas");
    c.width = Math.round(sw * scale); c.height = Math.round(sh * scale);
    const ctx = c.getContext("2d");
    ctx.drawImage(src, sx, sy, sw, sh, 0, 0, c.width, c.height);
    const hash = Fair.dhash(c, 0, 0, c.width, c.height);
    if (withChara) {
      // 画面で見えている位置・大きさのまま重ねる
      const p = pos(), ch = await charaImage();
      const cw = c.width * p.w, chh = cw * CH_RATIO;
      ctx.save();
      ctx.translate(c.width * p.cx, c.height * p.cy);
      ctx.rotate((p.rot || 0) * Math.PI / 180);
      ctx.drawImage(ch, -cw / 2, -chh / 2, cw, chh);
      ctx.restore();
    }
    if (state.settings.logo) {
      const fs = Math.round(c.width * 0.035);
      ctx.font = `bold ${fs}px sans-serif`;
      ctx.fillStyle = "rgba(0,0,0,.35)"; ctx.fillText("穴場さんぽ", fs * 0.65, c.height - fs * 0.65);
      ctx.fillStyle = "#fff"; ctx.fillText("穴場さんぽ", fs * 0.6, c.height - fs * 0.7);
    }
    // canvasで描き直すので、元写真の位置情報（Exif）は残らない
    const blob = await new Promise(r => c.toBlob(r, "image/jpeg", 0.9));
    const url = URL.createObjectURL(blob);

    const fix = await getFix();
    const now = shotTime(fix.lat ?? R.base.lat, fix.lng ?? R.base.lng);
    const v = Fair.judge(state, { fix, now, spots: R.spots, hash });
    v.region = R.id;   // 地域限定の衣装を決めるため
    const r = Chara.addShot(state, v);
    // 撮影後の一言：本物の現在地でスポットの近くにいたら、混み具合のカードを出す（同じスポットは1日1回まで。デモ中は出さない）
    let svSpot = null;
    if (on("survey") && !demoOn() && !fix.error && fix.acc <= SURVEY_FIX_ACC) {
      const near = R.spots.map(s => ({ s, d: distM(fix, s) })).sort((a, b) => a.d - b.d)[0];
      if (near && near.d <= (near.s.r || 150) && !Survey.waitMin(state, near.s.id) && Survey.cardOnce(state, near.s.id)) svSpot = near.s;
    }
    // 旅の記録：位置が取れたときだけ地点を足す（写真の枚数は位置がなくても数える）
    if (on("walk")) {
      const ok = !fix.error && fix.acc <= 100;
      const t = ok ? await pointTime(fix) : Date.now();
      const trip = await Trips.addPoint(R, ok ? { lat: fix.lat, lng: fix.lng, t, kind: "photo", spotId: v.spot?.id } : { t, kind: "photo" });
      await Trips.addThumb(trip.id, c, t);
    }

    $("#cam-result").innerHTML = `
      <img class="result-img" src="${url}" alt="撮影した写真">
      <div class="result-box">
        <p><b>${r.gained ? `${Chara.NAME}が ${r.gained} 成長しました！` : "撮影しました"}</b>${r.levelUp ? `　🎉 Lv.${Chara.lv(state)}になりました` : ""}</p>
        ${r.line ? `<div class="chara-line"><div class="chara-line-pic">${Chara.svg(state)}</div><p>${esc(r.line)}</p></div>` : ""}
        ${r.reasons.length ? `<ul class="small">${r.reasons.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
        ${v.line ? `<div class="chara-line"><div class="chara-line-pic">${Chara.svg(state, { mood: "tired" })}</div><p>${esc(v.line)}</p></div>
          <p class="small">夜は成長しませんが、撮影・保存・共有はできます。</p>` : ""}
        ${v.notes.map(x => `<p class="small note">${esc(x)}</p>`).join("")}
        ${r.newCostume ? `<p>🎁 衣装「${esc(r.newCostume.name)}」をもらいました！</p>` : ""}
        <p class="small">ハッシュタグの例：#穴場さんぽ #${esc(R.name)}さんぽ（地名を入れるかはお好みで）</p>
        <div class="actions"><button class="btn" id="share">共有する</button>
        <a class="btn ghost" download="anaba-sanpo.jpg" href="${url}">画像を保存</a></div>
      </div>
      ${svSpot ? `<section class="survey survey-card" id="cam-survey"></section>` : ""}`;
    if (svSpot) { Store.save(); renderSurvey(svSpot, null, $("#cam-survey")); }
    $("#share").addEventListener("click", async () => {
      const file = new File([blob], "anaba-sanpo.jpg", { type: "image/jpeg" });
      if (navigator.canShare && navigator.canShare({ files: [file] })) {
        try { await navigator.share({ files: [file], text: "#穴場さんぽ" }); } catch (e) { /* キャンセル */ }
      } else toast("この環境では共有メニューが使えません。「画像を保存」をお使いください");
    });
    $("#cam-chara").innerHTML = Chara.svg(state);
    renderCamExtras();
    $("#cam-result").scrollIntoView({ behavior: "smooth" });
  }

  // 記録する時刻。デモで撮影場所を選んだときは、前の地点から歩いた時間（分速72m）を足す
  // （選び直すと一瞬で移動したことになり、乗り物と判定されてしまうため）
  async function pointTime(fix) {
    const now = Date.now();
    if (!demoSpot) return now;
    const trip = await Store.getTrip(Crowd.ymd(new Date(now)));
    const last = trip?.points[trip.points.length - 1];
    return last ? Math.max(now, last.t + Trips.distM(last, fix) / 1.2 * 1000) : now;
  }

  // ---------- チェックイン（写真を撮らずに「ここに来た」を記録） ----------
  // そのスポットの近くにいるか（チェックイン・混雑アンケートで使う）
  // 戻り値：{ fix }（近くにいる）または { reason, d, acc }（理由。geoProblem で説明にする）
  // 距離（スポットの r、なければ150m）と誤差（100m）の制限は、前の版と同じ
  async function checkNear(spot, purpose, fixIn) {
    const fix = fixIn || await getFix(purpose);
    if (fix.error) return { reason: fix.reason || (fix.error === "denied" ? "browser" : "unavailable") };
    if (fix.acc > ACC_LIMIT) return { reason: "inaccurate", acc: fix.acc };
    const d = Trips.distM(fix, spot), r = spot.r || NEAR_M;
    if (d > r) return { reason: "far", d };
    return { fix };
  }
  // チェックイン用：近くにいれば位置、いなければ null（理由をお知らせで表示）
  async function nearSpot(spot, what) {
    const c = await checkNear(spot, "checkin");
    if (c.fix) return c.fix;
    const p = geoProblem(c, spot);
    toast(c.reason === "browser" ? `${what}には位置情報が必要です。${p.text.replace("次の手順で許可してください。", "ブラウザのサイトの設定で、位置情報を許可してください")}` : p.text);
    return null;
  }

  async function checkin(spot) {
    const fix = await nearSpot(spot, "チェックイン");
    if (!fix) return;
    const trip = await Trips.addPoint(R, { lat: fix.lat, lng: fix.lng, t: await pointTime(fix), kind: "checkin", spotId: spot.id });
    const bonus = on("gacha") && on("chara") ? Gacha.bonus(state, spot.id) : 0;
    if (bonus) Store.save();
    toast(`「${spot.name}」にチェックインしました（今日の歩いた距離：約${Trips.km(trip.dist)}）${bonus ? `。ガチャで出た場所なので、${Chara.NAME}の経験値+${bonus}！` : ""}`);
  }

  // ---------- きろく（旅の記録） ----------
  const spotName = id => R.spots.find(s => s.id === id)?.name || "（不明なスポット）";
  const dateLabel = id => { const [y, m, d] = id.split("-").map(Number); const dt = new Date(y, m - 1, d); return `${m}月${d}日（${"日月火水木金土"[dt.getDay()]}）`; };

  async function renderTrips() {
    const el = $("#tab-trips");
    const trips = await Store.listTrips();
    const total = trips.reduce((a, t) => a + (t.dist || 0), 0);
    const next = Trips.nextMilestone(total);
    const todayId = Crowd.ymd(new Date());
    el.innerHTML = `
      <h2>きろく</h2>
      <div class="total">
        <p class="small">これまでに歩いた距離（目安）</p>
        <p class="total-km">${Trips.km(total)}</p>
        ${total > 0 ? `<p class="small">${esc(Trips.compare(total))}</p>` : ""}
        ${next ? `<div class="bar" aria-label="次の節目まで"><i style="width:${Math.min(100, total / next * 100)}%"></i></div>
          <p class="small">次の節目：${Trips.km(next)}（あと${Trips.km(next - total)}）</p>` : ""}
      </div>
      <p class="small">撮影したり、スポットの詳細で「ここに来た」を押したりした場所の間の距離から計算します。乗り物での移動は数えません。</p>
      ${trips.length ? `<ul class="cards">${trips.map(t => `<li class="card"><button class="card-main" data-trip="${t.id}">
          <span class="name">${dateLabel(t.id)}${t.id === todayId ? ' <span class="tag tag-hidden">今日</span>' : ""}<br>
          <span class="small">${esc(t.regionName)}・スポット${t.spots.length}か所・写真${t.photos}枚</span></span>
          <span class="trip-km">${Trips.km(t.dist || 0)}</span></button></li>`).join("")}</ul>`
        : `<p class="empty">まだ記録がありません。<br>カメラで撮るか、スポットの詳細で「ここに来た（チェックイン）」を押すと、その日の旅の記録が始まります。</p>`}`;
    el.querySelectorAll("[data-trip]").forEach(b => b.addEventListener("click", () => openTrip(b.dataset.trip)));
  }

  let tripMap = null, tripUrls = [];
  async function openTrip(id) {
    const trip = await Store.getTrip(id);
    if (!trip) return;
    const photos = await Store.tripPhotos(id);
    tripUrls.forEach(u => URL.revokeObjectURL(u));
    tripUrls = photos.map(p => URL.createObjectURL(p.blob));
    const m = Trips.measure(trip.points);
    $("#sheet-body").innerHTML = `
      <h2 class="sheet-title">${dateLabel(id)}の${esc(trip.regionName)}さんぽ</h2>
      <div class="trip-stats">
        <div><span class="small">歩いた距離（目安）</span><b>${Trips.km(m.walk)}</b></div>
        <div><span class="small">スポット</span><b>${trip.spots.length}か所</b></div>
        <div><span class="small">写真</span><b>${trip.photos}枚</b></div>
      </div>
      ${m.rides ? `<p class="small">乗り物とみなした移動が${m.rides}回あり、距離に入れていません。</p>` : ""}
      ${trip.points.length ? `<h3>足あと</h3><div id="trip-map" class="trip-map"></div>` : ""}
      ${trip.spots.length ? `<h3>行ったスポット</h3><p>${trip.spots.map(sid => esc(spotName(sid))).join("・")}</p>` : ""}
      ${tripUrls.length ? `<h3>写真</h3><div class="thumbs">${tripUrls.map(u => `<img src="${u}" alt="旅の写真">`).join("")}</div>` : ""}
      <div class="actions">
        <button class="btn" id="trip-card">旅のまとめカードを作る</button>
      </div>
      <div id="trip-card-out"></div>
      <h3>この旅の記録を消す</h3>
      <button class="btn ghost danger small" id="trip-del">この旅を消す</button>
      <p class="small" id="trip-del-note" hidden>距離・スポット・写真の記録が消え、元に戻せません。消す場合は、もう一度押してください。</p>`;
    openSheet();

    if (trip.points.length && typeof L !== "undefined") {
      if (tripMap) { tripMap.remove(); tripMap = null; }
      tripMap = L.map("trip-map", { zoomControl: true, attributionControl: true });
      L.tileLayer(TILE_STYLES.pale.url, { maxZoom: 18, attribution: TILE_ATTR }).addTo(tripMap);
      const ll = trip.points.map(p => [p.lat, p.lng]);
      L.polyline(ll, { color: "#2f6f4f", weight: 4, dashArray: "8 8" }).addTo(tripMap);
      ll.forEach((x, i) => L.circleMarker(x, { radius: 7, color: "#2f6f4f", weight: 3, fillColor: i ? "#2f6f4f" : "#fff", fillOpacity: 1 }).addTo(tripMap));
      setTimeout(() => { tripMap.invalidateSize(); ll.length > 1 ? tripMap.fitBounds(ll, { padding: [24, 24] }) : tripMap.setView(ll[0], 16); }, 60);
    }

    $("#trip-card").addEventListener("click", async () => {
      const blob = await Trips.summaryCard(trip, trip.spots.map(spotName), photos);
      const url = URL.createObjectURL(blob); tripUrls.push(url);
      const name = `anaba-sanpo-${id}.jpg`;
      $("#trip-card-out").innerHTML = `<img class="result-img" src="${url}" alt="旅のまとめカード">
        <div class="actions"><button class="btn" id="card-share">共有する</button>
        <a class="btn ghost" download="${name}" href="${url}">画像を保存</a></div>`;
      $("#card-share").addEventListener("click", async () => {
        const file = new File([blob], name, { type: "image/jpeg" });
        if (navigator.canShare && navigator.canShare({ files: [file] })) {
          try { await navigator.share({ files: [file], text: "#穴場さんぽ" }); } catch (e) { /* キャンセル */ }
        } else toast("この環境では共有メニューが使えません。「画像を保存」をお使いください");
      });
    });

    let armed = false;
    $("#trip-del").addEventListener("click", async () => {
      if (!armed) { armed = true; $("#trip-del").textContent = "本当に消す"; $("#trip-del-note").hidden = false; return; }
      await Store.deleteTrip(id);
      closeSheet(); renderTrips(); toast("旅の記録を消しました");
    });
  }

  // ---------- 旅の準備（持ち物チェックリスト） ----------
  function prepState() {
    if (!state.prep) {
      const d = new Date(); d.setDate(d.getDate() + 7);
      state.prep = { trip: { start: Crowd.ymd(d), days: 1, abroad: false }, members: [{ id: "m1", name: "あなた", age: "adult" }], checked: {}, wx: null };
    }
    return state.prep;
  }
  // 天気予報は、出発日・日数が取ったときと同じ場合だけ使う
  const wxFor = P => P.wx && P.wx.start === P.trip.start && P.wx.days === P.trip.days ? P.wx : null;
  const DAY_LABELS = ["日帰り", "1泊2日", "2泊3日", "3泊4日", "4泊5日", "5泊6日", "6泊7日"];

  function renderPrep() {
    const P = prepState(), T = P.trip, wx = wxFor(P);
    const list = Prep.build(T, P.members, wx);
    const all = list.flatMap(Prep.keys), done = all.filter(k => P.checked[k]).length;
    const multi = P.members.length > 1;
    let cat = "";
    $("#tab-prep").innerHTML = `
      <h2>旅の準備 <small>持ち物チェックリスト</small></h2>
      <fieldset class="prep-trip"><legend>旅の情報</legend>
        <label>出発日 <input type="date" id="p-start" value="${T.start}"></label>
        <label>日数 <select id="p-days">${DAY_LABELS.map((l, i) => `<option value="${i + 1}" ${T.days === i + 1 ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label>行き先 <select id="p-abroad"><option value="0">国内</option><option value="1" ${T.abroad ? "selected" : ""}>海外</option></select></label>
        <p class="small">季節：${Prep.SEASONS[Prep.season(T.start)]}（出発日から）</p>
      </fieldset>

      <h3>メンバー <small>家族を登録すると、全員分を1つのリストにまとめます</small></h3>
      <div class="members">${P.members.map(m => `<button class="chip member" data-m="${m.id}">${esc(m.name)}<span class="small">（${Prep.AGES[m.age].replace(/（.*）/, "")}）</span> ✎</button>`).join("")}
        <button class="chip add" id="p-add">＋ 追加</button></div>

      <h3>天気予報</h3>
      ${wx ? `<div class="wx">${wx.daily.map(d => `<div><b>${+d.date.slice(5, 7)}/${+d.date.slice(8)}</b>
          <span>☂ ${d.rain ?? "-"}%</span><span>${Math.round(d.max)}℃ / ${Math.round(d.min)}℃</span></div>`).join("")}</div>
          <p class="small">${esc(R.name)}付近の予報（${new Date(wx.fetchedAt).toLocaleString("ja-JP", { month: "numeric", day: "numeric", hour: "numeric", minute: "2-digit" })}取得）。${esc(wx.credit)}<br>
          ${[wx.rain && "雨の確率が高いので、傘を足しました", wx.hot && "暑くなりそうなので、暑さ対策を足しました", wx.cold && "冷えそうなので、防寒具を足しました"].filter(Boolean).join("。") || "天気による追加はありません"}。予報は変わるので、前日にもう一度確かめてください。</p>
          <button class="btn ghost small" id="p-wx">もう一度確かめる</button>`
        : `<p class="small">押すと、${esc(R.name)}付近のおおよその位置（約10km単位）と日付だけを天気予報のサービス（Open-Meteo）に送り、予報を取得します。現在地は送りません。</p>
          <button class="btn ghost" id="p-wx">天気予報を確かめる</button>`}

      <h3>持ち物 <small>${done}／${all.length} 準備できました</small></h3>
      <div class="bar" aria-label="準備の進み具合"><i style="width:${all.length ? done / all.length * 100 : 0}%"></i></div>
      <ul class="prep-list">${list.map(it => {
        const head = it.cat !== cat ? `<li class="prep-cat">${esc((cat = it.cat))}</li>` : "";
        const chips = it.people
          ? it.people.map(m => { const k = `${it.id}:${m.id}`; return `<button class="chip ${P.checked[k] ? "on" : ""}" data-k="${k}" aria-pressed="${!!P.checked[k]}">${P.checked[k] ? "✓ " : ""}${multi ? esc(m.name) : "詰めた"}</button>`; }).join("")
          : (k => `<button class="chip ${P.checked[k] ? "on" : ""}" data-k="${k}" aria-pressed="${!!P.checked[k]}">${P.checked[k] ? "✓ " : ""}${multi ? "みんなで1つ" : "詰めた"}</button>`)(`${it.id}:group`);
        return `${head}<li class="prep-item"><span class="prep-name">${esc(it.name)}${it.noteText ? ` <span class="small">${esc(it.noteText)}</span>` : ""}${it.weather ? ' <span class="tag">天気から</span>' : ""}</span>
          <span class="chips">${chips}</span></li>`;
      }).join("")}</ul>
      <button class="btn ghost small danger" id="p-clear">チェックをすべて外す（次の旅の準備）</button>`;

    const el = $("#tab-prep");
    const keepScroll = fn => () => { const y = window.scrollY; fn(); Store.save(); renderPrep(); window.scrollTo(0, y); };
    $("#p-start").addEventListener("change", keepScroll(() => { if ($("#p-start").value) T.start = $("#p-start").value; }));
    $("#p-days").addEventListener("change", keepScroll(() => { T.days = +$("#p-days").value; }));
    $("#p-abroad").addEventListener("change", keepScroll(() => { T.abroad = $("#p-abroad").value === "1"; }));
    el.querySelectorAll("[data-k]").forEach(b => b.addEventListener("click", keepScroll(() => {
      P.checked[b.dataset.k] ? delete P.checked[b.dataset.k] : (P.checked[b.dataset.k] = true);
    })));
    el.querySelectorAll("[data-m]").forEach(b => b.addEventListener("click", () => editMember(P.members.find(m => m.id === b.dataset.m))));
    $("#p-add").addEventListener("click", () => editMember(null));
    $("#p-wx").addEventListener("click", async () => {
      const b = $("#p-wx"); b.disabled = true; b.textContent = "取得中…";
      try { P.wx = await Prep.weather(R.base.lat, R.base.lng, T.start, T.days); Store.save(); }
      catch (e) { toast(e.message === "Failed to fetch" ? "天気予報を取得できませんでした。電波のある場所でお試しください" : e.message); }
      const y = window.scrollY; renderPrep(); window.scrollTo(0, y);
    });
    let armed = false;
    $("#p-clear").addEventListener("click", () => {
      if (!armed) { armed = true; $("#p-clear").textContent = "もう一度押すと、すべて外します"; return; }
      P.checked = {}; Store.save(); renderPrep();
    });
  }

  // メンバーの追加・変更（呼び名と年代。保存して次の旅でも使える）
  function editMember(m) {
    const P = prepState();
    $("#sheet-body").innerHTML = `
      <h2 class="sheet-title">${m ? "メンバーを変える" : "メンバーを追加"}</h2>
      <label class="report-detail">呼び名 <input id="m-name" maxlength="10" value="${m ? esc(m.name) : ""}" placeholder="例：パパ、ゆうと"></label>
      <fieldset class="report-kinds"><legend>年代</legend>
        ${Object.entries(Prep.AGES).map(([k, l]) => `<label class="radio"><input type="radio" name="m-age" value="${k}" ${(m ? m.age : "adult") === k ? "checked" : ""}> ${esc(l)}</label>`).join("")}
      </fieldset>
      <p class="small">このスマホの中だけに保存します。本名でなくてかまいません。</p>
      <div class="actions"><button class="btn" id="m-save">保存</button>
      ${m && P.members.length > 1 ? `<button class="btn ghost danger" id="m-del">このメンバーを外す</button>` : ""}</div>`;
    openSheet();
    $("#m-save").addEventListener("click", () => {
      const name = $("#m-name").value.trim() || `メンバー${P.members.length + (m ? 0 : 1)}`;
      const age = $("#sheet-body").querySelector("input[name=m-age]:checked").value;
      if (m) Object.assign(m, { name, age });
      else P.members.push({ id: "m" + Date.now().toString(36), name, age });
      Store.save(); closeSheet(); renderPrep();
    });
    $("#m-del")?.addEventListener("click", () => {
      P.members = P.members.filter(x => x !== m);
      Object.keys(P.checked).forEach(k => { if (k.endsWith(":" + m.id)) delete P.checked[k]; });
      Store.save(); closeSheet(); renderPrep();
    });
  }

  // ---------- 設定 ----------
  function renderSettings() {
    const st = state.settings;
    const sizes = [[0.9, "小"], [1, "標準"], [1.15, "大"], [1.3, "特大"]];
    $("#tab-settings").innerHTML = `
      <h2>設定</h2>
      <fieldset><legend>文字の大きさ</legend>
        <div class="seg">${sizes.map(([v, l]) => `<button class="btn ghost small ${st.fontScale === v ? "on" : ""}" data-fs="${v}">${l}</button>`).join("")}</div>
      </fieldset>
      <label class="switch"><input type="checkbox" id="s-geo" ${st.useGeo === true ? "checked" : ""}> 位置情報を使う（キャラの成長・限定衣装・チェックイン・混雑アンケート）</label>
      <div class="small geo-status" id="s-geo-status" aria-live="polite"></div>
      <label class="switch"><input type="checkbox" id="s-logo" ${st.logo ? "checked" : ""}> 写真の隅にアプリ名を入れる</label>

      <h3>使う機能</h3>
      <p class="small">使わない機能はOFFにすると、画面から消えます。保存したデータは消えません。</p>
      ${FEATURES.map(f => `<label class="switch feature"><input type="checkbox" data-feature="${f.key}" ${on(f.key) ? "checked" : ""}>
        <span><b>${esc(f.name)}</b><br><span class="small">${esc(f.note)}</span></span></label>`).join("")}

      ${on("chara") ? `<h3>${Chara.NAME}の性格</h3>
      <p>${Chara.persona(state) ? `${Chara.persona(state).mark} ${esc(Chara.persona(state).name)}<br><span class="small">${esc(Chara.persona(state).desc)}</span>` : "まだ決めていません"}</p>
      <button class="btn ghost small" id="s-persona">性格を${Chara.persona(state) ? "変える" : "決める"}</button>` : ""}

      <h3>地域パック</h3>
      <p class="small">行き先のスポットのデータです。スマホの中に保存するので、電波がなくても使えます。消しても、もう一度ダウンロードすれば元に戻ります。</p>
      <div id="s-packs"><p class="small">読み込み中…</p></div>

      <h3>ホーム画面に追加しましょう</h3>
      <p class="small">iPhone：Safariの共有ボタン →「ホーム画面に追加」。Android：Chromeのメニュー →「ホーム画面に追加」。<br>
      追加すると、電波がなくても開けるようになり、保存したデータも消えにくくなります。</p>

      ${on("survey") ? `<h3>混雑アンケート</h3>
      <label class="switch"><input type="checkbox" id="s-survey-send" ${Survey.data(state).send ? "checked" : ""}> 回答を送って、混雑予測づくりに協力する</label>
      <p class="small">送るのは、地域・スポット・日時・混み具合・過ごしやすさ（答えたときだけ）・天気予報・アプリの予測・アプリの版だけです。現在地や名前は送りません。
        ${Survey.configured() ? "" : "<br>デモ版のため、送信先が未設定です（送信されません）。"}<br>
        これまでの回答：${Survey.data(state).list.length}件${Survey.data(state).queue.length ? `（送信待ち：${Survey.data(state).queue.length}件）` : ""}</p>
      ${Survey.data(state).list.length ? `<button class="btn ghost small" id="s-survey-clear">回答の記録を消す</button>
      <p class="small" id="s-survey-note" hidden>スマホの中の回答の記録と送信待ちが消えます（送信済みの回答は消えません）。消す場合は、もう一度押してください。</p>` : ""}` : ""}

      ${testAllowed() && on("survey") ? `<h3>開発用：アンケートの試験モード</h3>
      <p class="small">開発版を、パソコンの中（localhost）で開いたときだけの機能です（公開サイトには出ません）。本物の現在地の代わりに試験用の位置を選んで、アンケートの画面の動きを確かめられます。
        距離（${NEAR_M}m）と誤差（${ACC_LIMIT}m）の判定は本物と同じです。試験の回答は試験用の記録にだけ保存し、<b>送信せず、本物の回答の記録・送信待ち・60分の間隔にも入りません</b>。読み込み直すとOFFに戻ります。</p>
      <label>試験用の位置 <select id="s-test-geo">
        <option value="">OFF（本物の現在地を使う）</option>
        ${Object.entries(TEST_GEO).map(([k, l]) => `<option value="${k}" ${testGeo === k ? "selected" : ""}>${esc(l)}</option>`).join("")}
      </select></label>
      <p class="small">試験の回答：${(Survey.data(state).test || []).length}件</p>
      ${(Survey.data(state).test || []).length ? `<button class="btn ghost small" id="s-test-clear">試験の回答を消す</button>` : ""}` : ""}

      <h3>データ</h3>
      <p class="small">データは、すべてこのスマホの中だけに保存されます。外部には送りません（地図の画像の読み込みと、混雑アンケートの送信をONにしたときの回答を除く）。</p>
      <p class="small" id="s-protect">${Store.available ? "" : "⚠ この環境では保存ができないため、画面を閉じるとデータが消えます（プライベートブラウズなど）。"}</p>

      <h4>バックアップ</h4>
      <p class="small">機種変更やデータが消えたときのために、ファイルに書き出しておけます。地図の画像は入りません。<br>
      ファイルには旅の記録や写真が入ります。人に送らないでください。</p>
      <div class="actions">
        <button class="btn ghost" id="s-export">ファイルに書き出す</button>
        <label class="btn ghost">ファイルから読み込む<input type="file" accept=".json,application/json" id="s-import" hidden></label>
      </div>

      <h4>データの削除</h4>
      <button class="btn ghost danger" id="s-reset">保存したデータをすべて消す</button>
      <p class="small" id="s-reset-note" hidden>キャラの成長・設定・旅の記録がすべて消え、元に戻せません。消す場合は、もう一度押してください。</p>

      <h3>このアプリについて</h3>
      <div class="actions">
        <a class="btn ghost small" href="privacy.html" target="_blank" rel="noopener">プライバシーポリシー</a>
        <a class="btn ghost small" href="terms.html" target="_blank" rel="noopener">利用規約</a>
        <button class="btn ghost small" id="s-report">不具合・ご意見を送る</button>
        <button class="btn ghost small" id="s-guide">はじめの案内をもう一度見る</button>
      </div>

      <h3>出典・ライセンス</h3>
      <ul class="small">
        <li>地図：<a href="https://maps.gsi.go.jp/development/ichiran.html" target="_blank" rel="noopener">国土地理院 地理院タイル</a></li>
        <li>地図ライブラリ：Leaflet（BSD-2-Clause）</li>
        <li>スポットの名前・位置：<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">© OpenStreetMap contributors</a>（ODbL）</li>
        <li>人気度・混みやすい傾向・営業時間：デモ用の仮データ</li>
        ${on("prep") ? `<li>${esc(Prep.credit)}（持ち物チェックリストで使用）</li>` : ""}
      </ul>
      <p class="small">穴場さんぽ デモ版 ${APP_VERSION} ／ 地域パック：${esc(R.name)}（${Packs.dateJa(R.updated)}時点）</p>`;
    renderPackSettings();
    $("#tab-settings").querySelectorAll("[data-fs]").forEach(b => b.addEventListener("click", () => {
      st.fontScale = parseFloat(b.dataset.fs); Store.save(); applySettings(); renderSettings();
    }));
    $("#tab-settings").querySelectorAll("[data-feature]").forEach(c => c.addEventListener("change", () => {
      st.features[c.dataset.feature] = c.checked; Store.save(); applySettings();
    }));
    $("#s-geo").addEventListener("change", async e => {
      st.useGeo = e.target.checked; Store.save();
      // ONにしたとき、ブラウザでまだ聞いていなければ、ここで許可の確認を出す（拒否済みなら手順を出す）
      if (st.useGeo && navigator.geolocation && await geoPermission() !== "denied") {
        await new Promise(res => navigator.geolocation.getCurrentPosition(
          p => { noteFix({ lat: p.coords.latitude, lng: p.coords.longitude, acc: p.coords.accuracy }); res(); }, () => res(),
          { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 }));
      }
      renderGeoStatus();
    });
    renderGeoStatus();
    $("#s-test-geo")?.addEventListener("change", e => {
      testGeo = testAllowed() && e.target.value in TEST_GEO ? e.target.value : "";   // ONにするときも条件を確かめる
      renderSettings();
    });
    $("#s-test-clear")?.addEventListener("click", () => { Survey.clearTest(state); Store.save(); toast("試験の回答を消しました"); renderSettings(); });
    $("#s-survey-send")?.addEventListener("change", async e => {
      Survey.data(state).send = e.target.checked;
      if (!e.target.checked) Survey.data(state).queue = [];   // OFFにしたら、まだ送っていない分も送らない
      Store.save(); renderSettings();
    });
    $("#s-survey-clear")?.addEventListener("click", e => {
      const note = $("#s-survey-note");
      if (note.hidden) { note.hidden = false; return; }
      Survey.clear(state); Store.save(); toast("回答の記録を消しました"); renderSettings();
    });
    $("#s-persona")?.addEventListener("click", openPersona);
    $("#s-report").addEventListener("click", () => openReport(null));
    $("#s-guide").addEventListener("click", async () => { await runGuide(); location.reload(); });
    $("#s-logo").addEventListener("change", e => { st.logo = e.target.checked; Store.save(); });
    $("#s-export").addEventListener("click", exportBackup);
    $("#s-import").addEventListener("change", e => { const f = e.target.files[0]; e.target.value = ""; if (f) importBackup(f); });

    // 「すべて消す」は2回押して確定（1回目で説明を出す）
    let armed = false;
    $("#s-reset").addEventListener("click", async () => {
      if (!armed) {
        armed = true;
        $("#s-reset").textContent = "本当に消す";
        $("#s-reset-note").hidden = false;
        return;
      }
      await Store.reset();
      location.reload();
    });
    if (Store.available) Store.protect().then(ok => {
      const el = $("#s-protect");
      if (el) el.textContent = ok ? "✓ スマホの容量が少なくなっても、このデータは消されない設定になっています。"
        : "スマホの容量が少なくなると、ブラウザがデータを消すことがあります。ホーム画面に追加し、ときどきバックアップしてください。";
    });
  }

  // ---------- 性格を決める（質問3問。おすすめを出し、ほかも選べる。スキップ可） ----------
  const personaTag = () => Chara.persona(state)
    ? ` <span class="persona-tag" title="${esc(Chara.persona(state).name)}">${Chara.persona(state).mark}<span class="vh">${esc(Chara.persona(state).name)}</span></span>` : "";
  const QUESTIONS = [
    { q: "旅先で、まずしたいことは？", a: [["nonbiri", "景色をゆっくりながめる"], ["tanken", "知らない道を歩いてみる"], ["gourmet", "名物を食べる"]] },
    { q: "休みの日の過ごし方に近いのは？", a: [["nonbiri", "家やカフェでのんびり"], ["tanken", "行ったことのない場所へ出かける"], ["gourmet", "おいしいお店を探す"]] },
    { q: "旅の写真に撮りたいのは？", a: [["nonbiri", "静かなお寺や庭"], ["tanken", "だれも知らない小道"], ["gourmet", "ご当地グルメ"]] }
  ];

  function openPersona() {
    const answers = [];
    const finish = key => {
      state.persona = key; state.flags.personaAsked = true; Store.save();
      closeSheet(); renderCurrent();
      if (key) toast(`${Chara.NAME}は「${Chara.PERSONAS[key].name}」になりました`);
    };
    const skip = () => { state.flags.personaAsked = true; Store.save(); closeSheet(); renderCurrent(); };

    function question(i) {
      const Q = QUESTIONS[i];
      $("#sheet-body").innerHTML = `
        <p class="small">${Chara.NAME}の性格を決めます（${i + 1}／${QUESTIONS.length}）</p>
        <h2 class="sheet-title">${esc(Q.q)}</h2>
        <div class="choices">${Q.a.map(([k, label], n) => `<button class="btn ghost choice" data-n="${n}">${esc(label)}</button>`).join("")}</div>
        <button class="btn ghost small skip" id="p-skip">スキップ（あとで設定から決められます）</button>`;
      $("#sheet-body").querySelectorAll(".choice").forEach(b => b.addEventListener("click", () => {
        answers.push(Q.a[+b.dataset.n][0]);
        i + 1 < QUESTIONS.length ? question(i + 1) : result();
      }));
      $("#p-skip").addEventListener("click", skip);
    }

    // いちばん多く選んだ型をおすすめに（同じ数なら、1問目の答えを優先）
    function result() {
      const count = {};
      answers.forEach(k => { count[k] = (count[k] || 0) + 1; });
      const rec = Object.keys(Chara.PERSONAS).sort((a, b) => (count[b] || 0) - (count[a] || 0) || (b === answers[0]) - (a === answers[0]))[0];
      $("#sheet-body").innerHTML = `
        <h2 class="sheet-title">${Chara.NAME}におすすめの性格</h2>
        <p class="small">ほかの性格も選べます。あとから設定で変えられます。</p>
        <div class="personas">${Object.entries(Chara.PERSONAS).map(([k, p]) => `
          <button class="persona-card ${k === rec ? "rec" : ""}" data-k="${k}">
            ${k === rec ? '<span class="rec-tag">おすすめ</span>' : ""}
            <span class="persona-name"><span class="persona-mark" aria-hidden="true">${p.mark}</span>${esc(p.name)}</span>
            <span class="small">${esc(p.desc)}</span>
            <span class="persona-say">「${esc(p.greet[0])}」</span>
          </button>`).join("")}</div>
        <button class="btn ghost small skip" id="p-skip">今は決めない</button>`;
      $("#sheet-body").querySelectorAll(".persona-card").forEach(b => b.addEventListener("click", () => finish(b.dataset.k)));
      $("#p-skip").addEventListener("click", skip);
    }

    question(0);
    openSheet();
    // ×や外側で閉じたときもスキップ扱い（ホームを開くたびに出ないように）
    const closed = () => { if (!state.flags.personaAsked) { state.flags.personaAsked = true; Store.save(); } };
    $("#sheet .sheet-close").addEventListener("click", closed, { once: true });
    $("#sheet").addEventListener("click", e => { if (e.target.id === "sheet") closed(); });
  }
  // 今の画面を描き直す（性格を変えたあとなど）
  function renderCurrent() {
    if (current === "home") renderHome();
    if (current === "settings") renderSettings();
    if (current === "camera") renderCamExtras();
  }

  // ---------- 地域パック ----------
  let packUpdate = false;   // 使っている地域パックに新しい版があるか

  // 1つも保存していないとき：行き先を選んでダウンロードする画面（ほかの画面は出さない）
  async function showPackPicker() {
    document.body.classList.add("no-pack");
    document.querySelectorAll(".tab").forEach(t => t.classList.toggle("active", t.id === "tab-home"));
    const el = $("#tab-home");
    el.innerHTML = `<div class="hero"><p class="catch">${esc(CATCH)}</p><p class="sub">まず、行き先の地域パックをダウンロードしてください。</p></div>
      <p class="small">地域パックには、スポットのデータが入っています。一度ダウンロードすれば、電波がなくても使えます。</p>
      <div id="pick-list"><p class="small">一覧を読み込み中…</p></div>`;
    const cat = await Packs.catalog();
    if (!cat) {
      $("#pick-list").innerHTML = `<p class="empty">一覧を読み込めませんでした。電波のある場所で、もう一度開いてください。</p>
        <button class="btn" id="pick-retry">もう一度読み込む</button>`;
      $("#pick-retry").addEventListener("click", showPackPicker);
      return;
    }
    $("#pick-list").innerHTML = `<ul class="cards">${cat.map(e => `<li class="card pack-card">
        <div><b>${esc(e.name)}</b> <span class="small">${esc(e.area || "")}</span><br>
        <span class="small">${esc(e.desc || "")}<br>スポット${e.spots}か所・約${e.sizeKB}KB・${Packs.dateJa(e.updated)}時点</span></div>
        <button class="btn" data-dl="${e.id}">ダウンロード</button></li>`).join("")}</ul>`;
    $("#pick-list").querySelectorAll("[data-dl]").forEach(b => b.addEventListener("click", async () => {
      b.disabled = true; b.textContent = "ダウンロード中…";
      try {
        const pack = await Packs.download(cat.find(e => e.id === b.dataset.dl));
        state.settings.region = pack.id; await Store.flush();
        location.reload();
      } catch (e) { toast(e.message); b.disabled = false; b.textContent = "ダウンロード"; }
    }));
  }

  // 設定の「地域パック」：保存した地域（使う・更新・削除）と、まだ保存していない地域
  async function renderPackSettings() {
    const box = $("#s-packs");
    if (!box) return;
    const [installed, cat] = [await Packs.list(), await Packs.catalog()];
    const others = (cat || []).filter(e => !installed.some(p => p.id === e.id));
    box.innerHTML = `<ul class="cards">${installed.map(p => {
        const entry = cat?.find(e => e.id === p.id);
        return `<li class="card pack-card"><div>
          <b>${esc(p.name)}</b>${p.id === R.id ? ' <span class="tag tag-hidden">使用中</span>' : ""}<br>
          <span class="small">データの時点：${Packs.dateJa(p.updated)}・約${p.sizeKB ?? "?"}KB<br>
          ダウンロード：${p.downloadedAt ? new Date(p.downloadedAt).toLocaleDateString("ja-JP") : "不明"}</span>
          ${Packs.newer(entry, p) ? `<br><span class="small new">新しい版があります（${Packs.dateJa(entry.updated)}時点）</span>` : ""}</div>
          <div class="pack-btns">
            ${p.id !== R.id ? `<button class="btn small" data-use="${p.id}">この地域を使う</button>` : ""}
            ${Packs.newer(entry, p) ? `<button class="btn small" data-up="${p.id}">更新する</button>` : ""}
            <button class="btn ghost small danger" data-del="${p.id}">削除</button>
          </div></li>`;
      }).join("")}</ul>
      ${cat ? (others.length ? `<h4>ほかの地域</h4><ul class="cards">${others.map(e => `<li class="card pack-card"><div>
          <b>${esc(e.name)}</b> <span class="small">${esc(e.area || "")}</span><br>
          <span class="small">スポット${e.spots}か所・約${e.sizeKB}KB・${Packs.dateJa(e.updated)}時点</span></div>
          <div class="pack-btns"><button class="btn small" data-dl="${e.id}">ダウンロード</button></div></li>`).join("")}</ul>`
          : `<p class="small">配信中の地域は、すべてダウンロード済みです（デモ版は神戸・三宮と鎌倉）。</p>`)
        : `<p class="small">電波がないため、更新やほかの地域の確認はできません。</p>`}`;

    box.querySelectorAll("[data-use]").forEach(b => b.addEventListener("click", async () => {
      state.settings.region = b.dataset.use; await Store.flush(); location.reload();
    }));
    const busy = (b, text) => { b.disabled = true; b.textContent = text; };
    box.querySelectorAll("[data-up], [data-dl]").forEach(b => b.addEventListener("click", async () => {
      const id = b.dataset.up || b.dataset.dl;
      busy(b, "ダウンロード中…");
      try {
        await Packs.download(cat.find(e => e.id === id));
        if (id === R.id) location.reload();   // 使っている地域を更新したら、読み込み直す
        else { toast("ダウンロードしました"); renderPackSettings(); }
      } catch (e) { toast(e.message); renderPackSettings(); }
    }));
    // 削除は2回押して確定
    box.querySelectorAll("[data-del]").forEach(b => b.addEventListener("click", async () => {
      if (b.dataset.armed !== "1") {
        b.dataset.armed = "1"; b.textContent = "本当に削除";
        toast(b.dataset.del === R.id ? "使用中の地域です。削除すると、地域の選び直しになります（旅の記録は消えません）" : "もう一度押すと削除します");
        return;
      }
      await Packs.remove(b.dataset.del);
      if (b.dataset.del === R.id) { state.settings.region = null; await Store.flush(); location.reload(); }
      else renderPackSettings();
    }));
  }

  // 電波があるときだけ、使っている地域パックの新しい版を確かめる（待たずに裏で）
  async function checkPackUpdate() {
    const cat = await Packs.catalog();
    const entry = cat?.find(e => e.id === R.id);
    if (Packs.newer(entry, R)) { packUpdate = true; if (current === "home") renderHome(); }
  }

  // ---------- 「情報が違う」の報告（Googleフォームに送る） ----------
  // フォームを作ったら、url と各項目の entry 番号を書き込む（Googleフォームの「事前入力したURLを取得」で分かる）
  const REPORT_FORM = {
    url: "",   // 例："https://docs.google.com/forms/d/e/xxxxxxxx/viewform"
    entry: { kind: "", spot: "", detail: "", info: "" }   // 例：{ kind: "entry.123456", ... }
  };
  const REPORT_KINDS = ["営業時間・定休日", "場所（地図の位置）", "混みやすさの説明", "設備（トイレ・車いすなど）", "スポットがなくなった", "その他"];
  const APP_KINDS = ["動きがおかしい（不具合）", "使い方が分かりにくい", "ほしい機能がある", "その他"];

  function openReport(spot) {
    const kinds = spot ? REPORT_KINDS : APP_KINDS;
    $("#sheet-body").innerHTML = `
      <h2 class="sheet-title">${spot ? `「${esc(spot.name)}」の情報が違う` : "不具合・ご意見を送る"}</h2>
      <fieldset class="report-kinds"><legend>${spot ? "どこが違いましたか？" : "どんな内容ですか？"}</legend>
        ${kinds.map((k, i) => `<label class="radio"><input type="radio" name="rk" value="${esc(k)}" ${i === 0 ? "checked" : ""}> ${esc(k)}</label>`).join("")}
      </fieldset>
      <label class="report-detail">くわしく（なくてもかまいません）
        <textarea id="r-detail" rows="4" maxlength="500" placeholder="${spot ? "例：月曜日は休みでした" : "例：カメラの画面でキャラが動かない"}"></textarea></label>
      <p class="small">お名前・電話番号などの個人情報は書かないでください。次の画面（Googleフォーム）で送信します。現在地は送りません。</p>
      <div class="actions"><button class="btn" id="r-send">報告フォームを開く</button></div>`;
    openSheet();
    $("#r-send").addEventListener("click", () => {
      const kind = $("#sheet-body").querySelector("input[name=rk]:checked").value;
      const detail = $("#r-detail").value.trim();
      // どの版・どのデータの報告かが分かるように、アプリの情報を添える（個人を特定する情報は入れない）
      const info = `アプリ${APP_VERSION}／${R.name} ${R.updated}時点`;
      if (!REPORT_FORM.url) {
        closeSheet();
        return toast("デモ版のため、まだ送信できません（製品版ではGoogleフォームが開きます）");
      }
      const q = new URLSearchParams({ usp: "pp_url" });
      const e = REPORT_FORM.entry;
      if (e.kind) q.set(e.kind, kind);
      if (e.spot) q.set(e.spot, spot ? spot.name : "（アプリ全体）");
      if (e.detail) q.set(e.detail, detail);
      if (e.info) q.set(e.info, info);
      window.open(`${REPORT_FORM.url}?${q}`, "_blank", "noopener");
      closeSheet();
    });
  }

  // ---------- はじめの案内（初回だけ。設定からもう一度見られる） ----------
  const APP_VERSION = "0.18.1";
  const standalone = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
  const isIOS = () => /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

  function runGuide() {
    return new Promise(resolve => {
      document.body.classList.add("no-pack");   // 案内のあいだは下のメニューを隠す
      document.querySelectorAll(".tab").forEach(t => t.classList.toggle("active", t.id === "tab-home"));
      const steps = [
        () => `<div class="guide-hero"><div class="guide-pic">${Chara.svg(state)}</div>
            <p class="catch">${esc(CATCH)}</p></div>
          <p>穴場さんぽは、定番の混雑をさけて、まだ知らない穴場と出会うための旅アプリです。</p>
          <ul class="guide-list">
            <li>🎲 <b>さんぽガチャ</b>で、自分では選ばない場所と出会う</li>
            <li>🗺 有名スポットの<b>混みやすい時間</b>と、歩いて行ける<b>代わりの穴場</b></li>
            <li>📶 地域パックを入れておけば、<b>電波がなくても</b>使える</li>
            <li>🌱 旅の相棒「${Chara.NAME}」と写真を撮って、いっしょに成長</li>
          </ul>`,
        () => `<h2>はじめる前に、大切なお約束</h2>
          <ul class="guide-list">
            <li>⚠ 混みやすさの説明は<b>一般的な傾向</b>で、確実ではありません。正確な今の混雑は、Googleマップで確かめてください。</li>
            <li>🚶 <b>歩きながら操作しないでください。</b>撮影や地図を見るときは、立ち止まって。</li>
            <li>🚧 立入禁止の場所や私有地には入らないでください。</li>
            <li>📱 データはすべて<b>このスマホの中だけ</b>に保存し、外には送りません。</li>
          </ul>
          <p class="small">くわしくは <a href="terms.html" target="_blank" rel="noopener">利用規約</a> と <a href="privacy.html" target="_blank" rel="noopener">プライバシーポリシー</a> をご覧ください。「次へ」を押すと、同意したものとします。</p>`,
        () => `<h2>使う機能を選んでください</h2>
          <p class="small">あとから設定でいつでも変えられます。</p>
          ${FEATURES.map(f => `<label class="switch feature"><input type="checkbox" data-gf="${f.key}" ${on(f.key) ? "checked" : ""}>
            <span><b>${esc(f.name)}</b><br><span class="small">${esc(f.note)}</span></span></label>`).join("")}`,
        () => `<h2>ホーム画面に追加しましょう</h2>
          <p>アプリのように開けて、<b>保存したデータも消えにくく</b>なります。</p>
          ${isIOS()
            ? `<ol class="guide-list"><li>Safariの下（または上）の <b>共有ボタン</b>（□に↑）を押す</li><li>「<b>ホーム画面に追加</b>」を選ぶ</li><li>右上の「追加」を押す</li></ol>
               <p class="small">iPhoneでは、ホーム画面に追加しないまま7日間ほど開かないと、保存したデータが消えることがあります。</p>`
            : `<ol class="guide-list"><li>Chromeの右上の <b>︙（メニュー）</b>を押す</li><li>「<b>ホーム画面に追加</b>」または「<b>アプリをインストール</b>」を選ぶ</li></ol>`}
          <p class="small">あとで追加する場合は、設定に方法がのっています。</p>`
      ].filter((_, i) => !(i === 3 && standalone()));   // すでにホーム画面から開いているときは、追加の案内を出さない

      let i = 0;
      const el = $("#tab-home");
      function show() {
        const last = i === steps.length - 1;
        el.innerHTML = `<div class="guide">
          <p class="guide-step" aria-label="${i + 1}／${steps.length}">${steps.map((_, n) => `<span class="dot ${n === i ? "on" : ""}"></span>`).join("")}</p>
          ${steps[i]()}
          <div class="actions guide-nav">
            ${i ? `<button class="btn ghost" id="g-back">戻る</button>` : ""}
            <button class="btn" id="g-next">${last ? "はじめる" : "次へ"}</button>
          </div></div>`;
        el.querySelectorAll("[data-gf]").forEach(c => c.addEventListener("change", () => {
          state.settings.features[c.dataset.gf] = c.checked; Store.save(); applySettings();
        }));
        $("#g-back")?.addEventListener("click", () => { i--; show(); });
        $("#g-next").addEventListener("click", async () => {
          if (!last) { i++; show(); window.scrollTo(0, 0); return; }
          state.flags.guided = true; await Store.flush();
          document.body.classList.remove("no-pack");
          resolve();
        });
      }
      show();
    });
  }

  // ---------- バックアップ ----------
  async function exportBackup() {
    const data = await Store.exportData();
    const d = new Date();
    const name = `anaba-sanpo-backup-${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, "0")}${String(d.getDate()).padStart(2, "0")}.json`;
    const blob = new Blob([JSON.stringify(data)], { type: "application/json" });
    const file = new File([blob], name, { type: "application/json" });
    // スマホは共有メニュー（「ファイルに保存」など）、PCはダウンロード
    const phone = matchMedia("(pointer: coarse)").matches;
    if (phone && navigator.canShare && navigator.canShare({ files: [file] })) {
      try { await navigator.share({ files: [file] }); return; }
      catch (e) { if (e.name === "AbortError") return; }
    }
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
    toast("バックアップを書き出しました");
  }

  async function importBackup(file) {
    let obj;
    try { obj = JSON.parse(await file.text()); }
    catch (e) { return toast("ファイルを読み込めませんでした。書き出したファイルを選んでください"); }
    const when = obj?.exportedAt ? new Date(obj.exportedAt).toLocaleString("ja-JP") : "日時不明";
    if (!confirm(`${when} のバックアップで、今のデータを置き換えます。今のデータは消えます。よろしいですか？`)) return;
    try { await Store.importData(obj); }
    catch (e) { return toast(e.message); }
    location.reload();
  }

  function applySettings() {
    document.documentElement.style.setProperty("--fs", state.settings.fontScale);
    $('.tabbar [data-tab="camera"]').hidden = !on("chara");
    $('.tabbar [data-tab="trips"]').hidden = !on("walk");
    $('.tabbar [data-tab="prep"]').hidden = !on("prep");
  }

  // ---------- その他 ----------
  let toastTimer;
  function toast(msg) {
    const t = $("#toast"); t.textContent = msg; t.hidden = false;
    clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.hidden = true; }, 3500);
  }
  function updateOnline() { $("#offline").hidden = navigator.onLine; }
  window.addEventListener("online", updateOnline);
  window.addEventListener("online", async () => { if (await Survey.flush(state)) Store.save(); });
  window.addEventListener("offline", updateOnline);

  if ("serviceWorker" in navigator && location.protocol !== "file:") {
    navigator.serviceWorker.register("sw.js").catch(() => {});
    // 新しい版に切り替わったら、1回だけ自動で読み込み直す（初めて開いたときは何もしない）
    let reloaded = false;
    const hadController = !!navigator.serviceWorker.controller;
    navigator.serviceWorker.addEventListener("controllerchange", () => {
      if (hadController && !reloaded) { reloaded = true; location.reload(); }
    });
  }

  applySettings();
  updateOnline();
  if (!state.flags.guided) await runGuide();
  if (Survey.closeOpen(state)) Store.save();   // 前に快適度を聞いている途中で閉じた回答は、快適度なしで確定
  Survey.flush(state).then(n => { if (n) Store.save(); });
  R = await Packs.current(state);
  if (!R) return showPackPicker();
  origin = { name: R.base.name, lat: R.base.lat, lng: R.base.lng, isGps: false };
  showTab("home");
  checkPackUpdate();
})();
