# サンプル測定データで学ぶ湿り空気線図

サンプルCSVを使い、会議室の温湿度がどの着衣量で快適か、どの測定点で結露の可能性があるかを確認します。最後に、屋外の測定点を推定WBGTで色分けします。図と判定結果は `tutorial-output` に保存します。

## 1. 準備する

WindowsのPowerShellで、`psychrometric_chart.py` と `requirements.txt` があるフォルダーを開きます。

```powershell
python -m venv .venv
$Python = './.venv/Scripts/python.exe'
& $Python -m pip install -r requirements.txt
$Font = 'C:/Windows/Fonts/NotoSansJP-VF.ttf'
```

`$Font` には手元にある日本語フォントのパスを指定します。MacやLinuxでは環境を `python3 -m venv .venv` で作成し、PowerShell例の `& $Python` を `./.venv/bin/python` に置き換えてください。`--font` にはその環境の日本語フォントのパスを渡します。

## 2. 1点をプロットして線図を読む

乾球温度24 ℃、相対湿度50 %の点をプロットします。`--point` の引数は温度、相対湿度の順です。

```powershell
& $Python psychrometric_chart.py --point 24 50 --font $Font --output tutorial-output/01-point.svg
```

`01-point.svg` を開き、赤い点を探します。乾球温度は斜めの温度線、相対湿度は曲線で読み取ります。右軸の重量絶対湿度は約 **0.0093 kg/kg(DA)** で、乾き空気1 kgあたりの水蒸気量にすると約 **9.3 g** です。以降の画像は、各コマンドと同じ条件で出力したPNGです。

![乾球温度24 ℃、相対湿度50 %の赤い点を示した湿り空気線図](examples/images/01-point.png)

## 3. 会議室の快適範囲と露点を確認する

[サンプルCSV](examples/measurements.csv)には会議室と屋外の架空の測定値が入っています。列は `timestamp`（日時）、`location`（場所）、`temperature_c`（乾球温度 ℃）、`rh_percent`（相対湿度 %）です。

```powershell
& $Python psychrometric_chart.py --csv examples/measurements.csv --location 会議室 --start 2026-07-24 --end 2026-07-25 --overlay comfort --clo 0.75 --surface-temperature 17 --font $Font --output tutorial-output/02-comfort.svg --results-csv tutorial-output/02-comfort.csv
```

`--start` は指定日時を含み、`--end` は指定日時を含みません。ここでは7月24日の会議室の測定5件を表示します。うち2件は温湿度が同じなので、図では重なります。図の青は1.0 clo、緑は0.5 clo、破線の輪郭は補間した0.75 cloの快適範囲です。水平の点線は図式法の上限 **12 g/kg(DA)** を示します。

![会議室の測定値とASHRAE図式法の着衣量別の快適範囲、重量絶対湿度12 g/kgの上限線](examples/images/02-comfort.png)

`02-comfort.csv` の `classification` を開き、次の3行を照合します。

| 時刻 | 温湿度 | 図式法による判定 |
|---|---|---|
| 09:00 | 22 ℃、50 % | 快適 1 clo |
| 11:00 | 26.5 ℃、45 % | 快適 0.5 clo |
| 13:00 | 28 ℃、80 % | 図式法の適用外 |

13:00の露点は約 **24.2 ℃** です。この例で仮定した表面温度17 ℃は露点を下回るので、`condensation_possible` は `1` になります。手元のデータでは、調べたい表面の温度を `--surface-temperature` に指定します。

同じコマンドに `--show` を足すと、GUIで点にカーソルを合わせて日時・場所・露点・判定を確認できます。PNGやSVGを開く場合は、対応する日時や判定を結果CSVで確認できます。

## 4. 着衣量を変えて同じ点を比較する

図式法の湿度上限を超えた点も含め、ASHRAEの解析法で判定します。左を0.5 clo、右を1.0 cloに設定し、その他の条件をそろえます。`--density` を使うと、近くに集まった測定点を六角形ごとの件数で表示できます。11:00と12:00の測定値は同じ温湿度なので、図では1つの六角形に2件が集まります。

```powershell
& $Python psychrometric_chart.py --csv examples/measurements.csv --location 会議室 --start 2026-07-24 --end 2026-07-25 --overlay comfort-analytical --clo 0.5 --compare-clo 1.0 --density --font $Font --output tutorial-output/03-comparison.svg --results-csv tutorial-output/03-comparison.csv
```

左右で緑の快適範囲が移動します。同じ測定点について、CSVの `indicator_value` と `comparison_indicator_value` で左右のPMVを、`classification` と `comparison_classification` で判定を比較できます。快適範囲は **−0.5 < PMV < +0.5** です。放射の条件を比較する場合は、右側の固定平均放射温度を `--compare-radiant-temperature` で指定できます。

[![左に0.5 clo、右に1.0 cloの解析法による快適範囲を表示し、同じ測定点を六角形の密度で重ねた比較図](examples/images/03-comparison.png)](examples/images/03-comparison.png)

## 5. 屋外の点を推定WBGTで確認する

屋外の2点に日射ありの式を適用し、黒球温度が乾球温度より5 ℃高いと仮定します。

```powershell
& $Python psychrometric_chart.py --csv examples/measurements.csv --location 屋外 --overlay wbgt --direct-sun --globe-offset 5 --font $Font --output tutorial-output/04-wbgt.svg --results-csv tutorial-output/04-wbgt.csv
```

14:00の34 ℃、50 %の点は、推定WBGTが約 **28.9 ℃** で「厳重警戒」に該当します。ここでのWBGTは、温湿度と気圧から通風湿球温度を求め、自然湿球温度の代わりに使った参考値です。現場の熱ストレスを評価するときは、その地点で測定したWBGTを使います。

![日射ありの推定WBGTを5区分で色分けし、屋外の測定点2点を重ねた湿り空気線図](examples/images/04-wbgt.png)

## 6. 自分の測定CSVで試す

`--csv` を手元のUTF-8 CSVに差し替えます。温度と湿度だけなら `temperature_c` と `rh_percent` の2列から始められます。日時や場所で絞り込む場合は、対応する列と引数を追加します。線図の描画範囲を外れた測定行は、結果CSVの `chart_visible` が `0` になります。

入力条件や引数の詳細は[README](README.md)で確認できます。
