// 混雑アンケート：スポットで「いまの混み具合」と「過ごしやすさ（快適度・任意）」を教えてもらう
// - 答えられるのは、そのスポットの近くにいるときだけ（位置の確認はスマホの中だけで行い、現在地は送らない）
// - 回答はスマホの中に記録し、送信をONにした人の分だけGoogleフォームに送る（電波がなければ、あとでまとめて送る）
// - 送るもの：地域・スポット・日時（日本時間）・混み具合・快適度・天気予報・その時のアプリの予測・アプリの版・回答の形（schema）
//   （個人を特定する情報・現在地・端末の識別番号は送らない）
// - お礼は相棒の一言だけ（経験値は増やさない。お礼目当ての回答を防ぐ）
// - 混み具合を押した時点で記録する。快適度は次の画面で任意（飛ばしても、画面を閉じても、混み具合の回答は残る）
// - schema：1＝古い形（快適度なし。v0.17.1まで）、2＝快適度あり（v0.18.0から）。快適度を答えなかったときは空欄で送る
const Survey = (() => {
  // フォームを作ったら、url と各質問の entry 番号を書き込む（Googleフォームの「事前入力したURLを取得」で分かる）
  // 質問の名前は region・spot・datetime・level・weather・temp・pred・version・comfort・schema の10個にしておく
  // （tools/survey_to_csv.py が読む。くわしくは docs/crowd-data.md）
  const FORM = {
    url: "",   // 例："https://docs.google.com/forms/d/e/xxxxxxxx/viewform"
    entry: { region: "", spot: "", datetime: "", level: "", weather: "", temp: "", pred: "", version: "", comfort: "", schema: "" }
  };
  const SCHEMA = 2;
  // 混み具合（値1〜5は前の版と同じ。言葉だけ変えた）
  const LEVELS = [
    { v: 1, label: "とても空いている" },
    { v: 2, label: "空いている" },
    { v: 3, label: "普通" },
    { v: 4, label: "混んでいる" },
    { v: 5, label: "とても混んでいる" }
  ];
  // 快適度（任意・飛ばせる）。1＝とても過ごしにくい 〜 5＝とても快適
  const COMFORT = [
    { v: 1, label: "とても過ごしにくい" },
    { v: 2, label: "過ごしにくい" },
    { v: 3, label: "普通" },
    { v: 4, label: "快適" },
    { v: 5, label: "とても快適" }
  ];
  const GAP_MIN = 60;    // 同じスポットには、この分数をあけないと答えられない
  const KEEP = 300;      // スマホに残す回答の数
  const OPEN_MAX_MIN = 10;   // 快適度を待っている回答も、この分数がたったら快適度なしで送る
  const THANKS = [
    "教えてくれてありがとう！ みんなの予測がよくなるよ。",
    "ありがとう！ 次に来る人の役に立つね。",
    "助かったよ、ありがとう！"
  ];

  const configured = () => !!FORM.url;
  function data(state) {
    // send：null＝まだ聞いていない／true＝送って協力する／false＝スマホにだけ保存
    // card：撮影後の「いまの混み具合は？」を出した日（スポットごと。1日1回まで）
    if (!state.survey) state.survey = { list: [], queue: [], send: null };
    if (!state.survey.card) state.survey.card = {};
    return state.survey;
  }

  // 同じスポットに、少し前に答えているか（答えていれば、あと何分か）
  function waitMin(state, spotId, now = Date.now()) {
    const last = data(state).list.find(a => a.spot === spotId);
    if (!last) return 0;
    const left = GAP_MIN - Math.floor((now - last.t) / 60000);
    return left > 0 ? left : 0;
  }

  // 日本時間の「2027-01-12 10:24」（スマホの時計の地域設定によらず、日本時間にそろえる）
  const pad = n => String(n).padStart(2, "0");
  function stamp(t) {
    const d = new Date(t + 9 * 3600000);
    return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`;
  }
  const jstDay = t => stamp(t).slice(0, 10);

  // 回答を記録する。送信がONなら、送信待ちに入れる。
  // open：快適度を聞いている間は true（その間は送らない。答える・飛ばす・閉じると false になる）
  function record(state, ans) {
    const s = data(state);
    const a = { schema: SCHEMA, comfort: null, open: true, ...ans };
    s.list.unshift(a);
    s.list = s.list.slice(0, KEEP);
    if (s.send === true) s.queue.push({ ...a });
    return a;
  }

  // 開発版の試験モードの回答：本物の記録（list）・送信待ち（queue）とは別の test にだけ入れる。
  // 送信しない・60分の間隔や撮影後のカードに数えない・集計に使わない
  const TEST_KEEP = 10;
  function recordTest(state, ans) {
    const s = data(state);
    const a = { schema: SCHEMA, comfort: null, open: true, ...ans, test: true };
    s.test = [a, ...(s.test || [])].slice(0, TEST_KEEP);
    return a;
  }

  // 同じ回答（スポットと時刻で見分ける）を、記録と送信待ち（と試験の記録）で直す
  function update(state, key, fn) {
    const s = data(state);
    for (const a of [...s.list, ...s.queue, ...(s.test || [])]) if (a.spot === key.spot && a.t === key.t) fn(a);
  }
  // 快適度を足す（v が null なら「飛ばした」）。どちらでも、送ってよい状態にする
  function setComfort(state, key, v) {
    update(state, key, a => { a.comfort = v == null ? null : v; a.open = false; });
  }
  // 快適度を待っている回答を、すべて「快適度なし」で確定する（画面を閉じたとき・起動したとき）
  function closeOpen(state) {
    let n = 0;
    const s = data(state);
    for (const a of [...s.list, ...s.queue]) if (a.open) { a.open = false; n++; }
    for (const a of s.test || []) a.open = false;   // 試験の回答は送らないので、数に入れない
    return n;
  }
  const waiting = (a, now) => a.open && now - a.t < OPEN_MAX_MIN * 60000;

  async function post(a) {
    if (a.test) return;   // 念のため：試験モードの回答は、送信待ちに入っていても送らない
    const e = FORM.entry, q = new URLSearchParams();
    const put = (k, v) => { if (e[k] && v != null && v !== "") q.set(e[k], String(v)); };
    put("region", a.region); put("spot", a.spot); put("datetime", stamp(a.t)); put("level", a.level);
    put("weather", a.weather); put("temp", a.temp); put("pred", a.pred); put("version", a.version);
    put("comfort", a.comfort); put("schema", a.schema || 1);   // 前の版で記録した回答は schema 1（快適度なし）
    // Googleフォームは別のサイトなので、送った結果は読めない（届いたかは確かめられない）。通信ができれば送れたとみなす
    await fetch(FORM.url.replace(/\/viewform.*$/, "/formResponse"), { method: "POST", mode: "no-cors", body: q });
  }

  // 送信待ちをまとめて送る（電波がない・フォーム未設定なら何もしない）。送れた数を返す
  // 快適度を聞いている途中の回答（10分以内）は飛ばして、次の機会に送る
  async function flush(state, now = Date.now()) {
    const s = data(state);
    if (!configured() || !navigator.onLine || !s.queue.length) return 0;
    let sent = 0;
    const rest = [];
    for (const a of s.queue) {
      if (waiting(a, now)) { rest.push(a); continue; }
      try { await post(a); sent++; }
      catch (err) { rest.push(...s.queue.slice(s.queue.indexOf(a))); break; }
    }
    s.queue = rest;
    return sent;
  }

  function clear(state) {
    const s = data(state);
    s.list = []; s.queue = []; s.card = {}; s.test = [];
  }
  function clearTest(state) { data(state).test = []; }

  // 撮影後の一言カードを、今日このスポットで出してよいか（出したら記録する）
  function cardOnce(state, spotId, now = Date.now()) {
    const s = data(state), day = jstDay(now);
    if (s.card[spotId] === day) return false;
    s.card[spotId] = day;
    // 古い日付の記録は消す（増え続けないように）
    for (const k of Object.keys(s.card)) if (s.card[k] !== day) delete s.card[k];
    return true;
  }

  const thanks = n => THANKS[n % THANKS.length];

  return { FORM, SCHEMA, LEVELS, COMFORT, GAP_MIN, OPEN_MAX_MIN, configured, data, waitMin, record, recordTest, setComfort, closeOpen, flush, clear, clearTest, cardOnce, thanks, stamp };
})();
