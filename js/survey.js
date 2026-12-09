// 混雑アンケート：スポットで「いまの混み具合」を教えてもらい、混雑予測の学習データにする
// - 答えられるのは、そのスポットの近くにいるときだけ（位置の確認はスマホの中だけで行い、現在地は送らない）
// - 回答はスマホの中に記録し、送信をONにした人の分だけGoogleフォームに送る（電波がなければ、あとでまとめて送る）
// - 送るもの：地域・スポット・日時・混み具合・天気予報・その時のアプリの予測・アプリの版（個人を特定する情報は送らない）
// - お礼は相棒の一言だけ（経験値は増やさない。お礼目当ての回答を防ぐ）
const Survey = (() => {
  // フォームを作ったら、url と各質問の entry 番号を書き込む（Googleフォームの「事前入力したURLを取得」で分かる）
  // 質問の名前は region・spot・datetime・level・weather・temp・pred・version にしておく（tools/survey_to_csv.py が読む）
  const FORM = {
    url: "",   // 例："https://docs.google.com/forms/d/e/xxxxxxxx/viewform"
    entry: { region: "", spot: "", datetime: "", level: "", weather: "", temp: "", pred: "", version: "" }
  };
  const LEVELS = [
    { v: 1, label: "ガラガラ" },
    { v: 2, label: "空いている" },
    { v: 3, label: "普通" },
    { v: 4, label: "混んでいる" },
    { v: 5, label: "とても混んでいる" }
  ];
  const GAP_MIN = 60;    // 同じスポットには、この分数をあけないと答えられない
  const KEEP = 300;      // スマホに残す回答の数
  const THANKS = [
    "教えてくれてありがとう！ みんなの予測がよくなるよ。",
    "ありがとう！ 次に来る人の役に立つね。",
    "助かったよ、ありがとう！"
  ];

  const configured = () => !!FORM.url;
  function data(state) {
    // send：null＝まだ聞いていない／true＝送って協力する／false＝スマホにだけ保存
    if (!state.survey) state.survey = { list: [], queue: [], send: null };
    return state.survey;
  }

  // 同じスポットに、少し前に答えているか（答えていれば、あと何分か）
  function waitMin(state, spotId, now = Date.now()) {
    const last = data(state).list.find(a => a.spot === spotId);
    if (!last) return 0;
    const left = GAP_MIN - Math.floor((now - last.t) / 60000);
    return left > 0 ? left : 0;
  }

  const pad = n => String(n).padStart(2, "0");
  const stamp = t => { const d = new Date(t); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`; };

  // 回答を記録する。送信がONなら、送信待ちに入れる
  function record(state, ans) {
    const s = data(state);
    s.list.unshift(ans);
    s.list = s.list.slice(0, KEEP);
    if (s.send === true) s.queue.push(ans);
  }

  async function post(a) {
    const e = FORM.entry, q = new URLSearchParams();
    const put = (k, v) => { if (e[k] && v != null && v !== "") q.set(e[k], String(v)); };
    put("region", a.region); put("spot", a.spot); put("datetime", stamp(a.t)); put("level", a.level);
    put("weather", a.weather); put("temp", a.temp); put("pred", a.pred); put("version", a.version);
    // Googleフォームは別のサイトなので、送った結果は読めない（届いたかは確かめられない）。通信ができれば送れたとみなす
    await fetch(FORM.url.replace(/\/viewform.*$/, "/formResponse"), { method: "POST", mode: "no-cors", body: q });
  }

  // 送信待ちをまとめて送る（電波がない・フォーム未設定なら何もしない）。送れた数を返す
  async function flush(state) {
    const s = data(state);
    if (!configured() || !navigator.onLine || !s.queue.length) return 0;
    let sent = 0;
    while (s.queue.length) {
      try { await post(s.queue[0]); } catch (err) { break; }
      s.queue.shift(); sent++;
    }
    return sent;
  }

  function clear(state) {
    const s = data(state);
    s.list = []; s.queue = [];
  }

  const thanks = n => THANKS[n % THANKS.length];

  return { FORM, LEVELS, GAP_MIN, configured, data, waitMin, record, flush, clear, thanks, stamp };
})();
