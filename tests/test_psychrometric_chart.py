import csv
import tempfile
import unittest
from pathlib import Path

import matplotlib
import numpy as np

matplotlib.use("Agg")

from matplotlib import pyplot as plt  # noqa: E402
from matplotlib.backend_bases import MouseEvent  # noqa: E402

from measurements import Measurement  # noqa: E402

from psychrometric_chart import (  # noqa: E402
    CP_DA,
    CP_V,
    ChartConfig,
    ENTHALPY_AXIS_X,
    ENTHALPY_AXIS_Y,
    ENTHALPY_HUMIDITY_FACTOR,
    REFERENCE_TEMPERATURE,
    TemperatureAssumption,
    chart_temperature,
    create_chart,
    humidity_ratio,
    main,
    physical_state_mask,
    saturation_pressure,
)
from thermal_comfort import assessment_values, format_point_assessment  # noqa: E402


class PsychrometricChartTests(unittest.TestCase):
    def test_enthalpy_guide_connects_the_saturation_curve_to_the_scale(self):
        config = ChartConfig(pressure_kpa=84.0, subzero_surface="ice", points=())
        figure, axes = create_chart(config)
        try:
            guide = next(line for line in axes.lines if line.get_gid() == "enthalpy-guide-60")
            scale_x, saturation_x = guide.get_xdata()
            scale_y, saturation_y = guide.get_ydata()
            self.assertAlmostEqual(scale_y, np.interp(scale_x, ENTHALPY_AXIS_X, ENTHALPY_AXIS_Y))
            np.testing.assert_allclose(
                CP_DA * guide.get_xdata() + ENTHALPY_HUMIDITY_FACTOR * guide.get_ydata(), 60.0,
            )
            skew = saturation_y * CP_V / CP_DA
            dry_bulb = (saturation_x + skew * REFERENCE_TEMPERATURE) / (1.0 + skew)
            self.assertAlmostEqual(humidity_ratio(dry_bulb, 100.0, 84.0, "ice"), saturation_y, places=7)
            self.assertTrue(any(
                len(line.get_xdata()) > 2
                and line.get_color() == "blue"
                and line.get_xdata()[0] == saturation_x
                and line.get_ydata()[0] == saturation_y
                for line in axes.lines
            ))
        finally:
            plt.close(figure)

    def test_csv_filter_density_comparison_and_results(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, results, chart = (root / name for name in ("source.csv", "results.csv", "chart.svg"))
            source.write_text(
                "timestamp,location,temperature_c,rh_percent\n"
                "2026-07-24T09:00,会議室,24,50\n"
                "2026-07-24T13:00,廊下,28,80\n"
                "2026-07-25T00:00,会議室,27,65\n",
                encoding="utf-8-sig",
            )
            self.assertEqual(main([
                "--csv", str(source), "--output", str(chart), "--results-csv", str(results),
                "--location", "会議室", "--start", "2026-07-24", "--end", "2026-07-25",
                "--overlay", "comfort-analytical", "--compare-clo", "1.0", "--density",
                "--surface-temperature", "12",
            ]), 0)
            with results.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["source_line"], "2")
            self.assertEqual(rows[0]["comparison_clo"], "1.0")
            self.assertTrue(rows[0]["comparison_classification"])
            self.assertEqual(rows[0]["condensation_possible"], "1")
            self.assertAlmostEqual(float(rows[0]["dew_point_c"]), 12.95, delta=0.12)
            self.assertGreater(chart.stat().st_size, 1000)

    def test_csv_point_hover_shows_measurement_details(self):
        record = Measurement(24.0, 50.0, "2026-07-24T09:00", "会議室", 2)
        figure, axes = create_chart(
            ChartConfig(overlay="comfort", points=()), measurements=(record,), surface_temperature_c=12.0,
        )
        try:
            figure.canvas.draw()
            humidity = humidity_ratio(24.0, 50.0)
            x, y = axes.transData.transform((chart_temperature(24.0, humidity), humidity))
            event = MouseEvent("motion_notify_event", figure.canvas, x, y)
            figure.canvas.callbacks.process("motion_notify_event", event)
            details = [artist.get_text() for artist in axes.texts if artist.get_visible()]
            self.assertTrue(any("会議室" in label and "結露の可能性" in label for label in details))
        finally:
            plt.close(figure)

    def test_water_is_the_default_below_freezing(self):
        self.assertAlmostEqual(
            saturation_pressure(-10.0),
            saturation_pressure(-10.0, "water"),
        )
        self.assertGreater(
            saturation_pressure(-10.0, "water"),
            saturation_pressure(-10.0, "ice"),
        )

    def test_water_and_ice_are_equal_at_and_above_zero(self):
        for temperature in (0.0, 20.0):
            self.assertAlmostEqual(
                saturation_pressure(temperature, "water"),
                saturation_pressure(temperature, "ice"),
            )

    def test_lower_pressure_increases_humidity_ratio(self):
        sea_level = humidity_ratio(25.0, 50.0, 101.325)
        high_altitude = humidity_ratio(25.0, 50.0, 80.0)
        self.assertGreater(high_altitude, sea_level)

    def test_chart_temperature_is_finite_at_old_singularity(self):
        value = chart_temperature(50.0, 0.0)
        self.assertTrue(np.isfinite(value))
        self.assertEqual(value, 50.0)

    def test_dry_bulb_line_leans_left_below_reference_temperature(self):
        temperature = 20.0
        low_humidity = chart_temperature(temperature, 0.005)
        high_humidity = chart_temperature(temperature, 0.020)
        self.assertLess(high_humidity, low_humidity)

    def test_chart_transform_matches_original_formula(self):
        temperature = 26.0
        humidity = 0.010
        enthalpy_value = CP_DA * temperature + humidity * (2501.0 + 1.86 * temperature)
        x_at_50 = (enthalpy_value - CP_DA * 50.0) / (2501.0 + 1.86 * 50.0)
        t_at_zero_humidity = enthalpy_value / CP_DA
        slope = x_at_50 / (50.0 - t_at_zero_humidity)
        original = 50.0 - (x_at_50 - humidity) / slope
        self.assertAlmostEqual(chart_temperature(temperature, humidity), original)

    def test_physical_mask_rejects_supersaturation(self):
        config = ChartConfig()
        temperature = np.array([20.0, 20.0])
        saturation = humidity_ratio(20.0, 100.0)
        humidity = np.array([saturation * 0.9, saturation * 1.1])
        np.testing.assert_array_equal(
            physical_state_mask(temperature, humidity, config),
            np.array([True, False]),
        )

    def test_svg_is_generated_for_both_subzero_modes(self):
        with tempfile.TemporaryDirectory() as directory:
            for surface in ("water", "ice"):
                figure, _ = create_chart(ChartConfig(subzero_surface=surface))
                output = Path(directory) / f"chart-{surface}.svg"
                figure.savefig(output)
                self.assertGreater(output.stat().st_size, 1000)

    def test_wbgt_solar_weighting_with_saturated_air(self):
        # 100% RHでは通風湿球温度が乾球温度と等しい。
        globe = TemperatureAssumption(fixed_c=40.0)
        for direct_sun, expected in ((False, 33.0), (True, 32.0)):
            with self.subTest(direct_sun=direct_sun):
                config = ChartConfig(
                    overlay="wbgt", globe_temperature=globe, direct_sun=direct_sun
                )
                self.assertAlmostEqual(float(assessment_values(30.0, 100.0, config)), expected, places=6)

    def test_indoor_option_selects_wbgt_and_exports_result(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, results, chart = (root / name for name in ("source.csv", "results.csv", "chart.svg"))
            source.write_text("temperature_c,rh_percent\n28,100\n", encoding="utf-8")
            self.assertEqual(main([
                "--indoor", "--csv", str(source), "--results-csv", str(results),
                "--output", str(chart),
            ]), 0)
            with results.open(encoding="utf-8-sig", newline="") as stream:
                row = next(csv.DictReader(stream))
            self.assertEqual(row["overlay"], "wbgt")
            self.assertAlmostEqual(float(row["indicator_value"]), 28.0)
            self.assertEqual(row["classification"], "厳重警戒")
            self.assertIn("屋内・日射なし", chart.read_text(encoding="utf-8"))

    def test_ashrae_comfort_pmv_matches_appendix_b_examples(self):
        # Figure 5.3.1用の公開計算例（Appendix B、Run 4～7）。
        for temp, rh, clo, expected in (
            (21.2, 20.0, 1.0, -0.5),
            (23.6, 67.0, 0.5, -0.5),
            (26.8, 56.0, 0.5, 0.5),
            (27.9, 13.0, 0.5, 0.5),
        ):
            with self.subTest(temp=temp, rh=rh):
                config = ChartConfig(overlay="comfort-analytical", clothing_clo=clo, metabolic_met=1.1)
                self.assertAlmostEqual(float(assessment_values(temp, rh, config)), expected, places=1)

    def test_ashrae_comfort_requires_set_above_average_speed_limit(self):
        with self.assertRaisesRegex(ValueError, "SET"):
            ChartConfig(overlay="comfort", air_speed_m_s=0.21)
        config = ChartConfig(overlay="comfort-analytical", air_speed_m_s=0.25, average_air_speed_m_s=0.2)
        self.assertTrue(np.isfinite(assessment_values(25.0, 90.0, config)))

    def test_ashrae_graphic_clothing_membership_and_humidity_limit(self):
        config = ChartConfig(overlay="comfort", clothing_clo=0.75)
        cool = format_point_assessment(22.0, 50.0, humidity_ratio(22.0, 50.0), config)
        warm = format_point_assessment(26.5, 45.0, humidity_ratio(26.5, 45.0), config)
        self.assertTrue(cool.endswith("快適 1 clo"))
        self.assertTrue(warm.endswith("快適 0.5 clo"))
        at_limit = format_point_assessment(23.75, 65.0, 0.012, config)
        above_limit = format_point_assessment(23.75, 65.0, 0.01201, config)
        self.assertIn("快適 1 clo / 0.5 clo / 0.75 clo", at_limit)
        self.assertIn("図式法の適用外", above_limit)

    def test_overlay_modes_draw_regions_and_classify_points(self):
        for mode, legend_size, label in (
            ("wbgt", 5, "WBGT 推定"),
            ("comfort", 2, "快適"),
            ("comfort-analytical", 1, "快適"),
        ):
            with self.subTest(mode=mode):
                figure, axes = create_chart(ChartConfig(overlay=mode, points=((25.0, 50.0),)))
                try:
                    self.assertTrue(axes.collections)
                    self.assertEqual(len(axes.get_legend().get_texts()), legend_size)
                    point_labels = [text.get_text() for text in axes.texts if "25.0 ℃, 50.0 %" in text.get_text()]
                    self.assertEqual(len(point_labels), 1)
                    self.assertIn(label, point_labels[0])
                finally:
                    plt.close(figure)


if __name__ == "__main__":
    unittest.main()
