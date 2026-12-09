"""湿り空気の物性計算とh-x線図の座標変換。"""

from __future__ import annotations

from typing import Literal

import numpy as np

SubzeroSurface = Literal["water", "ice"]

CP_DA = 1.006  # 乾燥空気の定圧比熱 [kJ/(kg(DA)・K)]
H_FG = 2501.0  # 0 ℃における水の蒸発潜熱 [kJ/kg]
CP_V = 1.86  # 水蒸気の定圧比熱 [kJ/(kg・K)]
DEFAULT_PRESSURE = 101.325  # 標準大気圧 [kPa]
REFERENCE_TEMPERATURE = 50.0  # 斜交座標の基準温度 [℃]
CHART_X_LIMITS = (-10.3, 51.0)
CHART_HUMIDITY_LIMITS = (0.0, 0.037)


def _scalar_or_array(original: object, value: np.ndarray) -> float | np.ndarray:
    return float(value) if np.ndim(original) == 0 else value


def saturation_pressure(
    temperature_c: float | np.ndarray,
    subzero_surface: SubzeroSurface = "water",
) -> float | np.ndarray:
    """飽和水蒸気圧をTetens式で返す [kPa]。

    ``water`` は全温度域で水面基準を使用する（デフォルト）。
    ``ice`` は0 ℃未満だけ氷面基準を使用する。
    """

    temperature = np.asarray(temperature_c, dtype=float)
    water = 0.61078 * np.exp(17.27 * temperature / (temperature + 237.3))

    if subzero_surface == "water":
        result = water
    elif subzero_surface == "ice":
        ice = 0.61078 * np.exp(21.875 * temperature / (temperature + 265.5))
        result = np.where(temperature < 0.0, ice, water)
    else:
        raise ValueError("subzero_surfaceは'water'または'ice'です。")

    return _scalar_or_array(temperature_c, np.asarray(result))


def humidity_ratio(
    temperature_c: float | np.ndarray,
    relative_humidity_percent: float | np.ndarray,
    pressure_kpa: float = DEFAULT_PRESSURE,
    subzero_surface: SubzeroSurface = "water",
) -> float | np.ndarray:
    """乾球温度と相対湿度から重量絶対湿度を返す [kg/kg(DA)]。"""

    if pressure_kpa <= 0:
        raise ValueError("気圧は0 kPaより大きい値を指定してください。")

    relative_humidity = np.asarray(relative_humidity_percent, dtype=float)
    if np.any((relative_humidity < 0.0) | (relative_humidity > 100.0)):
        raise ValueError("相対湿度は0～100 %で指定してください。")

    vapor_pressure = (
        relative_humidity
        * saturation_pressure(temperature_c, subzero_surface)
        / 100.0
    )
    if np.any(vapor_pressure >= pressure_kpa):
        raise ValueError("水蒸気分圧が全圧以上になる条件は計算できません。")

    result = 0.622 * vapor_pressure / (pressure_kpa - vapor_pressure)
    scalar_input = np.ndim(temperature_c) == 0 and np.ndim(relative_humidity_percent) == 0
    return float(result) if scalar_input else np.asarray(result)


def enthalpy(temperature_c: float | np.ndarray, humidity: float | np.ndarray):
    """湿り空気の比エンタルピーを返す [kJ/kg(DA)]。"""

    return CP_DA * np.asarray(temperature_c) + np.asarray(humidity) * (
        H_FG + CP_V * np.asarray(temperature_c)
    )


def humidity_from_temperature_and_enthalpy(
    temperature_c: float | np.ndarray, enthalpy_kj_kg: float
) -> np.ndarray:
    temperature = np.asarray(temperature_c, dtype=float)
    return (enthalpy_kj_kg - CP_DA * temperature) / (H_FG + CP_V * temperature)


def chart_temperature(
    temperature_c: float | np.ndarray, humidity: float | np.ndarray
) -> float | np.ndarray:
    """実乾球温度をh-x線図の斜交横座標に変換する。

    旧式にあった h=CP_DA*50 の0/0を、代数的に等価な式で回避する。
    """

    temperature = np.asarray(temperature_c, dtype=float)
    humidity_array = np.asarray(humidity, dtype=float)
    result = temperature + (
        humidity_array
        * CP_V
        * (temperature - REFERENCE_TEMPERATURE)
        / CP_DA
    )
    scalar_input = np.ndim(temperature_c) == 0 and np.ndim(humidity) == 0
    return float(result) if scalar_input else result
