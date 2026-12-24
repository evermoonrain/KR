"""단위 테스트: python -m unittest discover tests"""
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))
from stock_scanner import indicators, providers, tracking  # noqa: E402
from stock_scanner.classify import classify  # noqa: E402
from stock_scanner.config import Config  # noqa: E402


def synthetic(days=400, seed=1, trend=0.0):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=days)
    close = 100 * np.exp(np.cumsum(rng.normal(trend, 0.015, days)))
    return pd.DataFrame({
        "Open": close, "High": close * 1.01, "Low": close * 0.99,
        "Close": close, "Volume": rng.integers(1000, 5000, days).astype(float),
    }, index=dates)


class TestIndicators(unittest.TestCase):
    def test_kdj_range(self):
        kdj = indicators.l2kdj(synthetic())
        self.assertTrue(kdj["K"].between(-5, 105).all())

    def test_rsi_extremes(self):
        up = synthetic(trend=0.01)
        self.assertGreater(indicators.rsi(up).iloc[-1], 70)

    def test_macd_sign(self):
        mac = indicators.macd(synthetic(trend=0.005))
        self.assertGreater(mac["MACD"].iloc[-1], 0)


class TestDataQuality(unittest.TestCase):
    def test_stale_rejected(self):
        cfg = Config()
        old = synthetic()
        old.index = old.index - timedelta(days=30)
        with self.assertRaises(providers.DataQualityError):
            providers.validate_daily(old, cfg)

    def test_incomplete_bar_dropped(self):
        cfg = Config()
        df = synthetic()
        df.iloc[-1, df.columns.get_loc("Close")] = np.nan
        out = providers.validate_daily(df, cfg)
        self.assertEqual(len(out), len(df) - 1)

    def test_weekly_excludes_unfinished(self):
        df = synthetic()
        weekly = providers.resample_completed(df, "W-FRI")
        self.assertLessEqual(weekly.index[-1].date(), df.index[-1].date())


class TestClassifyAndTracking(unittest.TestCase):
    def test_classify_returns_stage_or_none(self):
        cfg = Config()
        df = synthetic()
        snaps = {tf: indicators.timeframe_snapshot(
            df if tf == "daily" else providers.resample_completed(
                df, "W-FRI" if tf == "weekly" else "ME"), cfg)
            for tf in ("daily", "weekly", "monthly")}
        result = classify(snaps, {"volume_ratio": 1.0, "cmf": 0.1, "bb_mid_pct": 0})
        self.assertIn(result["stage"], {"step1", "step2", "step3", "above0", None})
        self.assertIsInstance(result["score"], int)

    def test_tracking_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = tracking.connect(Path(tmp) / "t.db")
            rows = [{"code": "005930", "name": "삼성전자", "market": "KOSPI",
                     "stage": "step2", "score": 70, "ref_k": 30.0, "close": 100.0}]
            tracking.record_scan(conn, "2026-01-02", "test", 1, rows)
            hist = synthetic(days=30)
            hist.index = pd.bdate_range("2026-01-05", periods=30)
            hist["Close"] = np.linspace(100, 110, 30)
            hist["High"] = hist["Close"] * 1.01
            hist["Low"] = hist["Close"] * 0.99
            self.assertGreater(tracking.update_outcomes(conn, {"005930": hist}), 0)
            report = tracking.pattern_report(conn, 10)
            self.assertEqual(report[0]["stage"], "step2")
            self.assertFalse(report[0]["sample_ok"])  # 표본 1개 = 부족 표시


if __name__ == "__main__":
    unittest.main()
