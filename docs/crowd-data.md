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
| level | どちらか | 混雑度 1〜5（1＝ガラガラ、3＝普通、5＝とても混んでいる） | 4 |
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
回答は、送信をONにした人の分だけGoogleフォームに届きます（現在地・名前は送りません。近くにいるときだけ答えられます）。

### フォームの準備（最初に1回だけ）
1. 開発者のGoogleアカウントでGoogleフォームを作り、次の名前で「記述式」の質問を8つ作る：
   `region`・`spot`・`datetime`・`level`・`weather`・`temp`・`pred`・`version`
2. 「回答」タブで、スプレッドシートにつなぐ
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
4. `data/packs/index.json` の version を変えて push する → 予測が新しくなる → また回答が集まる、をくり返して精度を上げる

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
