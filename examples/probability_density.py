"""2次元ヒストグラムとガウスKDEをh-x線図に重ねる。"""

import argparse
from datetime import datetime
from pathlib import Path

import matplotlib
import numpy as np
from matplotlib import pyplot as plt
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Polygon

from measurements import read_measurements
from psychrometric_chart import ChartConfig, draw_chart
from psychrometrics import chart_temperature, humidity_ratio


def gaussian(delta, bandwidth):
    """積分が1になる1次元ガウスカーネル。"""
    return np.exp(-0.5 * (delta / bandwidth) ** 2) / (bandwidth * np.sqrt(2 * np.pi))


def gaussian_kde(temperature, humidity, grid_t, grid_humidity, bandwidth_t, bandwidth_humidity):
    """各測定点の温度・湿度方向のガウスカーネルの積を平均する。"""
    kernels_t = gaussian(grid_t[:, None] - temperature, bandwidth_t)
    kernels_humidity = gaussian(grid_humidity[:, None] - humidity, bandwidth_humidity)
    return kernels_t @ kernels_humidity.T / temperature.size


def chart_coordinates(temperature, humidity, coordinate, config):
    """密度計算の座標をh-x線図の描画座標に変換する。"""
    if coordinate == "rh":
        ratio = humidity_ratio(temperature, humidity, config.pressure_kpa, config.subzero_surface)
    else:
        ratio = humidity / 1000
    return chart_temperature(temperature, ratio), ratio


def saturation_clip(axes, grid_t, config):
    """零湿度と飽和線で囲まれた描画領域。"""
    sat_x, sat_y = chart_coordinates(grid_t, 100.0, "rh", config)
    vertices = np.column_stack((sat_x, sat_y))
    floor = [[grid_t[-1], 0.0], [grid_t[0], 0.0]]
    return Polygon(np.vstack((vertices, floor)), transform=axes.transData)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--humidity-coordinate", choices=("ratio", "rh"), default="ratio",
        help="湿度の計算座標（ratio=重量絶対湿度、rh=相対湿度）",
    )
    parser.add_argument("--temperature-bandwidth", type=float, default=0.8, help="温度の帯域幅 [℃]")
    parser.add_argument("--humidity-bandwidth", type=float, help="湿度の帯域幅 [ratioはg/kg(DA)、rhはpt]")
    parser.add_argument("--font", type=Path, help="日本語フォントのパス")
    parser.add_argument("--output", type=Path, default=Path("tutorial-output/05-probability-density.png"))
    args = parser.parse_args()
    coordinate = args.humidity_coordinate
    use_rh = coordinate == "rh"
    bandwidth_humidity = args.humidity_bandwidth
    if bandwidth_humidity is None:
        bandwidth_humidity = 4.0 if use_rh else 0.8
    bandwidths = (args.temperature_bandwidth, bandwidth_humidity)
    if any(not np.isfinite(value) or value <= 0.0 for value in bandwidths):
        parser.error("帯域幅は有限の正の値を指定してください。")

    rows = read_measurements(
        Path(__file__).with_name("measurements.csv"),
        start=datetime(2026, 7, 24), end=datetime(2026, 7, 25), locations=("会議室",),
    )
    temperature = np.array([row.temperature_c for row in rows])
    rh = np.array([row.rh_percent for row in rows])
    config = ChartConfig(font_path=args.font, points=())
    sample_x, sample_y = chart_coordinates(temperature, rh, "rh", config)
    humidity = rh if use_rh else sample_y * 1000
    unit = "pt" if use_rh else "g/kg(DA)"
    bin_unit = "%" if use_rh else unit

    edges_t = np.arange(20, 31, 1)
    edges_humidity = np.arange(0, 101, 5) if use_rh else np.arange(0, 38, 1)
    counts, _, _ = np.histogram2d(temperature, humidity, bins=(edges_t, edges_humidity))
    if counts.sum() != len(rows):
        parser.error("すべての測定点が入るように区画の範囲を広げてください。")
    area = np.diff(edges_t)[:, None] * np.diff(edges_humidity)
    probability = counts / len(rows)
    histogram = probability / area
    print(f"測定点数 {len(rows)}")
    example_humidity = 45.0 if use_rh else humidity_ratio(26.5, 45.0, config.pressure_kpa) * 1000
    index = np.searchsorted(edges_humidity, example_humidity, side="right") - 1
    lower, upper = edges_humidity[index:index + 2]
    print(
        f"26～27 ℃、{lower:g}～{upper:g} {bin_unit}の区画  "
        f"確率 {probability[6, index]:.2f} / 確率密度 {histogram[6, index]:.2f}"
    )
    print(f"ヒストグラムの積分 {np.sum(histogram * area):.6f}")

    grid_t = np.linspace(-11.0, 50.0, 245)
    grid_humidity = np.linspace(0.0, edges_humidity[-1], 201)
    smooth = gaussian_kde(temperature, humidity, grid_t, grid_humidity, *bandwidths)

    plt.switch_backend("Agg")
    font = FontProperties(fname=args.font)
    figure, (left, right) = plt.subplots(1, 2, figsize=(17, 6.2), layout="constrained")
    for axes in (left, right):
        draw_chart(axes, config)
        axes.scatter(sample_x, sample_y, s=26, color="#ae4d24", edgecolors="white", linewidths=0.6, zorder=5)

    scale = matplotlib.colors.Normalize(vmin=0, vmax=max(histogram.max(), smooth.max()))
    hist_x, hist_y = chart_coordinates(*np.meshgrid(edges_t, edges_humidity), coordinate, config)
    tiles = left.pcolormesh(
        hist_x, hist_y, np.ma.masked_equal(histogram.T, 0), cmap="Blues", norm=scale, zorder=0.6,
    )
    kde_x, kde_y = chart_coordinates(*np.meshgrid(grid_t, grid_humidity), coordinate, config)
    fill = right.contourf(
        kde_x, kde_y, smooth.T, levels=np.linspace(scale.vmax / 100, scale.vmax, 40),
        cmap="Blues", norm=scale, zorder=0.6,
    )
    contours = right.contour(
        kde_x, kde_y, smooth.T, levels=smooth.max() * np.array([0.25, 0.5, 0.75]),
        colors="#326589", linewidths=0.9, zorder=2.5,
    )
    tiles.set_clip_path(saturation_clip(left, grid_t, config))
    right_clip = saturation_clip(right, grid_t, config)
    fill.set_clip_path(right_clip)
    contours.set_clip_path(right_clip)
    left.set_title("2次元ヒストグラム  /  h-x線図", fontproperties=font)
    right.set_title(f"ガウスKDE（{bandwidths[0]:g} ℃ / {bandwidths[1]:g} {unit}）  /  h-x線図", fontproperties=font)
    legend = matplotlib.cm.ScalarMappable(norm=scale, cmap="Blues")
    colorbar = figure.colorbar(legend, ax=(left, right), shrink=0.83)
    colorbar.set_label(f"確率密度 [1/(℃ × {unit})]", fontproperties=font)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(args.output, dpi=130)
    plt.close(figure)


if __name__ == "__main__":
    main()
