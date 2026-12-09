"""測定CSVの読み込み、線図用データの準備、集計結果の出力。"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, Sequence

import numpy as np

from psychrometrics import (
    CHART_HUMIDITY_LIMITS,
    CHART_X_LIMITS,
    chart_temperature,
    humidity_ratio,
    saturation_pressure,
)
from thermal_comfort import assessment_values, point_assessment

if TYPE_CHECKING:
    from psychrometric_chart import ChartConfig


@dataclass(frozen=True)
class Measurement:
    temperature_c: float
    rh_percent: float
    timestamp: str
    location: str
    source_line: int


def read_measurements(
    path: Path,
    *,
    start: datetime | None = None,
    end: datetime | None = None,
    locations: tuple[str, ...] = (),
) -> tuple[Measurement, ...]:
    """UTF-8 CSVから条件に合う測定点を入力順に返す。期間の終点は含まない。"""
    if start is not None and end is not None and not start < end:
        raise ValueError("--start は --end より前の日時を指定してください。")
    records = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        headers = set(reader.fieldnames or ())
        if not {"temperature_c", "rh_percent"} <= headers:
            raise ValueError("CSVに temperature_c と rh_percent の列が必要です。")
        if (start is not None or end is not None) and "timestamp" not in headers:
            raise ValueError("期間で絞り込むには timestamp 列が必要です。")
        if locations and "location" not in headers:
            raise ValueError("場所で絞り込むには location 列が必要です。")
        for row in reader:
            line = reader.line_num
            try:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError("見出しとデータの列数が一致しません。")
                temperature = float(row["temperature_c"])
                rh = float(row["rh_percent"])
                if not isfinite(temperature) or not 0.0 <= rh <= 100.0:
                    raise ValueError("乾球温度は有限値、相対湿度は0～100 %で指定してください。")
                timestamp = row.get("timestamp", "").strip()
                location = row.get("location", "").strip()
                if locations and location not in locations:
                    continue
                if start is not None or end is not None:
                    date = datetime.fromisoformat(timestamp)
                    if (start is not None and date < start) or (end is not None and date >= end):
                        continue
            except TypeError as error:
                raise ValueError(f"CSV {line} 行目と期間に指定するタイムゾーンの有無をそろえてください。") from error
            except ValueError as error:
                raise ValueError(f"CSV {line} 行目: {error}") from error
            records.append(Measurement(temperature, rh, timestamp, location, line))
    if not records:
        raise ValueError("表示できる測定点がありません。CSVと絞り込み条件を確認してください。")
    return tuple(records)


@dataclass(frozen=True)
class MeasurementData:
    rows: Sequence[Measurement]
    temperature: np.ndarray
    rh: np.ndarray
    humidity: np.ndarray
    x: np.ndarray
    dew_point: np.ndarray

    @property
    def visible(self) -> np.ndarray:
        return (
            (CHART_X_LIMITS[0] <= self.x) & (self.x <= CHART_X_LIMITS[1])
            & (CHART_HUMIDITY_LIMITS[0] <= self.humidity)
            & (self.humidity <= CHART_HUMIDITY_LIMITS[1])
        )


def prepare_measurements(rows: Sequence[Measurement], config: ChartConfig) -> MeasurementData:
    temperature = np.array([row.temperature_c for row in rows], dtype=float)
    rh = np.array([row.rh_percent for row in rows], dtype=float)
    humidity = humidity_ratio(temperature, rh, config.pressure_kpa, config.subzero_surface)
    if not np.isfinite(humidity).all() or np.any(humidity < 0.0):
        raise ValueError("測定CSVに重量絶対湿度を計算できない温湿度が含まれています。")
    vapor = rh * saturation_pressure(temperature, config.subzero_surface) / 100.0
    log_ratio = np.log(np.where(vapor > 0.0, vapor / 0.61078, np.nan))
    ice = (config.subzero_surface == "ice") & (log_ratio < 0.0)
    dew_point = np.where(ice, 265.5, 237.3) * log_ratio / (
        np.where(ice, 21.875, 17.27) - log_ratio
    )
    return MeasurementData(rows, temperature, rh, humidity, chart_temperature(temperature, humidity), dew_point)


def write_measurement_results(
    path: Path,
    data: MeasurementData,
    config: ChartConfig,
    comparison: ChartConfig | None,
    surface_temperature_c: float | None,
) -> None:
    fields = [
        "source_line", "timestamp", "location", "temperature_c", "rh_percent",
        "humidity_g_kg", "dew_point_c", "surface_temperature_c", "surface_minus_dew_point_c",
        "condensation_possible", "chart_visible",
    ]
    conditions = [(config, "")]
    if comparison is not None:
        conditions.append((comparison, "comparison_"))
    evaluations = []
    for condition, prefix in conditions:
        if condition.overlay is None:
            continue
        fields.extend(prefix + field for field in (
            "overlay", "indicator_value", "classification", "clo", "radiant_temperature_c",
        ))
        evaluations.append((
            condition, assessment_values(data.temperature, data.rh, condition),
            condition.radiant_temperature.resolve(data.temperature),
        ))

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with NamedTemporaryFile(
            mode="w", dir=path.parent, encoding="utf-8-sig", newline="", delete=False
        ) as stream:
            temporary_path = Path(stream.name)
            writer = csv.writer(stream)
            writer.writerow(fields)
            for index, (row, humidity, dew, visible) in enumerate(
                zip(data.rows, data.humidity, data.dew_point, data.visible)
            ):
                finite_dew = np.isfinite(dew)
                margin = (
                    surface_temperature_c - dew
                    if surface_temperature_c is not None and finite_dew else None
                )
                values = [
                    row.source_line, row.timestamp, row.location, row.temperature_c, row.rh_percent,
                    f"{humidity * 1000:.4f}", f"{dew:.4f}" if finite_dew else "",
                    surface_temperature_c, f"{margin:.4f}" if margin is not None else "",
                    int(margin <= 0.0) if margin is not None else "", int(visible),
                ]
                for condition, indicators, radiant in evaluations:
                    indicator = indicators[index]
                    _, classification = point_assessment(humidity, indicator, condition)
                    comfort = condition.overlay in ("comfort", "comfort-analytical")
                    values.extend((
                        condition.overlay, f"{indicator:.4f}" if np.isfinite(indicator) else "",
                        classification, condition.clothing_clo if comfort else "",
                        f"{radiant[index]:.4f}" if comfort else "",
                    ))
                writer.writerow(values)
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
