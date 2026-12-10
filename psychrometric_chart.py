"""湿り空気線図（h-x線図）を作成する。"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Literal, Sequence

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Patch
from matplotlib.ticker import MaxNLocator

from measurements import (
    Measurement,
    MeasurementData,
    prepare_measurements,
    read_measurements,
    write_measurement_results,
)
from psychrometrics import (
    CHART_HUMIDITY_LIMITS,
    CHART_X_LIMITS,
    CP_DA as CP_DA,
    CP_V as CP_V,
    DEFAULT_PRESSURE as DEFAULT_PRESSURE,
    H_FG as H_FG,
    REFERENCE_TEMPERATURE as REFERENCE_TEMPERATURE,
    SubzeroSurface as SubzeroSurface,
    chart_temperature as chart_temperature,
    enthalpy as enthalpy,
    humidity_from_temperature_and_enthalpy as humidity_from_temperature_and_enthalpy,
    humidity_ratio as humidity_ratio,
    saturation_pressure as saturation_pressure,
)
from thermal_comfort import (
    ASHRAE_COMFORT_LIMIT,
    ASHRAE_GRAPHIC_HUMIDITY_LIMIT,
    WBGT_BANDS,
    WBGT_LIMITS,
    assessment_values,
    format_point_assessment,
    graphic_clothing_levels,
    graphic_temperature_bounds,
    operative_temperature,
)


Overlay = Literal["wbgt", "comfort", "comfort-analytical"]

DEFAULT_POINTS = ((26.0, 50.0), (34.0, 50.0), (18.0, 95.0))
ASHRAE_GRAPHIC_BANDS = ((1.0, "#69a9df"), (0.5, "#52b788"))
ENTHALPY_HUMIDITY_FACTOR = H_FG + CP_V * REFERENCE_TEMPERATURE
ENTHALPY_AXIS_X = (-10.3, 29.0)
ENTHALPY_AXIS_Y = (-CP_DA * ENTHALPY_AXIS_X[0] / ENTHALPY_HUMIDITY_FACTOR, 0.037)
ENTHALPY_AXIS_MAX = CP_DA * ENTHALPY_AXIS_X[1] + ENTHALPY_HUMIDITY_FACTOR * ENTHALPY_AXIS_Y[1]


@dataclass(frozen=True)
class TemperatureAssumption:
    """乾球温度との差、または固定温度 [℃]。"""

    offset_c: float = 0.0
    fixed_c: float | None = None

    def __post_init__(self) -> None:
        if not np.isfinite(self.offset_c) or (
            self.fixed_c is not None and not np.isfinite(self.fixed_c)
        ):
            raise ValueError("温度条件には有限の数値を指定してください。")
        if self.fixed_c is not None and self.offset_c != 0.0:
            raise ValueError("固定温度と乾球温度との差は同時に指定できません。")

    def resolve(self, dry_bulb_c: np.ndarray) -> np.ndarray:
        if self.fixed_c is not None:
            return np.full_like(dry_bulb_c, self.fixed_c, dtype=float)
        return dry_bulb_c + self.offset_c

    def label(self) -> str:
        if self.fixed_c is not None:
            return f"{self.fixed_c:g} ℃"
        if self.offset_c == 0.0:
            return "乾球温度"
        return f"乾球温度 {self.offset_c:+g} ℃"


@dataclass(frozen=True)
class ChartConfig:
    """線図の計算・描画設定。"""

    pressure_kpa: float = DEFAULT_PRESSURE
    subzero_surface: SubzeroSurface = "water"
    font_path: Path | None = None
    overlay: Overlay | None = None
    points: Sequence[tuple[float, float]] = DEFAULT_POINTS
    globe_temperature: TemperatureAssumption = TemperatureAssumption()
    direct_sun: bool = False
    radiant_temperature: TemperatureAssumption = TemperatureAssumption()
    air_speed_m_s: float = 0.1
    clothing_clo: float = 0.5
    metabolic_met: float = 1.2
    average_air_speed_m_s: float | None = None

    def __post_init__(self) -> None:
        if not np.isfinite(self.pressure_kpa) or self.pressure_kpa <= 0:
            raise ValueError("気圧は0 kPaより大きい値を指定してください。")
        if self.subzero_surface not in ("water", "ice"):
            raise ValueError("subzero_surfaceは'water'または'ice'です。")
        if self.overlay not in (None, "wbgt", "comfort", "comfort-analytical"):
            raise ValueError("overlayは'wbgt'、'comfort'、'comfort-analytical'のいずれかです。")
        for label, value, minimum, maximum in (
            ("相対風速 [m/s]", self.air_speed_m_s, 0.0, 1.0),
            ("着衣量 [clo]", self.clothing_clo, 0.0, 2.0),
            ("代謝量 [met]", self.metabolic_met, 0.8, 4.0),
        ):
            if not minimum <= value <= maximum:
                raise ValueError(f"{label}は {minimum:g}～{maximum:g} で指定してください。")
        if self.overlay in ("comfort", "comfort-analytical"):
            average_speed = self.average_air_speed_m_s
            if average_speed is None:
                average_speed = self.air_speed_m_s
            if not 0.0 <= average_speed <= 0.2:
                raise ValueError("平均風速は0～0.2 m/sで指定してください。0.2 m/s超は§5.3.3のSET評価が必要です。")
        if self.overlay == "comfort" and (
            not 1.0 <= self.metabolic_met <= 1.3 or not 0.5 <= self.clothing_clo <= 1.0
        ):
            raise ValueError("図式法は1.0～1.3 met、0.5～1.0 cloです。他の条件には comfort-analytical を使用してください。")
        if self.overlay == "comfort-analytical" and (
            not 1.0 <= self.metabolic_met <= 2.0 or self.clothing_clo > 1.5
        ):
            raise ValueError("ASHRAE 55-2013の解析法には1～2 met、0～1.5 cloを指定してください。")
        for temperature, humidity in self.points:
            if not np.isfinite(temperature) or not 0.0 <= humidity <= 100.0:
                raise ValueError("点は有限の乾球温度 [℃] と0～100 %の相対湿度で指定してください。")


def physical_state_mask(
    temperature_c: np.ndarray, humidity: np.ndarray, config: ChartConfig
) -> np.ndarray:
    """0≦x≦飽和絶対湿度を満たす物理領域のマスクを返す。"""
    saturation = humidity_ratio(temperature_c, 100.0, config.pressure_kpa, config.subzero_surface)
    return (humidity >= 0.0) & (humidity <= saturation)


def _shade_graphic_comfort(axes, config: ChartConfig, font: FontProperties | None) -> None:
    humidity = np.linspace(0.0, ASHRAE_GRAPHIC_HUMIDITY_LIMIT, 161)
    dry_bulb = np.linspace(-11.0, 50.0, 1000)
    saturation = humidity_ratio(dry_bulb, 100.0, config.pressure_kpa, config.subzero_surface)
    dew_point = np.interp(humidity, saturation, dry_bulb)
    offset, at_one = operative_temperature(np.array([0.0, 1.0]), config)

    handles = []
    for clo in graphic_clothing_levels(config):
        lower, upper = (graphic_temperature_bounds(humidity, clo) - offset) / (at_one - offset)
        left = np.maximum(lower, dew_point)
        right = np.minimum(upper, dry_bulb[-1])
        color = dict(ASHRAE_GRAPHIC_BANDS).get(clo)
        style = (
            dict(facecolor=color, alpha=0.34, edgecolor="none")
            if color is not None
            else dict(facecolor="none", edgecolor="#454d58", linestyle="--", linewidth=1.1)
        )
        axes.fill_betweenx(
            humidity, chart_temperature(left, humidity), chart_temperature(right, humidity),
            where=left < right, interpolate=True, zorder=0.5, **style,
        )
        handles.append(Patch(label=f"{clo:g} clo", **style))

    axes.hlines(
        humidity[-1], chart_temperature(dew_point[-1], humidity[-1]), dry_bulb[-1],
        colors="#454d58", linestyles=":", linewidth=1.15, zorder=2.5,
    )
    title = (
        "ASHRAE 55-2013 §5.3.1・図式法\n"
        f"平均放射温度 = {config.radiant_temperature.label()}\n"
        "重量絶対湿度の上限 12 g/kg(DA)"
    )
    axes.legend(handles=handles, title=title, title_fontproperties=font, prop=font, loc="upper left")


def _shade_overlay(axes, config: ChartConfig, font: FontProperties | None) -> None:
    if config.overlay == "comfort":
        _shade_graphic_comfort(axes, config, font)
        return
    temperature, rh = np.meshgrid(np.linspace(-11.0, 50.0, 245), np.linspace(0.0, 100.0, 201))
    humidity = humidity_ratio(temperature, rh, config.pressure_kpa, config.subzero_surface)
    values = assessment_values(temperature, rh, config)
    x = chart_temperature(temperature, humidity)
    alpha = 0.36

    if config.overlay == "wbgt":
        levels = (-np.inf, *WBGT_LIMITS, np.inf)
        bands = WBGT_BANDS
        sunlight = "日射あり" if config.direct_sun else "日射なし"
        if not config.direct_sun and config.globe_temperature == TemperatureAssumption():
            sunlight = "屋内・日射なし"
        title = (
            f"WBGT 推定 [℃]・{sunlight}\n"
            f"黒球温度 = {config.globe_temperature.label()}\n"
            "通風湿球による参考値"
        )
    else:
        levels = (-ASHRAE_COMFORT_LIMIT, ASHRAE_COMFORT_LIMIT)
        bands = ((f"|PMV| < {ASHRAE_COMFORT_LIMIT:g}・快適", "#52b788"),)
        title = (
            "ASHRAE 55-2013 §5.3.2\n"
            f"平均放射温度 = {config.radiant_temperature.label()}\n"
            f"{config.air_speed_m_s:g} m/s（相対風速） / "
            f"{config.clothing_clo:g} clo / {config.metabolic_met:g} met"
        )
        if config.average_air_speed_m_s is not None:
            title += f"\n平均風速 {config.average_air_speed_m_s:g} m/s"
    colors = [color for _, color in bands]
    if np.isfinite(values).any():
        axes.contourf(
            x, humidity, np.ma.masked_invalid(values), levels=levels,
            colors=colors, alpha=alpha, zorder=0.5,
        )
    axes.legend(
        handles=[Patch(facecolor=color, alpha=alpha, label=label) for label, color in bands],
        title=title, title_fontproperties=font, prop=font, loc="upper left",
    )


def _enthalpy_axis_humidity(plot_temperature: np.ndarray) -> np.ndarray:
    slope = (ENTHALPY_AXIS_Y[1] - ENTHALPY_AXIS_Y[0]) / (ENTHALPY_AXIS_X[1] - ENTHALPY_AXIS_X[0])
    return ENTHALPY_AXIS_Y[0] + slope * (plot_temperature - ENTHALPY_AXIS_X[0])


def _enthalpy_plot_x(level: float, humidity: float) -> float:
    # 斜交座標では、比エンタルピーは描画横座標と重量絶対湿度の一次式になる。
    return (level - ENTHALPY_HUMIDITY_FACTOR * humidity) / CP_DA


def _font(config: ChartConfig) -> FontProperties | None:
    if config.font_path is None:
        return None
    if not config.font_path.is_file():
        raise FileNotFoundError(f"フォントが見つかりません: {config.font_path}")
    return FontProperties(fname=config.font_path)


def _plot_measurements(
    axes, data: MeasurementData, config: ChartConfig, density: bool, surface_temperature_c: float | None
) -> None:
    indices = np.flatnonzero(data.visible)
    if not indices.size:
        return
    x, humidity = data.x[indices], data.humidity[indices]
    if density:
        counts = axes.hexbin(
            x, humidity, mincnt=1, gridsize=(48, 26), cmap="viridis",
            extent=(*CHART_X_LIMITS, *CHART_HUMIDITY_LIMITS), zorder=4,
        )
        maximum = int(counts.get_array().max())
        counts.set_clim(0.5, maximum + 0.5)
        colorbar = axes.figure.colorbar(
            counts, ax=axes, location="left", fraction=0.045, pad=0.035, shrink=0.7,
            ticks=[1] if maximum == 1 else MaxNLocator(integer=True, min_n_ticks=1),
        )
        colorbar.set_label("測定点数", fontproperties=_font(config))
        return
    points = axes.scatter(x, humidity, s=23, c="#652965", edgecolors="white", linewidths=0.4, zorder=5)
    annotation = axes.annotate(
        "", (0, 0), xytext=(8, 10), textcoords="offset points", zorder=8,
        bbox=dict(facecolor="white", edgecolor="#a59da8", alpha=0.96),
        fontproperties=_font(config), fontsize=8,
    )
    annotation.set_visible(False)
    last_index = None

    def show_detail(event):
        nonlocal last_index
        hits = points.contains(event)[1].get("ind", ()) if event.inaxes is axes else ()
        if len(hits) == 0:
            if last_index is not None:
                annotation.set_visible(False)
                last_index = None
                axes.figure.canvas.draw_idle()
            return
        pixels = axes.transData.transform(np.column_stack((x[hits], humidity[hits])))
        nearest = hits[np.argmin(np.sum((pixels - (event.x, event.y)) ** 2, axis=1))]
        index = indices[nearest]
        if index == last_index:
            return
        last_index = index
        row = data.rows[index]
        dew = data.dew_point[index]
        lines = [f"{row.temperature_c:g} ℃ / {row.rh_percent:g} % / {data.humidity[index] * 1000:.2f} g/kg(DA)"]
        if row.timestamp or row.location:
            lines.insert(0, " / ".join(filter(None, (row.timestamp, row.location))))
        if np.isfinite(dew):
            lines.append(f"露点 {dew:.2f} ℃")
            if surface_temperature_c is not None:
                margin = surface_temperature_c - dew
                lines.append(f"表面温度 − 露点 {margin:+.2f} ℃" + ("・結露の可能性" if margin <= 0 else ""))
        if config.overlay is not None:
            lines.append(format_point_assessment(row.temperature_c, row.rh_percent, data.humidity[index], config))
        position = (data.x[index], data.humidity[index])
        left = event.x > axes.bbox.x0 + axes.bbox.width * 0.60
        below = event.y > axes.bbox.y0 + axes.bbox.height * 0.75
        annotation.xy = position
        annotation.set_position((-8 if left else 8, -8 if below else 10))
        annotation.set_horizontalalignment("right" if left else "left")
        annotation.set_verticalalignment("top" if below else "bottom")
        annotation.set_text("\n".join(lines))
        annotation.set_visible(True)
        axes.figure.canvas.draw_idle()

    axes.figure.canvas.mpl_connect("motion_notify_event", show_detail)


def create_chart(
    config: ChartConfig = ChartConfig(), *, measurements: Sequence[Measurement] = (),
    density: bool = False, surface_temperature_c: float | None = None,
):
    """湿り空気線図を作り、``(figure, axes)`` を返す。"""
    data = prepare_measurements(measurements, config) if measurements else None
    return _create_measurement_chart(config, data, None, density, surface_temperature_c)


def _create_measurement_chart(
    config: ChartConfig, data: MeasurementData | None, comparison: ChartConfig | None,
    density: bool, surface_temperature_c: float | None,
):
    configurations = (config,) if comparison is None else (config, comparison)
    figure, panels = plt.subplots(1, len(configurations), figsize=(10 * len(configurations), 7), squeeze=False)
    for axes, condition in zip(panels[0], configurations):
        draw_chart(axes, condition)
        if comparison is not None:
            axes.set_title(
                axes.get_title() + f"\n{condition.clothing_clo:g} clo / MRT = {condition.radiant_temperature.label()}",
                fontproperties=_font(condition), fontsize=13,
            )
        if data is not None:
            _plot_measurements(axes, data, condition, density, surface_temperature_c)
    figure.tight_layout()
    return figure, panels[0, 0] if comparison is None else panels[0]


def draw_chart(axes, config: ChartConfig) -> None:
    """既存のMatplotlib Axesにh-x線図を描く。"""

    font = _font(config)
    temperature_range = np.linspace(-11.0, 50.0, 1000)
    relative_humidity_range = np.linspace(0.0, 100.0, 1000)
    relative_humidity_levels = np.linspace(5.0, 100.0, 20)
    humidity_levels = np.linspace(0.001, 0.037, 37)
    temperature_levels = np.linspace(-10.0, 50.0, 61)
    enthalpy_levels = np.linspace(-20.0, 150.0, 86)

    if config.overlay is not None:
        _shade_overlay(axes, config, font)

    # 相対湿度曲線
    for relative_humidity in relative_humidity_levels:
        humidity = humidity_ratio(
            temperature_range,
            relative_humidity,
            config.pressure_kpa,
            config.subzero_surface,
        )
        plot_temperature = chart_temperature(temperature_range, humidity)
        if relative_humidity == 100.0:
            axes.plot(plot_temperature, humidity, color="black", linewidth=0.8)
        elif relative_humidity % 10.0 == 0.0:
            axes.plot(plot_temperature, humidity, color="black", linewidth=0.5)
        else:
            axes.plot(
                plot_temperature,
                humidity,
                "--",
                color="gray",
                linewidth=0.5,
            )

    annotation_box = dict(facecolor="white", edgecolor="none", alpha=0.8)
    axes.text(
        28.3,
        0.0325,
        "相対\n湿度φ",
        fontproperties=font,
        fontsize=12,
        rotation=66.0,
        bbox=annotation_box,
    )
    humidity_labels = [
        (32.5, 0.0345, "100%", 66.0),
        (34.8, 0.0348, "90%", 66.0),
        (37.2, 0.0348, "80%", 63.0),
        (39.9, 0.0348, "70%", 63.0),
        (42.8, 0.0348, "60%", 63.0),
        (46.8, 0.0348, "50%", 63.0),
        (47.7, 0.0290, "40%", 63.0),
        (47.5, 0.0212, "30%", 50.0),
        (47.4, 0.0137, "20%", 38.0),
        (47.4, 0.0067, "10%", 18.0),
    ]
    for x_position, y_position, label, rotation in humidity_labels:
        axes.text(
            x_position,
            y_position,
            label,
            fontproperties=font,
            fontsize=10,
            rotation=rotation,
            bbox=annotation_box,
        )

    # 重量絶対湿度線。飽和線より右側だけを描く。
    saturation_humidity = humidity_ratio(
        temperature_range,
        100.0,
        config.pressure_kpa,
        config.subzero_surface,
    )
    for index, humidity_level in enumerate(humidity_levels, start=1):
        valid = humidity_level <= saturation_humidity
        plot_temperature = chart_temperature(
            temperature_range[valid], humidity_level
        )
        linestyle = "-" if index % 2 == 0 else "--"
        axes.plot(
            plot_temperature,
            np.full_like(plot_temperature, humidity_level),
            linestyle,
            color="gray",
            linewidth=0.5,
        )

    # 乾球温度線。斜交座標なので50 ℃未満では上方ほど左へ傾く。
    for temperature_level in temperature_levels:
        humidity = humidity_ratio(
            temperature_level,
            relative_humidity_range,
            config.pressure_kpa,
            config.subzero_surface,
        )
        plot_temperature = chart_temperature(temperature_level, humidity)
        even_temperature = int(round(temperature_level)) % 2 == 0
        axes.plot(
            plot_temperature,
            humidity,
            "-" if even_temperature else "--",
            color="darkred" if even_temperature else "pink",
            linewidth=0.5,
        )

    # 飽和曲線は折れ線として描いているため、各辺のエンタルピーを使って交点を補間する。
    saturation_enthalpy = enthalpy(temperature_range, saturation_humidity)
    for enthalpy_level in enthalpy_levels:
        humidity = humidity_from_temperature_and_enthalpy(
            temperature_range, enthalpy_level
        )
        plot_temperature = chart_temperature(temperature_range, humidity)
        physical = physical_state_mask(temperature_range, humidity, config)
        main_line = physical & (humidity <= _enthalpy_axis_humidity(plot_temperature))
        main_x = plot_temperature[main_line]
        main_y = humidity[main_line]
        major_enthalpy = int(round(enthalpy_level)) % 10 == 0

        if 0.0 <= enthalpy_level <= ENTHALPY_AXIS_MAX:
            axis_y = np.interp(enthalpy_level, (0.0, ENTHALPY_AXIS_MAX), ENTHALPY_AXIS_Y)
            axis_x = _enthalpy_plot_x(enthalpy_level, axis_y)
            main_start_y = axis_y
            if saturation_enthalpy[0] <= enthalpy_level <= saturation_enthalpy[-1]:
                saturation_y = np.interp(enthalpy_level, saturation_enthalpy, saturation_humidity)
                if saturation_y < axis_y:
                    main_start_y = saturation_y
                    axes.plot(
                        [axis_x, _enthalpy_plot_x(enthalpy_level, saturation_y)],
                        [axis_y, saturation_y],
                        linestyle=(0, (2.0, 2.2)),
                        color="#507da5" if major_enthalpy else "#a4bad0",
                        linewidth=0.65 if major_enthalpy else 0.45,
                        gid=f"enthalpy-guide-{enthalpy_level:g}",
                    )
            if main_x.size:
                main_x = np.insert(main_x, 0, _enthalpy_plot_x(enthalpy_level, main_start_y))
                main_y = np.insert(main_y, 0, main_start_y)
            if enthalpy_level <= 120.0:
                tick_y = axis_y + 0.00015
                axes.plot(
                    [axis_x, _enthalpy_plot_x(enthalpy_level, tick_y)],
                    [axis_y, tick_y],
                    color="blue", linewidth=0.5,
                )
                if major_enthalpy:
                    axes.text(
                        axis_x - 1.3, axis_y, f"{enthalpy_level:.0f}",
                        fontproperties=font, fontsize=10, rotation=44.5,
                    )
        axes.plot(
            main_x,
            main_y,
            "-" if major_enthalpy else "--",
            color="blue" if major_enthalpy else "skyblue",
            linewidth=0.5,
        )

    axes.plot(ENTHALPY_AXIS_X, ENTHALPY_AXIS_Y, color="black", linewidth=0.8)
    axes.text(
        0.0,
        0.016,
        "比エンタルピーh kJ/kg(DA)",
        fontproperties=font,
        fontsize=12,
        rotation=44.5,
    )

    axes.set_xlabel("乾球温度t$_d$ [℃]", fontproperties=font, fontsize=12)
    axes.set_ylabel(
        "重量絶対湿度x [kg/kg(DA)]", fontproperties=font, fontsize=12
    )
    surface_label = "水面" if config.subzero_surface == "water" else "0℃未満は氷面"
    axes.set_title(
        f"湿り空気線図(h-x)  P={config.pressure_kpa:g} kPa / {surface_label}",
        fontproperties=font,
        fontsize=14,
    )
    axes.set_xticks(np.arange(-10.0, 51.0, 2.0))
    axes.set_xticks(np.arange(-10.0, 51.0, 1.0), minor=True)
    axes.set_yticks(np.arange(0.0, 0.037, 0.002))
    axes.set_yticks(np.arange(0.0, 0.037, 0.001), minor=True)
    axes.set_ylim(*CHART_HUMIDITY_LIMITS)
    axes.set_xlim(*CHART_X_LIMITS)
    axes.yaxis.set_label_position("right")
    axes.yaxis.tick_right()

    for tick_label in (*axes.get_xticklabels(), *axes.get_yticklabels()):
        if font is not None:
            tick_label.set_fontproperties(font)

    def plot_marker(index: int, temperature_c: float, relative_humidity: float) -> None:
        humidity = humidity_ratio(
            temperature_c,
            relative_humidity,
            config.pressure_kpa,
            config.subzero_surface,
        )
        plot_temperature = chart_temperature(temperature_c, humidity)
        point = (plot_temperature, humidity)
        if config.overlay is not None:
            axes.plot(*point, "o", color="#862019", markeredgecolor="white", zorder=5)
            left, right = axes.get_xlim()
            bottom, top = axes.get_ylim()
            label_left = plot_temperature > left + 0.75 * (right - left)
            label_below = humidity > bottom + 0.9 * (top - bottom) or (
                index % 2 == 0 and humidity > bottom + 0.1 * (top - bottom)
            )
            axes.annotate(
                f"{temperature_c:.1f} ℃, {relative_humidity:.1f} %\n"
                + format_point_assessment(temperature_c, relative_humidity, humidity, config),
                xy=point,
                xytext=(-6 if label_left else 6, -6 if label_below else 6),
                textcoords="offset points",
                ha="right" if label_left else "left",
                va="top" if label_below else "bottom",
                fontproperties=font,
                fontsize=8,
                color="#76201a",
                bbox=annotation_box,
            )
            return
        axes.plot(*point, "o", color="red")
        axes.text(
            plot_temperature + 0.3,
            humidity + 0.0008,
            (
                f"{temperature_c:.1f} ℃, {relative_humidity:.1f} %,\n"
                f"{enthalpy(temperature_c, humidity):.1f} kJ/kg(DA),\n"
                f"{humidity:.4f} kg/kg(DA)"
            ),
            fontproperties=font,
            fontsize=8,
            color="red",
            bbox=annotation_box,
        )

    for index, (temperature, relative_humidity) in enumerate(config.points):
        plot_marker(index, temperature, relative_humidity)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="湿り空気線図(h-x)を作成します。")
    parser.add_argument(
        "--pressure",
        type=float,
        default=DEFAULT_PRESSURE,
        metavar="KPA",
        help="気圧 [kPa]（デフォルト: 101.325）",
    )
    parser.add_argument(
        "--subzero-surface",
        choices=("water", "ice"),
        default="water",
        help="0℃未満の飽和圧基準。water=水面、ice=氷面（デフォルト: water）",
    )
    parser.add_argument(
        "--font",
        type=Path,
        help="日本語フォントファイルへのパス（例: msgothic.ttc）",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("psychrometric_chart.svg"),
        help="出力先（拡張子から形式を判定）",
    )
    parser.add_argument("--show", action="store_true", help="保存後に画面表示する")
    parser.add_argument(
        "--overlay",
        choices=("wbgt", "comfort", "comfort-analytical"),
        help="色分けする範囲（wbgt=推定WBGT、comfort=ASHRAE図式法、comfort-analytical=ASHRAE解析法）",
    )
    points = parser.add_mutually_exclusive_group()
    points.add_argument(
        "--point", nargs=2, action="append", type=float, metavar=("TEMP_C", "RH"),
        help="点の乾球温度 [℃] と相対湿度 [%%]。複数回指定できます",
    )
    points.add_argument("--no-points", action="store_true", help="既定の例示点を表示しない")

    wbgt = parser.add_argument_group("WBGTの条件")
    globe = wbgt.add_mutually_exclusive_group()
    globe.add_argument("--globe-temperature", type=float, metavar="C", help="固定黒球温度 [℃]")
    globe.add_argument("--globe-offset", type=float, metavar="C", default=0.0, help="黒球温度 − 乾球温度 [℃]")
    exposure = wbgt.add_mutually_exclusive_group()
    exposure.add_argument(
        "--indoor", action="store_true", help="屋内の推定WBGTを表示する（日射なし、黒球温度＝乾球温度）",
    )
    exposure.add_argument("--direct-sun", action="store_true", help="日射ありのWBGT式を使用する")

    comfort = parser.add_argument_group("快適範囲の条件")
    radiant = comfort.add_mutually_exclusive_group()
    radiant.add_argument("--radiant-temperature", type=float, metavar="C", help="固定平均放射温度 [℃]")
    radiant.add_argument("--radiant-offset", type=float, metavar="C", default=0.0, help="平均放射温度 − 乾球温度 [℃]")
    comfort.add_argument("--air-speed", type=float, default=0.1, help="人体に対する相対風速 [m/s]（既定 0.1）")
    comfort.add_argument("--clo", type=float, default=0.5, help="着衣量 [clo]（既定 0.5）")
    comfort.add_argument("--met", type=float, default=1.2, help="代謝量 [met]（既定 1.2）")
    comfort.add_argument(
        "--average-air-speed", type=float, metavar="M_PER_S",
        help="快適範囲モードの適用条件に使う平均風速 [m/s]（省略時は相対風速と同じ）",
    )
    measured = parser.add_argument_group("測定データ")
    measured.add_argument("--csv", type=Path, help="測定CSV（temperature_c, rh_percent、任意で timestamp, location）")
    measured.add_argument("--start", type=datetime.fromisoformat, metavar="ISO_DATETIME", help="集計の開始日時（含む）")
    measured.add_argument("--end", type=datetime.fromisoformat, metavar="ISO_DATETIME", help="集計の終了日時（含まない）")
    measured.add_argument("--location", action="append", default=[], help="表示する場所。複数指定可")
    measured.add_argument("--density", action="store_true", help="CSV測定点を六角形ごとの件数で表示する")
    measured.add_argument("--results-csv", type=Path, help="判定と露点を記載したCSVの保存先")
    measured.add_argument("--surface-temperature", type=float, metavar="C", help="露点と比較する表面温度 [℃]")

    comparison = parser.add_argument_group("条件比較")
    comparison.add_argument("--compare-clo", type=float, help="右側の解析法で使用する着衣量 [clo]")
    comparison.add_argument(
        "--compare-radiant-temperature", type=float, metavar="C",
        help="右側の快適範囲の計算で使用する固定平均放射温度 [℃]",
    )
    return parser


def _comparison_config(args: argparse.Namespace, config: ChartConfig) -> ChartConfig | None:
    if args.compare_clo is None and args.compare_radiant_temperature is None:
        return None
    if config.overlay not in ("comfort", "comfort-analytical"):
        raise ValueError("条件比較には快適範囲の表示モードを指定してください。")
    if args.compare_clo is not None and config.overlay != "comfort-analytical":
        raise ValueError("--compare-clo は解析法（--overlay comfort-analytical）用です。")
    radiant = config.radiant_temperature
    if args.compare_radiant_temperature is not None:
        radiant = TemperatureAssumption(fixed_c=args.compare_radiant_temperature)
    return replace(
        config,
        clothing_clo=args.compare_clo if args.compare_clo is not None else config.clothing_clo,
        radiant_temperature=radiant,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.show:
        # Colabのバッチ実行やCIなど、GUIのない環境でも保存できるようにする。
        plt.switch_backend("Agg")
    try:
        overlay = args.overlay
        if args.indoor:
            if overlay not in (None, "wbgt"):
                raise ValueError("--indoor はWBGT用です。")
            if args.globe_temperature is not None or args.globe_offset != 0.0:
                raise ValueError("--indoor では黒球温度を乾球温度と等しくしてください。")
            overlay = "wbgt"
        if args.csv is None and (
            args.start is not None or args.end is not None or args.location
            or args.density or args.results_csv is not None or args.surface_temperature is not None
        ):
            raise ValueError("測定データの絞り込み・密度表示・結果出力には --csv が必要です。")
        if args.surface_temperature is not None and not np.isfinite(args.surface_temperature):
            raise ValueError("表面温度には有限の数値を指定してください。")
        paths = [path for path in (args.csv, args.output, args.results_csv) if path is not None]
        if len(set(path.resolve() for path in paths)) != len(paths):
            raise ValueError("入力CSV・出力画像・結果CSVにはそれぞれ異なるパスを指定してください。")

        points = args.point or (DEFAULT_POINTS if args.csv is None else ())
        config = ChartConfig(
            pressure_kpa=args.pressure,
            subzero_surface=args.subzero_surface,
            font_path=args.font,
            overlay=overlay,
            points=() if args.no_points else points,
            globe_temperature=TemperatureAssumption(args.globe_offset, args.globe_temperature),
            direct_sun=args.direct_sun,
            radiant_temperature=TemperatureAssumption(args.radiant_offset, args.radiant_temperature),
            air_speed_m_s=args.air_speed,
            clothing_clo=args.clo,
            metabolic_met=args.met,
            average_air_speed_m_s=args.average_air_speed,
        )
        comparison = _comparison_config(args, config)
        data = None
        if args.csv is not None:
            rows = read_measurements(args.csv, start=args.start, end=args.end, locations=tuple(args.location))
            data = prepare_measurements(rows, config)
        figure, _ = _create_measurement_chart(config, data, comparison, args.density, args.surface_temperature)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        figure.savefig(args.output)
        if args.results_csv is not None:
            write_measurement_results(args.results_csv, data, config, comparison, args.surface_temperature)
    except (ValueError, OSError, csv.Error) as error:
        parser.error(str(error))
    if args.show:
        plt.show()
    else:
        plt.close(figure)
    print(f"saved: {args.output.resolve()}")
    if data is not None:
        print(f"測定点 {len(data.rows)} 件（線図の表示範囲内 {np.count_nonzero(data.visible)} 件）")
    if args.results_csv is not None:
        print(f"saved: {args.results_csv.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
