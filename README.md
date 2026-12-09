# 穴場さんぽ（デモ版）

**混む前に、穴場へ。** 混雑を避けて穴場を楽しむ旅アプリのデモです。
スマホのブラウザで動くWebアプリ（PWA）として作っています。

> ⚠ このデモの混雑予想は**仮のデータ**で作った見本です。実際の混雑とは関係ありません。

## デモでできること

| 画面 | 内容 | 対応する機能 |
|---|---|---|
| ホーム | 有名スポットの混雑予想と「代わりの穴場（徒歩○分）」、空いていそうな穴場の一覧、見る時間の切り替え | 機能6・機能4 |
| スポット詳細 | 2週間の混雑カレンダー、日付を押すと時間帯別の予想、状況で切り替わる注意文、Googleマップへのリンク | 機能6 |
| マップ | 国土地理院の地図に、混雑予想つきでスポットを表示 | 機能4 |
| カメラ | キャラ（仮名：あなぽ）と一緒に撮影、穴場・空いている時間で多く成長、限定衣装、共有・保存 | 機能2 |
| 設定 | 文字の大きさ、キャラ機能のON/OFF、アプリ名の表示、データ削除、出典 | 共通ルール |

- 地域パックは「鎌倉」1地域だけ（`data/kamakura.js`）。
- 一度開くと、電波がなくてもアプリ本体と、見たことのある地図が表示できます。
- データはスマホの中だけに保存します（デモでは localStorage。製品版は IndexedDB の予定）。

## まだ入っていないもの（デモの範囲外）
- 天気の補正、実データによる混雑予想
- 不正防止の画像ハッシュ、歩いた距離の記録、旅のまとめカード
- 機能1（持ち物）、機能3（機嫌）、機能7（ミニゲーム）、機能8（予約管理）

## パソコンで動かす方法
カメラや位置情報は `https://` か `localhost` でしか動かないため、ファイルをダブルクリックではなく、次のようにして開きます。

```
cd traveler
python -m http.server 8000
```
ブラウザで http://localhost:8000 を開きます。

## 公開する方法（GitHub Pages）
リポジトリの Settings → Pages → Branch を `main` / `(root)` にして保存します。
数分後に `https://kdt26aie40005-oss.github.io/traveler/` で開けます。
※無料プランの GitHub Pages はリポジトリを公開する必要があります（コードやキャラ画像が見られます）。

## フォルダ構成
```
index.html          画面の骨組み
css/style.css       見た目
js/app.js           画面の動き
js/crowd.js         混雑予想の計算
js/chara.js         キャラの絵と成長、保存
data/kamakura.js    地域パック（鎌倉・デモ用）
sw.js               電波なしで動かす仕組み
tools/osm_import.py OpenStreetMapからスポットを取り込んで地域パックに足す（開発者のPCで実行）
manifest.webmanifest / icons/   ホーム画面に追加するための設定とアイコン
```

## スポットの取り込み（OpenStreetMap）
手で作ったスポット（有名所など）はそのまま残し、OpenStreetMapからお寺・神社（Wikipediaに記事のあるもの）・美術館・展望地・史跡などを足します。
```
python tools/osm_import.py data/packs/kamakura.json
```
- 取り込んだスポットには `"src": "osm"` が付き、実行するたびに作り直されます。
- 営業時間が分からないものは目安の時間を入れ、`"hoursGuess": true`（画面では「未確認」）にします。この場合、閉まっている時間の成長の判定はしません。
- 実行後、`data/packs/index.json` のスポット数・大きさ・日付を合わせて直します。

## 出典
- 地図：[国土地理院 地理院タイル](https://maps.gsi.go.jp/development/ichiran.html)
- 地図ライブラリ：[Leaflet](https://leafletjs.com/)（BSD-2-Clause）
- スポットの名前・位置：[© OpenStreetMap contributors](https://www.openstreetmap.org/copyright)（ODbL）
