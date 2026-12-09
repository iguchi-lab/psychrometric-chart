# Psychrometric Chart

Pythonで湿り空気線図（h-x線図）をSVGまたはPNGとして作成します。

はじめて使う場合は、[サンプル測定データで学ぶ湿り空気線図](TUTORIAL.md)を参照してください。

## 主な機能

- 気圧をkPa単位で指定
- 0℃未満の飽和水蒸気圧を水面基準または氷面基準から選択
- 斜交座標上の乾球温度、相対湿度、重量絶対湿度、比エンタルピーを描画
- 比エンタルピー線を飽和線から比エンタルピー軸まで補助破線で延長
- 任意の日本語フォントを指定可能
- WBGTの推定区分とASHRAEの快適範囲を色分けし、指定した温湿度点に判定を表示

0℃未満はデフォルトで水面基準です。`--subzero-surface ice` を指定した場合だけ、0℃未満を氷面基準に切り替えます。

## セットアップ

```bash
python -m venv .venv
python -m pip install -r requirements.txt
```

## 使用方法

標準大気圧、水面基準でSVGを作成します。

```bash
python psychrometric_chart.py
```

気圧84 kPa、0℃未満を氷面基準にします。

```bash
python psychrometric_chart.py \
  --pressure 84 \
  --subzero-surface ice \
  --output chart-84kpa-ice.svg
```

Google Colab上でMSゴシックを指定する例です。

```bash
python psychrometric_chart.py \
  --font "/content/drive/MyDrive/Colab Notebooks/font/msgothic.ttc" \
  --output psychrometric_chart.svg \
  --show
```

引数一覧は次のコマンドで確認できます。

```bash
python psychrometric_chart.py --help
```

### WBGT・快適範囲の色分け

`--overlay wbgt` は推定WBGTを環境省の表示区分に沿って 21、25、28、31 ℃ で色分けします。黒球温度は既定で各点の乾球温度と等しく、`--globe-offset` では乾球温度との差、`--globe-temperature` では固定値を指定できます。日射ありの式には `--direct-sun` を指定します。

屋内で日射がなく、黒球温度を乾球温度と等しいと仮定できる場合は `--indoor` を使用します。Python APIでは `ChartConfig(overlay="wbgt")` が同じ計算条件です。屋内の放射熱を黒球温度に反映させる場合は、`--overlay wbgt` と黒球温度の設定を使います。

```bash
python psychrometric_chart.py --indoor --point 28 80 --output chart-wbgt-indoor.svg
```

```bash
python psychrometric_chart.py --overlay wbgt --direct-sun --globe-offset 5 \
  --point 28 60 --point 34 50 --output chart-wbgt.svg
```

図中のWBGTは、設定気圧と温湿度から求めた通風湿球温度を自然湿球温度の代わりに用いた参考推定値です。日射や風が自然湿球温度に及ぼす影響はモデル化していません。実際の熱ストレスの評価には、対象地点の自然湿球温度と黒球温度を測定したWBGTを使用してください。

- [環境省のWBGT表示区分](https://www.wbgt.env.go.jp/wbgt_data.php)
- [OSHAのWBGT算出式](https://www.osha.gov/otm/section-3-health-hazards/chapter-4)
- [WMOの通風湿球式](https://etrp.wmo.int/pluginfile.php/97653/mod_folder/content/0/Training%20Material/5_2_Humidity%20Part%202%20Technology.pdf#page=23)

`--overlay comfort` は ANSI/ASHRAE Standard 55-2013（製品コード D-86179）§5.3.1 の図式法を表示します。低風速時の作用温度の境界を図5.3.1(a)から読み取り、**0.5 clo（軽装）** と **1.0 clo（厚着）** の帯を別色で描きます。中間の着衣量を `--clo` に指定すると、両端の境界を線形補間した帯の輪郭を破線で表示します。図の作用温度は Appendix A の簡易式で乾球温度と平均放射温度から求めます。図式法の条件は 1.0～1.3 met、0.5～1.0 clo、平均風速 0～0.2 m/s です。 [ANSI/ASHRAE Standard 55-2013 図5.3.1](https://ierga.com/wp-content/uploads/sites/2/2017/10/ASHRAE-55-2013.pdf#page=11)

図式法の上限は、乾き空気1 kgあたり水蒸気 **12 g**（0.012 kg/kg(DA)）です。上限を水平点線で示し、それを超える点には「図式法の適用外」と表示します。図式法に湿度の下限はありません。

```bash
python psychrometric_chart.py --overlay comfort --clo 0.75 \
  --point 22 50 --point 26.5 45 --point 28 80 --output chart-comfort.svg
```

`--overlay comfort-analytical` は §5.3.2 の解析法に基づく **−0.5 < PMV < +0.5** を着色します。Appendix B の熱収支式に設定した平均放射温度、相対風速、代謝量、着衣量を使用します。条件は 1～2 met、0～1.5 clo、平均風速 0～0.2 m/s で、図式法の湿度上限を超える点も判定できます。両モードで、平均風速は既定で `--air-speed` の相対風速と同じと仮定します。異なる場合は `--average-air-speed` で指定できます。平均風速が 0.2 m/s を超える条件の評価には §5.3.3 の SET が必要です。規格適合評価には局所温熱不快や時間変動も確認してください。 [ANSI/ASHRAE Standard 55-2013 §5.3.2](https://ierga.com/wp-content/uploads/sites/2/2017/10/ASHRAE-55-2013.pdf#page=10)

快適範囲の両モードで、平均放射温度の既定は乾球温度と同じです。固定値には `--radiant-temperature`、乾球温度との差には `--radiant-offset` を使います。

`--point 乾球温度 相対湿度` は複数回指定できます。相対湿度の単位は % です。CSVも点も指定しなければ例示点3つを表示します。例示点の表示を省くには `--no-points` を使います。

## 測定CSVを表示する

入力はUTF-8のカンマ区切りCSVです（BOM可）。`temperature_c`（乾球温度 ℃）と `rh_percent`（相対湿度 %）が必須です。`timestamp` と `location` は日時や場所を使う場合に追加します。

```csv
timestamp,location,temperature_c,rh_percent
2026-07-24T09:00,会議室,24,50
2026-07-24T13:00,会議室,27,65
2026-07-24T13:00,廊下,28,80
```

```bash
python psychrometric_chart.py --csv measurements.csv --overlay comfort \
  --start 2026-07-24 --end 2026-07-25 --location 会議室 \
  --surface-temperature 17 --results-csv results.csv --output chart.svg
```

- `--start` は開始日時を含み、`--end` は終了日時を含みません。`YYYY-MM-DD` は午前0時として扱います。CSVと引数でタイムゾーン表記の有無をそろえます。同じコマンドで `--location` を複数指定できます。
- `--density` は測定点の重なりを六角形ごとの件数として表示します。点表示で `--show` を付けると、GUIで測定点にカーソルを合わせて日時、場所、露点、判定を確認できます。
- 確率密度に正規化するときは、[2次元ヒストグラムとガウスKDEの計算例](TUTORIAL.md#確率密度を計算する)を参照してください。
- `--results-csv` は絞り込み後の測定行を入力順で出力します。重量絶対湿度、露点、選んだ表示モードの指標と判定が入り、線図の描画範囲外の点は `chart_visible=0` と記録します。`indicator_value` はWBGTと作用温度では℃、解析法ではPMVです。氷面基準を指定した場合の負の露点は霜点です。
- `--surface-temperature` を指定すると、表面温度から露点（または霜点）を引いた差を表示・出力します。差が0以下の点は表面で凝結する可能性があります。相対湿度0 %では露点と差の欄は空欄です。

### 同じ測定点を2つの条件で比較する

```bash
python psychrometric_chart.py --csv measurements.csv --overlay comfort-analytical \
  --clo 0.5 --compare-clo 1.0 --compare-radiant-temperature 26 \
  --results-csv comparison.csv --output comparison.svg
```

左側は通常の入力条件、右側は `--compare-*` で指定した条件です。左右の図は同じ温湿度軸で表示し、結果CSVには右側の判定も `comparison_` で始まる列に出力します。着衣量の並列比較には解析法を使います。平均放射温度は図式法でも並列比較できます。

## Pythonから使用する

```python
from pathlib import Path

from psychrometric_chart import ChartConfig, create_chart

config = ChartConfig(
    pressure_kpa=84.0,
    subzero_surface="ice",
    font_path=Path("msgothic.ttc"),
)
figure, axes = create_chart(config)
figure.savefig("psychrometric_chart.svg")
```

図式法で快適範囲を色分けし、指定した点に作用温度と該当する着衣量を表示する例です。

```python
from psychrometric_chart import ChartConfig, TemperatureAssumption, create_chart

config = ChartConfig(
    overlay="comfort",
    radiant_temperature=TemperatureAssumption(offset_c=2.0),
    air_speed_m_s=0.15,
    clothing_clo=0.75,
    metabolic_met=1.2,
    points=((24.0, 50.0), (27.0, 60.0)),
)
figure, axes = create_chart(config)
figure.savefig("chart-comfort.svg")
```

## 計算式について

飽和水蒸気圧にはTetens式を使用しています。水面基準は係数 `17.27 / 237.3`、氷面基準は `21.875 / 265.5` です。

乾球温度線はh-x線図の斜交座標へ変換されるため、50℃未満では湿度が高くなるほど左へ傾きます。表示横座標は次式です。

```text
T_plot = T + x * cp_v * (T - 50) / cp_da
```

50℃はこの線図の座標変換における基準温度です。

## テスト

```bash
python -m unittest discover -s tests -v
```
