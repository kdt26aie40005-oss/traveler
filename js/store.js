// データの保存（スマホの中のIndexedDBに保存。外部には送らない）
// - state：キャラの成長・設定など（1件）
// - trips / photos：旅の記録・写真（機能4で使う。入れ物だけ先に用意）
const Store = (() => {
  const DB_NAME = "anaba-sanpo";
  const DB_VER = 1;
  const OLD_KEY = "anaba-sanpo-demo";   // 0.1までのlocalStorageの保存先（引っ越し用）
  const DEF = {
    exp: 0, photos: 0, costumes: [], wearing: null, lastShot: {}, camChara: null, lastFix: null, hashes: [], flags: {}, nightIdx: 0, persona: null,
    settings: { fontScale: 1, logo: true, mapStyle: "pale", useGeo: null, features: { chara: true } }
  };
  let mem = null, db = null, timer = null;

  // 足りない項目を初期値で埋める（古い版のデータでも動くように）
  function fill(data) {
    const s = Object.assign(structuredClone(DEF), data || {});
    s.settings = Object.assign(structuredClone(DEF.settings), s.settings);
    s.settings.features = Object.assign(structuredClone(DEF.settings.features), s.settings.features);
    // 0.1の「キャラ機能を使う」（settings.chara）を、機能のON/OFFに引っ越す
    if ("chara" in s.settings) { s.settings.features.chara = s.settings.chara; delete s.settings.chara; }
    return s;
  }

  function open() {
    return new Promise((res, rej) => {
      if (!("indexedDB" in self)) return rej(new Error("no indexedDB"));
      // 応答がないまま止まる環境があるため、5秒で諦めて画面を出す
      setTimeout(() => rej(new Error("indexedDB timeout")), 5000);
      const req = indexedDB.open(DB_NAME, DB_VER);
      req.onupgradeneeded = () => {
        const d = req.result;
        if (!d.objectStoreNames.contains("kv")) d.createObjectStore("kv");
        if (!d.objectStoreNames.contains("trips")) d.createObjectStore("trips", { keyPath: "id" });
        if (!d.objectStoreNames.contains("photos")) d.createObjectStore("photos", { keyPath: "id" });
      };
      req.onsuccess = () => res(req.result);
      req.onerror = () => rej(req.error);
    });
  }

  // IndexedDBの読み書きを、待てる形（Promise）にする
  function tx(stores, mode, fn) {
    return new Promise((res, rej) => {
      const t = db.transaction(stores, mode);
      const out = fn(t);
      t.oncomplete = () => res(out && "result" in out ? out.result : out);
      t.onerror = () => rej(t.error);
      t.onabort = () => rej(t.error);
    });
  }
  const getAll = name => tx([name], "readonly", t => t.objectStore(name).getAll());

  async function load() {
    if (mem) return mem;
    try {
      db = await open();
      let data = await tx(["kv"], "readonly", t => t.objectStore("kv").get("state"));
      if (!data) {
        // 初めてIndexedDBを使うとき：0.1のデータがあれば引っ越す
        try { data = JSON.parse(localStorage.getItem(OLD_KEY) || "null"); } catch (e) { data = null; }
        mem = fill(data);
        await tx(["kv"], "readwrite", t => t.objectStore("kv").put(mem, "state"));
        try { localStorage.removeItem(OLD_KEY); } catch (e) {}
      } else mem = fill(data);
    } catch (e) {
      // IndexedDBが使えない環境（一部のプライベートブラウズなど）：画面を閉じるまで保持
      db = null;
      mem = fill(null);
    }
    return mem;
  }

  // 保存は少しまとめてから行う（連続で押しても書き込みは1回）
  function save() {
    clearTimeout(timer);
    timer = setTimeout(flush, 200);
  }
  function flush() {
    clearTimeout(timer);
    if (!db || !mem) return Promise.resolve();
    return tx(["kv"], "readwrite", t => t.objectStore("kv").put(mem, "state")).catch(() => {});
  }
  // 画面を閉じる・切り替えるときは、待たずにすぐ保存
  document.addEventListener("visibilitychange", () => { if (document.hidden) flush(); });

  // すべて消す
  async function reset() {
    clearTimeout(timer);
    mem = fill(null);
    if (db) await tx(["kv", "trips", "photos"], "readwrite", t => {
      ["kv", "trips", "photos"].forEach(n => t.objectStore(n).clear());
      t.objectStore("kv").put(mem, "state");
    });
    return mem;
  }

  // ---------- バックアップ（ファイルへの書き出し・読み込み） ----------
  const APP_ID = "anaba-sanpo";
  const FORMAT = 1;

  async function exportData() {
    await flush();
    return {
      app: APP_ID, format: FORMAT, exportedAt: new Date().toISOString(),
      state: mem,
      trips: db ? await getAll("trips") : [],
      photos: db ? await getAll("photos") : []
    };
  }

  // 読み込んだファイルが、このアプリのバックアップか確かめてから入れ替える
  async function importData(obj) {
    if (!obj || obj.app !== APP_ID || typeof obj.state !== "object") throw new Error("このアプリのバックアップファイルではありません");
    if (obj.format > FORMAT) throw new Error("新しい版のアプリで作られたファイルです。アプリを最新にしてから読み込んでください");
    mem = fill(obj.state);
    if (db) await tx(["kv", "trips", "photos"], "readwrite", t => {
      ["kv", "trips", "photos"].forEach(n => t.objectStore(n).clear());
      t.objectStore("kv").put(mem, "state");
      (obj.trips || []).forEach(x => t.objectStore("trips").put(x));
      (obj.photos || []).forEach(x => t.objectStore("photos").put(x));
    });
    return mem;
  }

  // ブラウザに「容量が足りなくてもこのデータは消さないで」と頼む（Androidで有効。iPhoneはホーム画面に追加が必要）
  async function protect() {
    try {
      if (!navigator.storage?.persist) return false;
      return (await navigator.storage.persisted()) || (await navigator.storage.persist());
    } catch (e) { return false; }
  }

  return { load, save, flush, reset, exportData, importData, protect, get available() { return !!db; } };
})();
