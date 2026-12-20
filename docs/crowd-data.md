# 混雑予測のデータの用意と学習のしかた

混雑予測（試作）は、**開発者のPCでデータから学習 → 学習結果を地域パックに入れる → スマホは計算するだけ** という仕組みです。
LLMなどのAIは使いません。学習結果は数字の表（鎌倉19か所で約9KB）なので、電波がなくても、どのスマホでも一瞬で動きます。

## 1. データを置く場所

```
private-data/（地域名）/observations.csv
```

`private-data/` フォルダは **GitHubに上がらない設定**（`.gitignore`）にしてあります。
お店などから借りたデータは、許可なく公開しないでください。地域パックに入るのは、学習した結果の数字だけです。

## 2. CSVの形（Excelで作って「CSV UTF-8」で保存）

> **⚠ Excelでふつうの「CSV」として保存すると、日本語（天気など）が「?」に化けます。**
> 「CSV UTF-8（コンマ区切り）」で保存するか、**Excelのファイル（.xlsx）のまま**置いてください。
> .xlsx は次のようにしてCSVに直せます（日付も「2026-11-03 14:00」の形にそろいます）。
>
> ```
> python tools/xlsx_to_csv.py private-data/kobe/観測.xlsx private-data/kobe/観測.utf8.csv
> ```

1行目は見出しにして、次の列を作ります。使わない列は空欄でかまいません。

| 列の名前 | 必須 | 書き方 | 例 |
|---|---|---|---|
| spot | ○ | 地域パックのスポットの id、または名前（地域パックと同じ書き方） | hachimangu／鶴岡八幡宮 |
| datetime | ○ | 日付と時刻（分は無視して「○時台」として使います） | 2026-11-03 14:00 |
| level | どちらか | 混雑度 1〜5（1＝とても空いている、3＝普通、5＝とても混んでいる） | 4 |
| count | どちらか | 人数（数えた人数・入場者数など） | 120 |
| weather |  | 晴れ／くもり／雨／雪 | 雨 |
| temp |  | 気温（℃） | 12.5 |
| event |  | お祭りやイベントの日なら 1（**学習から外します**） | 1 |

```
spot,datetime,level,count,weather,temp,event
鶴岡八幡宮,2026-11-03 14:00,5,,晴れ,18.2,
hachimangu,2026-11-04 10:00,,85,雨,,
```

- **level と count はどちらか片方でOK**です。count（人数）の場合は、スポットごとに「多い日（上位5%）」を最大として0〜1に直します。
- 学習に使うのは **6時〜21時台** です。
- 1日に何回でも、何日分でもかまいません。**1スポットあたり30行以上**あると、そのスポット専用の予測になります。少ないスポットや、データのないスポットは、同じ種類（お寺・神社など）の平均から推定します。

### 天気を別のファイルで足す（任意）

観測データに天気がないときは、気象庁の「過去の気象データ・ダウンロード」などから、次の形のCSVを作って一緒に渡せます。

```
date,hour,weather,temp
2026-11-03,14,晴れ,18.2
```

## 3. 学習する

作業フォルダ（traveler）で、次を実行します。

```
python tools/train_crowd.py data/packs/kamakura.json private-data/kamakura/observations.csv
python tools/train_crowd.py data/packs/kamakura.json private-data/kamakura/observations.csv --weather private-data/kamakura/weather.csv
```

実行すると、次のことが表示されます。

- 読み込んだ行数と、外した行（イベントの日・日時が読めない・地域パックにないスポットなど）
- **当たり具合のテスト**：日付の新しい2割を取っておき、残りで学習して当てられるか試した結果。
  「スポットの平均だけで当てた場合」より高くないときは、データを増やすか中身を確かめてください。

そのあと `data/packs/index.json` の `version` を変えて push すると、スマホに「地域パックに新しい版があります」と出ます。

## 4. 見本データで試す

本物のデータがなくても、仕組みが動くか試せます（作り物のデータなので、画面に「見本」と注意が出ます）。

```
python tools/make_sample_data.py data/packs/kamakura.json private-data/kamakura/sample_observations.csv
python tools/train_crowd.py data/packs/kamakura.json private-data/kamakura/sample_observations.csv --sample
```

## 5. 混雑アンケートの回答を学習に使う

アプリのスポットの詳細には「いまの混み具合を教えてください」（5段階）があります。
混み具合を押すと、その時点で記録され、次の画面で「過ごしやすさ（快適度）」を任意で聞きます（飛ばしても、画面を閉じても、混み具合の回答は残ります）。
回答は、送信をONにした人の分だけGoogleフォームに届きます（現在地・名前・端末の識別番号は送りません。近くにいるときだけ答えられます）。

- 混み具合：1＝とても空いている／2＝空いている／3＝普通／4＝混んでいる／5＝とても混んでいる（値は v0.17.1 までと同じ）
- 快適度（任意）：1＝とても過ごしにくい／2＝過ごしにくい／3＝普通／4＝快適／5＝とても快適。答えなかったときは空欄
- 日時は日本時間（スマホの時計の地域設定によらない）
- schema：1＝古い形（快適度なし。v0.17.1 まで）、2＝快適度あり（v0.18.0 から）

### 開発版の試験モード（v0.18.1 から）

開発版（`js/app.js` の `RELEASE = false`）を、パソコンの中（アドレスが `localhost`・`127.0.0.1`・`[::1]`）で開いたときだけ、設定の「開発用：アンケートの試験モード」で、本物の現在地の代わりに試験用の位置（近く／遠い／誤差が大きい／ブラウザで拒否／位置が取れない）を選べます。

- 距離（150m）と誤差（100m）の判定は本物と同じ処理を通ります（制限を外すわけではありません）。
- 試験の回答はスマホの中の試験用の記録（最大10件）にだけ入り、**送信されず、本物の回答の記録・送信待ち・60分の間隔・撮影後のカードにも入りません**。Googleフォームにも届かないので、集計に混ざることはありません。
- 読み込み直すとOFFに戻ります。公開サイト（github.io。今は `RELEASE = false` のまま公開しています）と、`RELEASE = true` の版では表示されず、使えません。スマホの実機でも使えないので、実機では本物の現在地で確かめます。
- デモ用の「撮影場所と時刻を選ぶ」を使っている間は、アンケートを出さず、記録も送信もしない

### フォームの準備（最初に1回だけ）
1. 開発者のGoogleアカウントでGoogleフォームを作り、次の名前で「記述式」の質問を10個作る：
   `region`・`spot`・`datetime`・`level`・`weather`・`temp`・`pred`・`version`・`comfort`・`schema`
   （前の形のフォームに `comfort`・`schema` を足した場合も、古い回答はそのまま読めます）
2. 「回答」タブで、スプレッドシートにつなぐ。スプレッドシートの「ファイル → 設定 → タイムゾーン」が「(GMT+09:00) 東京」になっているか確かめる
   （タイムスタンプを日本時間として読むため。※実際のフォームではまだ確かめていません）
3. 「事前入力したURLを取得」で、各質問の `entry.数字` を調べる
4. `js/survey.js` の `FORM` に、フォームのURLと entry 番号を書き込む

### 回答を学習する
1. 回答のスプレッドシートを「ファイル → ダウンロード → Microsoft Excel（.xlsx）」で保存し、`private-data/` に置く
2. 地域ごとに学習用のCSVに直す（二重送信・ほかの地域の回答は外し、**その時のアプリの予測がどれくらい当たっていたか**も表示）
   ```
   python tools/survey_to_csv.py private-data/survey.xlsx kobe-sannomiya private-data/kobe/survey_observations.csv
   ```
3. ほかの観測データと一緒に学習する（CSVはいくつでも並べられる）
   ```
   python tools/train_crowd.py data/packs/kobe.json private-data/kobe/観測.csv private-data/kobe/survey_observations.csv
   ```
   統一形式（次の節）の `private-data/crowd/survey_responses.csv` をそのまま渡すこともできます（そのパックの回答で、status=valid の行だけを使います）。
4. `data/packs/index.json` の version を変えて push する → 予測が新しくなる → また回答が集まる、をくり返して精度を上げる

### 統一形式に直す（新しい混雑評価のため）
設計書（第4版）の「アンケートの個別回答」の形にします。全地域の回答が1つのファイルに入ります。

```
python tools/survey_to_csv.py private-data/survey.xlsx --unified
python tools/survey_to_csv.py private-data/survey.xlsx kobe-sannomiya private-data/kobe/survey_observations.csv --unified   … 学習用と両方
```

できるファイル（どれも `private-data/crowd/`。GitHubには上がりません）：

| ファイル | 中身 |
|---|---|
| survey_responses.csv | 1回答1行。列：response_id, received_at, schema, app_version, pack_id, spot_key, visited_at, day_type, time_band, season, is_holiday, is_event, crowd, comfort, weather, temp, pred, status, exclude_reason |
| survey_flags.csv | 不自然な回答の印（response_id, flag, detail）。変換のたびに作り直す |
| survey_ids.csv | response_id の記録（下の「response_id の記録」） |

- `day_type`（wd／off）・`time_band`（am／day／pm／out）・`season`・`is_holiday`・`is_event` は、`visited_at` と `crowd/holidays.csv`・`crowd/events.csv` から計算します。
  祝日表の期間の外の日は、`is_holiday` を空欄（祝日未確認）にします。祝日表を足して変換し直すと埋まります。
- **外す回答（status=excluded）は次の5つだけ**です。消さずに残し、`exclude_reason` に理由を書きます。
  | exclude_reason | 意味 |
  |---|---|
  | crowd_not_number | 混雑度が数字でない |
  | crowd_out_of_range | 混雑度が1〜5の整数でない |
  | visited_at_unreadable | 日時が読めない |
  | spot_unknown | スポットが地域パックにない（`pack_id/spot` が今のパックと照らし合わない） |
  | duplicate:S-… | まったく同じ回答（10問すべて同じ）の二重送信。`:` の後は最初の回答の response_id |
- **不自然な回答は外しません**。status=valid のまま `survey_flags.csv` に印を付けます。管理者が確かめるまで、段階4の集計には使いません。基準はどれも仮の値です。
  | flag | 意味 |
  |---|---|
  | burst | 同じスポットへ10分に5件以上 |
  | even_interval | 同じスポットへの回答が4件続けて、±2秒の等間隔で届いた |
  | closed | スポットの営業時間の目安の外（自然・通りは除く） |
  | outlier | 同じスポット・同じ日・同じ時間帯のほかの回答（2件以上）の中央値と3段階以上違う |
  | missing_version／unknown_version | アプリの版がない／存在しない版（今の版より新しいなど） |
  | schema_mismatch／schema_invalid | schema と版・快適度が合わない／schema が1・2以外 |
  | comfort_invalid | 快適度が1〜5の整数でない（空欄として扱う） |
  | pred_invalid・temp_invalid・weather_unknown | アプリが送らない形の値 |
  | missing_received_at／visited_after_received | タイムスタンプがない／回答の日時が届いた日時より後 |
- 端末の識別番号を集めないので、「同じ人が人の移動できない速さで、離れたスポットに答えた」ことは見分けられません（この検知は作りません）。

### response_id の記録（survey_ids.csv）
- response_id は `S-年-6けたの連番`（例：S-2027-000001）。年は届いた年です。
- 回答の中身（タイムスタンプ＋10問の答え）から作った鍵と番号の組を `private-data/crowd/survey_ids.csv` に記録し、何度変換しても同じ回答には同じ番号を付けます。
  スプレッドシートの回答を消したり直したりすると、その回答には新しい番号が付きます。
- 新しい番号を足すときは、書き換える前の `survey_ids.csv` を `private-data/crowd/backup/survey_ids-日時.csv` に写します。
- **このファイルは GitHub に上がらない**ので、Eドライブ（`E:\traveler-private-data\crowd\`）にも写しておいてください。
- 戻し方：`private-data/crowd/backup/` の中から戻したい日時のファイルを選び、`private-data/crowd/survey_ids.csv` という名前でコピーしてから、もう一度変換します。
  ファイルをなくした場合は、変換し直すと番号が1から付け直されます（前に付けた番号とは合わなくなります）。

### 祝日表
祝日は `crowd/holidays.csv` の1か所で管理します。`js/crowd.js` と `tools/train_crowd.py` の祝日表は、そこから自動で作ります（手で直さない）。

```
python tools/crowd/gen_holidays.py --check   … 違いを表示するだけ
python tools/crowd/gen_holidays.py --write   … js/crowd.js と tools/train_crowd.py を書き換える
```

## 6. しくみ（足し算のモデル）

```
混み具合（0〜1）＝ スポットのふだんの混み具合
                ＋ 時間帯の山（平日／土日祝で別）
                ＋ 月の影響
                ＋ 雨の影響（スポットの種類ごと。外の場所は雨で空き、美術館は混む、など）
                ＋ 気温の影響
```

- データが少ないところほど平均に寄せて、極端な予測にならないようにしています。
- 画面には「土日・祝日の12時台は、ふだんより混みやすい」「雨の予報で、人が減りやすい」のように、**予測の理由**を出します。
- 天気は、スマホが Open-Meteo の時間ごとの予報を取得して使います（送るのは地域の中心のおおよその位置と日付だけ）。電波がないときは、天気の影響を入れずに予測します。
- 公開・販売するときは、天気予報の入手先を気象庁のデータに差し替える必要があります（`js/prep.js` の PROVIDERS）。

## 注意

- 予測は確実ではありません。画面にも「お祭りやイベントの日は外れます」と出しています。
- この機能は**後の版で使う予定の試作**です。`js/app.js` の `RELEASE` を true にすると画面から消えます。
- Googleマップの混雑データは、規約上取り込めません。データに使わないでください。
- 外部の情報（統計・写真・口コミ・公式情報）の取り込みは [crowd-import.md](crowd-import.md)（段階3a：模擬データでの練習）。
- 集計は [crowd-aggregate.md](crowd-aggregate.md)（段階4a）、アンケートと外部情報を合わせた混雑の評価は [crowd-evaluation.md](crowd-evaluation.md)（段階4b：開発用）。
