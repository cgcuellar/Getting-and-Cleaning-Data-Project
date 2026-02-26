import csv
import tempfile
import unittest

from vwap_strategy_analysis import analyze, load_bars


class VwapStrategyTests(unittest.TestCase):
    def test_detects_success_case(self):
        rows = [
            # Premarket surge: low=1.00, high=1.20 (+20%)
            ["04:00:00", 1.00, 1.02, 1.00, 1.01, 1000, "ABC", "2024-01-02"],
            ["07:00:00", 1.01, 1.20, 1.00, 1.18, 2000, "ABC", "2024-01-02"],
            # Regular bars: first bar sets VWAP; second dips below VWAP; third reclaims PM high
            ["09:30:00", 1.15, 1.17, 1.15, 1.16, 10000, "ABC", "2024-01-02"],
            ["09:35:00", 1.10, 1.12, 1.05, 1.08, 8000, "ABC", "2024-01-02"],
            ["10:00:00", 1.18, 1.21, 1.17, 1.20, 9000, "ABC", "2024-01-02"],
        ]

        with tempfile.NamedTemporaryFile("w", newline="", suffix=".csv") as tf:
            writer = csv.writer(tf)
            writer.writerow(["time", "open", "high", "low", "close", "volume", "symbol", "date"])
            writer.writerows(rows)
            tf.flush()

            bars = load_bars(tf.name, "America/New_York")
            results = analyze(bars)

        self.assertEqual(len(results), 1)
        day = results[0]
        self.assertTrue(day.surged)
        self.assertIsNotNone(day.first_below_vwap_at)
        self.assertTrue(day.reclaimed_premarket_high)

    def test_vwap_includes_premarket_data(self):
        rows = [
            # Premarket sets high VWAP anchor (close=2.00)
            ["04:00:00", 1.80, 2.00, 1.75, 2.00, 1000, "XYZ", "2024-01-03"],
            ["07:00:00", 1.90, 2.20, 1.85, 2.10, 1000, "XYZ", "2024-01-03"],
            # First regular bar low is below PM-inclusive VWAP
            ["09:30:00", 1.00, 1.05, 0.95, 1.00, 1000, "XYZ", "2024-01-03"],
            ["10:00:00", 2.10, 2.30, 2.00, 2.25, 1500, "XYZ", "2024-01-03"],
        ]

        with tempfile.NamedTemporaryFile("w", newline="", suffix=".csv") as tf:
            writer = csv.writer(tf)
            writer.writerow(["time", "open", "high", "low", "close", "volume", "symbol", "date"])
            writer.writerows(rows)
            tf.flush()

            bars = load_bars(tf.name, "America/New_York")
            results = analyze(bars)

        day = results[0]
        self.assertTrue(day.surged)
        self.assertIsNotNone(day.first_below_vwap_at)
        self.assertIn("T09:30:00", day.first_below_vwap_at)


if __name__ == "__main__":
    unittest.main()
