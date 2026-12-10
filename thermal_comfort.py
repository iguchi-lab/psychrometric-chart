"""WBGT・ASHRAE快適範囲の計算と判定。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

from psychrometrics import saturation_pressure

if TYPE_CHECKING:
    from psychrometric_chart import ChartConfig


WBGT_LIMITS = (21.0, 25.0, 28.0, 31.0)
ASHRAE_COMFORT_LIMIT = 0.5  # ANSI/ASHRAE 55-2013 §5.3.2
ASHRAE_GRAPHIC_HUMIDITY_LIMIT = 0.012  # kg/kg(DA), §5.3.1
WBGT_BANDS = (
    ("21 未満・ほぼ安全", "#67a9e0"),
    ("21 以上 25 未満・注意", "#7fd6e5"),
    ("25 以上 28 未満・警戒", "#f7dc53"),
    ("28 以上 31 未満・厳重警戒", "#f39a57"),
    ("31 以上・危険", "#e16560"),
)


def _estimated_wbgt(
    dry_bulb_c: np.ndarray, vapor_pressure_kpa: np.ndarray, config: ChartConfig
) -> np.ndarray:
    # WMOの通風湿球式を解き、湿球黒球温度の自然湿球項の近似として用いる。
    lower = dry_bulb_c - 80.0
    upper = dry_bulb_c
    for _ in range(30):
        wet_bulb = (lower + upper) / 2.0
        coefficient = 6.53e-4 * (1.0 + 0.0000944 * wet_bulb)
        vapor = saturation_pressure(wet_bulb) - (
            coefficient * config.pressure_kpa * (dry_bulb_c - wet_bulb)
        )
        lower = np.where(vapor < vapor_pressure_kpa, wet_bulb, lower)
        upper = np.where(vapor < vapor_pressure_kpa, upper, wet_bulb)
    saturated = np.isclose(vapor_pressure_kpa, saturation_pressure(dry_bulb_c), rtol=1e-12, atol=0.0)
    wet_bulb = np.where(saturated, dry_bulb_c, (lower + upper) / 2.0)
    globe = config.globe_temperature.resolve(dry_bulb_c)
    if config.direct_sun:
        return wet_bulb + 0.2 * (globe - wet_bulb) + 0.1 * (dry_bulb_c - wet_bulb)
    return wet_bulb + 0.3 * (globe - wet_bulb)


def _predicted_mean_vote(
    dry_bulb_c: np.ndarray, vapor_pressure_kpa: np.ndarray, config: ChartConfig
) -> np.ndarray:
    radiant = config.radiant_temperature.resolve(dry_bulb_c)
    vapor_pa = vapor_pressure_kpa * 1000.0
    valid = (dry_bulb_c > -273.0) & (radiant > -273.0) & np.isfinite(radiant)
    air = np.where(valid, dry_bulb_c, 25.0)
    radiant = np.where(valid, radiant, 25.0)
    insulation = 0.155 * config.clothing_clo
    metabolism = 58.15 * config.metabolic_met
    area = 1.0 + 1.29 * insulation if insulation <= 0.078 else 1.05 + 0.645 * insulation
    forced_convection = 12.1 * np.sqrt(config.air_speed_m_s)
    skin = 35.7 - 0.028 * metabolism

    def dry_heat_loss(clothing_temperature: np.ndarray) -> np.ndarray:
        natural_convection = 2.38 * np.abs(clothing_temperature - air) ** 0.25
        convection = np.maximum(forced_convection, natural_convection)
        radiation = 3.96 * (
            ((clothing_temperature + 273.0) / 100.0) ** 4
            - ((radiant + 273.0) / 100.0) ** 4
        )
        return area * (radiation + convection * (clothing_temperature - air))

    # 衣服表面温度を、皮膚からの伝熱と放射・対流放熱の釣り合いから求める。
    lower = np.minimum(np.minimum(air, radiant), skin)
    upper = np.maximum(np.maximum(air, radiant), skin)
    for _ in range(25):
        clothing_temperature = (lower + upper) / 2.0
        balance = clothing_temperature + insulation * dry_heat_loss(clothing_temperature)
        lower = np.where(balance < skin, clothing_temperature, lower)
        upper = np.where(balance < skin, upper, clothing_temperature)

    skin_diffusion = 0.00305 * (5733.0 - 6.99 * metabolism - vapor_pa)
    sweating = 0.42 * max(0.0, metabolism - 58.15)
    respiration = metabolism * (0.000017 * (5867.0 - vapor_pa) + 0.0014 * (34.0 - air))
    load = (
        metabolism - skin_diffusion - sweating - respiration
        - dry_heat_loss((lower + upper) / 2.0)
    )
    pmv = (0.303 * np.exp(-0.036 * metabolism) + 0.028) * load
    return np.where(valid, pmv, np.nan)


def graphic_temperature_bounds(humidity: np.ndarray, clo: float) -> np.ndarray:
    """図5.3.1(a)の低風速側の境界。上下端の読取値を線形補間する。"""
    fraction = humidity / ASHRAE_GRAPHIC_HUMIDITY_LIMIT
    light_bottom, light_top = np.array([[77.1, 82.9], [74.5, 80.1]])
    heavy_bottom, heavy_top = np.array([[70.7, 79.5], [67.3, 75.0]])
    clothing_fraction = (clo - 0.5) / 0.5
    bottom_f = light_bottom + clothing_fraction * (heavy_bottom - light_bottom)
    top_f = light_top + clothing_fraction * (heavy_top - light_top)
    return (bottom_f[:, None] + (top_f - bottom_f)[:, None] * fraction - 32.0) / 1.8


def operative_temperature(dry_bulb_c: np.ndarray, config: ChartConfig) -> np.ndarray:
    # Appendix Aの簡易式 t_o = A*t_a + (1-A)*t_r。
    weight = 0.5
    if config.air_speed_m_s >= 0.6:
        weight = 0.7
    elif config.air_speed_m_s >= 0.2:
        weight = 0.6
    return weight * dry_bulb_c + (1.0 - weight) * config.radiant_temperature.resolve(dry_bulb_c)


def graphic_clothing_levels(config: ChartConfig) -> tuple[float, ...]:
    if 0.5 < config.clothing_clo < 1.0:
        return (1.0, 0.5, config.clothing_clo)
    return (1.0, 0.5)


def assessment_values(
    temperature_c: float | np.ndarray,
    relative_humidity: float | np.ndarray,
    config: ChartConfig,
) -> np.ndarray:
    dry_bulb = np.asarray(temperature_c, dtype=float)
    if config.overlay == "comfort":
        return operative_temperature(dry_bulb, config)
    if config.overlay == "wbgt":
        vapor_pressure = relative_humidity * saturation_pressure(dry_bulb, config.subzero_surface) / 100.0
        return _estimated_wbgt(dry_bulb, vapor_pressure, config)
    # Appendix Bの相対湿度入力に対応する水蒸気分圧 [kPa]。
    vapor_pressure = relative_humidity * np.exp(16.6536 - 4030.183 / (dry_bulb + 235.0)) / 100.0
    return _predicted_mean_vote(dry_bulb, vapor_pressure, config)


def point_assessment(
    humidity: float, value: float, config: ChartConfig
) -> tuple[str, str]:
    if config.overlay == "comfort":
        if humidity > ASHRAE_GRAPHIC_HUMIDITY_LIMIT:
            return "", "図式法の適用外"
        matches = []
        for clo in graphic_clothing_levels(config):
            lower, upper = graphic_temperature_bounds(np.array([humidity]), clo)[:, 0]
            if lower <= value <= upper:
                matches.append(f"{clo:g} clo")
        return f"作用温度 {value:.1f} ℃", "快適 " + " / ".join(matches) if matches else "快適範囲外"
    if config.overlay == "wbgt":
        band_index = int(np.searchsorted(WBGT_LIMITS, value, side="right"))
        category = WBGT_BANDS[band_index][0].split("・")[1]
        return f"WBGT 推定 {value:.2f} ℃", category
    if not np.isfinite(value):
        return "", "PMV 適用範囲外"
    category = "快適範囲内" if abs(value) < ASHRAE_COMFORT_LIMIT else "快適範囲外"
    return f"PMV {value:+.2f}", category


def format_point_assessment(temperature: float, rh: float, humidity: float, config: ChartConfig) -> str:
    value = float(assessment_values(temperature, rh, config))
    reading, category = point_assessment(humidity, value, config)
    if config.overlay == "comfort" and not reading:
        return f"{humidity * 1000:.2f} g/kg(DA)・{category}"
    return "・".join(filter(None, (reading, category)))
