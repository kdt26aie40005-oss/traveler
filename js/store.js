// データの保存（スマホの中のIndexedDBに保存。外部には送らない）
// - state：キャラの成長・設定など（1件）
// - trips / photos：旅の記録・写真の縮小版（機能4）
// - packs：地域パック（機能5。バックアップの対象外。消えても再ダウンロードで戻せる）
const Store = (() => {
  const DB_NAME = "anaba-sanpo";
  const DB_VER = 2;   // 2：地域パック（packs）を追加
  const OLD_KEY = "anaba-sanpo-demo";   // 0.1までのlocalStorageの保存先（引っ越し用）
  const DEF = {
    exp: 0, photos: 0, costumes: [], wearing: null, lastShot: {}, camChara: null, lastFix: null, hashes: [], flags: {}, nightIdx: 0, persona: null, prep: null,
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
        if (!d.objectStoreNames.contains("packs")) d.createObjectStore("packs", { keyPath: "id" });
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

  const blobToDataURL = b => new Promise(res => {
    if (!(b instanceof Blob)) return res(null);
    const r = new FileReader(); r.onload = () => res(r.result); r.onerror = () => res(null); r.readAsDataURL(b);
  });

  async function exportData() {
    await flush();
    return {
      app: APP_ID, format: FORMAT, exportedAt: new Date().toISOString(),
      state: mem,
      trips: db ? await getAll("trips") : [...memTrips.values()],
      // 写真（Blob）はそのままではファイルに書けないので、文字（data URL）に変換する
      photos: await Promise.all((db ? await getAll("photos") : [...memPhotos.values()])
        .map(async p => ({ ...p, blob: undefined, data: await blobToDataURL(p.blob) })))
    };
  }

  // 読み込んだファイルが、このアプリのバックアップか確かめてから入れ替える
  async function importData(obj) {
    if (!obj || obj.app !== APP_ID || typeof obj.state !== "object") throw new Error("このアプリのバックアップファイルではありません");
    if (obj.format > FORMAT) throw new Error("新しい版のアプリで作られたファイルです。アプリを最新にしてから読み込んでください");
    mem = fill(obj.state);
    const photos = await Promise.all((obj.photos || []).map(async x => {
      const { data, ...rest } = x;
      return data ? { ...rest, blob: await (await fetch(data)).blob() } : rest;
    }));
    if (db) await tx(["kv", "trips", "photos"], "readwrite", t => {
      ["kv", "trips", "photos"].forEach(n => t.objectStore(n).clear());
      t.objectStore("kv").put(mem, "state");
      (obj.trips || []).forEach(x => t.objectStore("trips").put(x));
      photos.forEach(x => t.objectStore("photos").put(x));
    });
    return mem;
  }

  // ---------- 旅の記録（trips）と写真の縮小版（photos） ----------
  // IndexedDBが使えない環境では、画面を閉じるまでメモリに保持
  const memTrips = new Map(), memPhotos = new Map();
  async function getTrip(id) {
    if (!db) return memTrips.get(id) || null;
    return (await tx(["trips"], "readonly", t => t.objectStore("trips").get(id))) || null;
  }
  async function putTrip(trip) {
    if (!db) { memTrips.set(trip.id, trip); return; }
    await tx(["trips"], "readwrite", t => { t.objectStore("trips").put(trip); });
  }
  async function listTrips() {
    const all = db ? await getAll("trips") : [...memTrips.values()];
    return all.sort((a, b) => b.id.localeCompare(a.id));   // 新しい旅が先
  }
  async function putPhoto(photo) {
    if (!db) { memPhotos.set(photo.id, photo); return; }
    await tx(["photos"], "readwrite", t => { t.objectStore("photos").put(photo); });
  }
  async function tripPhotos(tripId) {
    const all = db ? await getAll("photos") : [...memPhotos.values()];
    return all.filter(p => p.tripId === tripId).sort((a, b) => a.t - b.t);
  }
  // 旅ごとの削除（その旅の写真も消す）
  async function deleteTrip(id) {
    if (!db) {
      memTrips.delete(id);
      [...memPhotos.values()].filter(p => p.tripId === id).forEach(p => memPhotos.delete(p.id));
      return;
    }
    const ids = (await tripPhotos(id)).map(p => p.id);
    await tx(["trips", "photos"], "readwrite", t => {
      t.objectStore("trips").delete(id);
      ids.forEach(pid => t.objectStore("photos").delete(pid));
    });
  }

  // ---------- 地域パック ----------
  const memPacks = new Map();
  async function listPacks() { return db ? getAll("packs") : [...memPacks.values()]; }
  async function putPack(pack) {
    if (!db) { memPacks.set(pack.id, pack); return; }
    await tx(["packs"], "readwrite", t => { t.objectStore("packs").put(pack); });
  }
  async function deletePack(id) {
    if (!db) { memPacks.delete(id); return; }
    await tx(["packs"], "readwrite", t => { t.objectStore("packs").delete(id); });
  }

  // ブラウザに「容量が足りなくてもこのデータは消さないで」と頼む（Androidで有効。iPhoneはホーム画面に追加が必要）
  async function protect() {
    try {
      if (!navigator.storage?.persist) return false;
      return (await navigator.storage.persisted()) || (await navigator.storage.persist());
    } catch (e) { return false; }
  }

  return {
    load, save, flush, reset, exportData, importData, protect,
    getTrip, putTrip, listTrips, putPhoto, tripPhotos, deleteTrip,
    listPacks, putPack, deletePack,
    get available() { return !!db; }
  };
})();
