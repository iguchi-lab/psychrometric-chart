# サンプル測定データで学ぶ湿り空気線図

サンプルCSVを使い、会議室の温湿度がどの着衣量で快適か、どの測定点で結露の可能性があるかを確認します。最後に、屋内と屋外の測定点を推定WBGTで色分けします。図と判定結果は `tutorial-output` に保存します。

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

比エンタルピーは青い線をたどって読みます。相対湿度100%の飽和線から左上の比エンタルピー軸までは、青灰色の補助破線が同じ値を示します。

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

### 確率密度を計算する

`--density` の色は六角形ごとの **測定件数** を表します。ここでは、同じ会議室の5件について、測定した乾球温度と相対湿度から標準大気圧101.325 kPaで **重量絶対湿度** に換算します。乾球温度と重量絶対湿度の組み合わせの確率密度を、各測定行に同じ重みを与えて求めます。

重量絶対湿度は乾き空気1 kgあたりの水蒸気量です。水分を加えずに空気を加熱すると、重量絶対湿度は一定のまま相対湿度が下がります。水分量や加湿・除湿の影響を読む場合は重量絶対湿度、相対湿度の管理範囲への収まり方を読む場合は相対湿度を使います。 [ASHRAE Handbookの湿り空気と顕熱加熱の解説](https://handbook.ashrae.org/Handbooks/F25/SI/f25_ch01/f25_ch01_si.aspx)

1. **2次元ヒストグラム**。幅1 ℃、幅1 g/kg(DA)の区画に測定点を数えます。区画の確率は「区画内の件数 ÷ 全件数」、確率密度は「区画の確率 ÷ 区画の面積」です。26 ℃以上27 ℃未満、9 g/kg(DA)以上10 g/kg(DA)未満の区画には2件あるので、確率は **2 ÷ 5 = 0.40**、確率密度は **0.40 ÷ (1 × 1) = 0.40 [1/(℃ × g/kg(DA))]** です。全区画の「確率密度 × 面積」の合計は1になります。
2. **ガウスカーネル密度推定（KDE）**。各測定点を中心に、温度方向は標準偏差0.8 ℃、重量絶対湿度方向は標準偏差0.8 g/kg(DA)のガウス関数を置きます。2方向の関数の積を各測定点について求め、5件で平均すると、連続的な確率密度が得られます。帯域幅を大きくすると山が広がり、小さくすると測定点付近に集中します。 [カーネル密度推定の解説](https://scikit-learn.org/stable/modules/density.html#kernel-density-estimation)

ガウスカーネルを `g_h(d) = exp(−(d/h)²/2) ÷ (h√(2π))` とすると、乾球温度 `T` と重量絶対湿度 `x` における密度の推定値は、各測定点 `i` の `g_hT(T − T_i) × g_hx(x − x_i)` を合計して測定件数で割った値です。

```powershell
& $Python -m examples.probability_density --font $Font
```

`tutorial-output/05-probability-density.png` を開きます。左の区画と右のKDEは、計算した位置をh-x線図の斜交座標に変換して重ねています。橙色の点は測定値です。色尺度は左右共通で、密度の単位は計算座標に対応します。ガウスカーネルの裾は飽和線の外にも広がるため、図には0～100 %RHの範囲を表示しています。

[![同じh-x線図に重ねた2次元ヒストグラムとガウスKDE。橙色の点は測定値](examples/images/05-probability-density.png)](examples/images/05-probability-density.png)

重量絶対湿度で平滑化を強めるには、`--temperature-bandwidth 1.6 --humidity-bandwidth 1.6` を加えます。相対湿度で計算する場合は `--humidity-coordinate rh` を指定します。その場合、湿度方向の区画幅は5パーセントポイント（pt）、帯域幅の既定値は4 pt、密度の単位は **[1/(℃ × pt)]** です。計算座標を変えると区画面積やカーネルの広がり方が変わるため、両方式の密度の数値を比較する場合は、同じ座標と単位にそろえます。 [計算コード](examples/probability_density.py)

## 5. 屋内と屋外の点を推定WBGTで確認する

### 屋内で黒球温度を乾球温度と等しくする

会議室に日射がなく、放射の影響が小さいと仮定します。`--indoor` は、通風湿球温度の推定値を70 %、乾球温度と等しいと仮定した黒球温度を30 %として足し合わせます。

```powershell
& $Python psychrometric_chart.py --csv examples/measurements.csv --location 会議室 --start 2026-07-24 --end 2026-07-25 --indoor --font $Font --output tutorial-output/06-wbgt-indoor.svg --results-csv tutorial-output/06-wbgt-indoor.csv
```

凡例には「屋内・日射なし」と「黒球温度 = 乾球温度」が表示されます。結果CSVで13:00の28 ℃、80 %の点を確認すると、推定WBGTは約 **26.1 ℃** で、区分は「警戒」です。

![黒球温度を乾球温度と等しいと仮定した屋内WBGTの色分けと会議室の測定点](examples/images/06-wbgt-indoor.png)

### 屋外で日射のある条件を設定する

屋外の2点に日射ありの式を適用し、黒球温度が乾球温度より5 ℃高いと仮定します。

```powershell
& $Python psychrometric_chart.py --csv examples/measurements.csv --location 屋外 --overlay wbgt --direct-sun --globe-offset 5 --font $Font --output tutorial-output/04-wbgt.svg --results-csv tutorial-output/04-wbgt.csv
```

14:00の34 ℃、50 %の点は、推定WBGTが約 **28.9 ℃** で「厳重警戒」に該当します。ここでのWBGTは、温湿度と気圧から通風湿球温度を求め、自然湿球温度の代わりに使った参考値です。現場の熱ストレスを評価するときは、その地点で測定したWBGTを使います。

![日射ありの推定WBGTを5区分で色分けし、屋外の測定点2点を重ねた湿り空気線図](examples/images/04-wbgt.png)

## 6. 自分の測定CSVで試す

`--csv` を手元のUTF-8 CSVに差し替えます。温度と湿度だけなら `temperature_c` と `rh_percent` の2列から始められます。日時や場所で絞り込む場合は、対応する列と引数を追加します。線図の描画範囲を外れた測定行は、結果CSVの `chart_visible` が `0` になります。

入力条件や引数の詳細は[README](README.md)で確認できます。
