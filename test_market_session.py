"""Offline checks for the real refresh entry point; no live prices."""
import csv
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import refresh
from market_session import check_snapshot, session_pair, validated_closes
from pandas import Series, DatetimeIndex

US = refresh.EXCHANGE == "XNAS"

def dt(x):
    return datetime.fromisoformat(x)

class RefreshTests(unittest.TestCase):
    def test_dst_holiday_early_close_and_krx(self):
        self.assertIsNone(session_pair("XNAS", dt("2026-11-30T20:57:24+00:00")))
        self.assertIsNone(session_pair("XNAS", dt("2026-11-26T23:00:00+00:00")))
        self.assertIsNone(session_pair("XNAS", dt("2026-11-29T23:00:00+00:00")))
        self.assertIsNone(session_pair("XNAS", dt("2026-11-27T18:05:00+00:00")))
        self.assertEqual(session_pair("XNAS", dt("2026-11-27T18:10:00+00:00")), ("2026-11-27", "2026-11-25"))
        self.assertEqual(session_pair("XNAS", dt("2026-11-30T21:10:00+00:00")), ("2026-11-30", "2026-11-27"))
        self.assertEqual(session_pair("XNAS", dt("2026-07-06T20:10:00+00:00")), ("2026-07-06", "2026-07-02"))
        self.assertIsNone(session_pair("XKRX", dt("2026-12-01T00:24:14+00:00")))
        self.assertEqual(session_pair("XKRX", dt("2026-12-01T06:40:00+00:00")), ("2026-12-01", "2026-11-30"))
        self.assertIsNone(session_pair("XKRX", dt("2026-12-25T08:00:00+00:00")))

    def test_stale_or_nonadjacent_source_rejected(self):
        pair = ("2026-11-30", "2026-11-27")
        for dates in (["2026-11-19", "2026-11-30"], ["2026-11-25", "2026-11-27"],
                      ["2026-11-27", "2026-11-30", "2026-12-01"],
                      ["2026-11-27", "2026-11-27", "2026-11-30"]):
            with self.subTest(dates=dates), self.assertRaises(ValueError):
                validated_closes(Series([89.] * len(dates), index=DatetimeIndex(dates)), pair, "XNAS")
        self.assertEqual(validated_closes(Series([84., 89.], index=DatetimeIndex(list(reversed(pair)), tz="America/New_York")),
                                          pair, "XNAS")[-1], ("2026-11-30", 89.))

    def test_same_session_coverage_and_monotonic_date(self):
        prior = {"date": "2026-11-30", "available_inputs": ["live_iv", "tech"]}
        with self.assertRaises(ValueError):
            check_snapshot(prior, {"date": "2026-11-30"}, ["tech"])
        with self.assertRaises(ValueError):
            check_snapshot(prior, {"date": "2026-11-27"}, ["live_iv", "tech"])
        check_snapshot(prior, {"date": "2026-11-30"}, ["tech", "live_iv", "peer"])

    def test_pinned_intraday_refresh_does_not_even_fetch(self):
        t = "2026-11-30T20:57:24+00:00" if US else "2026-12-01T00:24:14+00:00"
        with patch.object(refresh, "fetch_market") as fetch:
            refresh.main(dt(t))
            fetch.assert_not_called()

    def test_refresh_entrypoint_writes_aligned_history_and_render(self):
        t = dt("2026-11-30T21:30:00+00:00" if US else "2026-12-01T06:50:00+00:00")
        current, prior = session_pair(refresh.EXCHANGE, t)
        px = "sndk" if US else "kospi"
        m = {"date": current, "previous_session": prior, px: 105., px + "_prev": 100., px + "_chg": 5.0}
        if US:
            m.update(rsi=42., sma50=105., ema21=102., sndk_5d=3., peer_5d=2.,
                     overnight=1., neocloud_5d=2., iv30=25.)
        else:
            m.update(k200=800., hynix=1250000., samsung=100000., usdkrw=1400.,
                     concentration=.4, decl_frac=.5, adv=400, dec=400,
                     upshadow=.2, volratio=1.3, us_ai=2., usdkrw_mom=.02,
                     samsung_ret=.04, hynix_ret=.02)
        real_state = Path(refresh.P("state.json")).read_bytes()
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            (base / "state.json").write_bytes(real_state)
            with (base / "data_history.csv").open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=refresh.HCOLS)
                w.writeheader()
                for stamp in sorted(refresh.QUARANTINED):
                    w.writerow({"date": stamp, px: 999.})
            with patch.object(refresh, "P", lambda fn: str(base / fn)), \
                 patch.object(refresh, "HIST", str(base / "data_history.csv")), \
                 patch.object(refresh, "fetch_market", return_value=m), \
                 patch.object(refresh, "fetch_vkospi", return_value=25., create=True):
                refresh.main(t)
                status = json.loads((base / "status.json").read_text(encoding="utf-8"))
                self.assertTrue(status["session_verified"])
                self.assertEqual((status["date"], status["previous_session"], status["previous_close"]), (current, prior, 100.))
                self.assertTrue(status["refreshed"].endswith("-05:00" if US else "+09:00"))
                html = (base / "index.html").read_text(encoding="utf-8")
                self.assertIn(current, html)
                if US:
                    self.assertIn("16:30 ET", html)
                with (base / "data_history.csv").open(encoding="utf-8") as f:
                    rows = list(csv.DictReader(f))
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["date"], current)
                self.assertAlmostEqual(float(rows[0][px + "_chg"]), 5.0)
                files = ["data_history.csv", "index.html", "status.json"]
                before = {f: (base / f).read_bytes() for f in files}
                # A prior committed snapshot must survive the next stale fetch.
                with patch.object(refresh, "fetch_market", side_effect=ValueError("invalid pair")), self.assertRaises(ValueError):
                    refresh.main(t)
                self.assertEqual(before, {f: (base / f).read_bytes() for f in files})
