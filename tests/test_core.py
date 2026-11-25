import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch, MagicMock

import requests
from octavibro import analytics, api
from octavibro.store import Store, normalise

VIN = "TMB00000000000000"  # synthetic; never used in a real network call
KEY = "fake-key"
START = "2026-07-01"
CAPTURED = "2026-07-02T12:00:00Z"

class OfflineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name)/"test.sqlite3")

    def event(self, kind, at, **kw):
        return self.store.save(dict(kind=kind, at=at, **kw))

    def test_price_edit_and_duplicate(self):
        r = dict(kind="refuel", at="2026-07-02", litres=40, unit_price=1.5)
        self.assertTrue(self.store.save(r))
        self.assertFalse(self.store.save(r))
        row = self.store.rows()[0]
        self.assertEqual(row["total"], 60)
        self.store.save(dict(r, unit_price=None, total=64), row["id"])
        self.assertAlmostEqual(self.store.rows()[0]["unit_price"], 1.6)

    def test_unknown_receipt_cost(self):
        self.event("refuel", "2026-07-02", litres=40)
        b = analytics.calculate(self.store.rows(), "total", end="2026-07-31")["Total"]
        self.assertEqual(b["unknown_cost"], 1)
        self.assertIsNone(b["cost_km"])

    def test_full_to_full(self):
        self.event("refuel", "2026-07-02", litres=40, odometer=1000, total=60, full=True)
        self.event("refuel", "2026-07-05", litres=10, odometer=1100, total=15)
        self.event("refuel", "2026-07-12", litres=30, odometer=1600, total=45, full=True)
        b = analytics.calculate(self.store.rows(), "total", end="2026-07-31")["Total"]
        self.assertAlmostEqual(b["purchased"], 80)
        self.assertAlmostEqual(b["spent"], 120)
        self.assertAlmostEqual(b["km"], 600)
        self.assertAlmostEqual(b["consumed"], 40)
        self.assertAlmostEqual(b["l100"], 40/600*100)
        self.assertAlmostEqual(b["cost_km"], .1)
        self.assertAlmostEqual(b["matched_km"], 600)

    def test_trip_mode_does_not_double_count(self):
        self.event("reading", "2026-07-02", odometer=1000)
        self.event("reading", "2026-07-03", odometer=1100)
        self.event("trip", "2026-07-03", distance=100, litres=5)
        self.event("refuel", "2026-07-03", litres=40, total=60)
        b = analytics.calculate(self.store.rows(), "total", "trips", end="2026-07-31")["Total"]
        self.assertEqual(b["km"], 100)
        self.assertEqual(b["l100"], 5)
        self.assertAlmostEqual(b["cost100"], 7.5)

    def test_candidate_never_creates_purchase(self):
        self.event("reading", "2026-07-02", fuel_pct=10)
        self.event("reading", "2026-07-03", fuel_pct=80)
        result = analytics.candidates(self.store.rows(), 50)
        self.assertEqual(result[0]["net_litres"], 35)
        self.assertEqual(len(self.store.rows()), 2)
        self.event("refuel", "2026-07-03", litres=35)
        self.assertEqual(analytics.candidates(self.store.rows(), 50), [])

    def test_manual_attempts_no_local_cap_or_legacy_lock(self):
        start = 2_000_000_000
        self.store.set("api_blocked", "FUEL_STATUS_DISABLED")
        self.store.reserve_request(start)
        other = Store(self.store.path)
        for i in range(1, 25):
            other.reserve_request(start+i)
        with other.connect() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 25)

    def test_disabled_response(self):
        data = {"vehicle": {}, "errors":[{"type":"FUEL_STATUS_DISABLED"},{"type":"ODOMETER_DISABLED"}]}
        with patch("octavibro.api.requests.Session") as session:
            http = session.return_value.__enter__.return_value
            http.get.return_value.status_code = 200
            http.get.return_value.headers = {"RateLimit-Limit":"20","RateLimit-Remaining":"19"}
            http.get.return_value.json.return_value = data
            result = api.sync(self.store, VIN, KEY)
            self.assertIn("0 new", result)
            self.assertEqual(self.store.rows(), [])
            self.assertIn("FUEL_STATUS_DISABLED", result)
            self.assertFalse(self.store.get("api_blocked"))
            self.assertIn("0 new", api.sync(self.store, VIN, KEY))
            self.assertEqual(http.get.call_count, 2)
            args, kw = http.get.call_args
            self.assertEqual(args[0], api.BASE+"/api/v1/vehicles/"+VIN)
            self.assertEqual(kw["params"], {"include":"fuelStatus,odometer"})
            self.assertEqual(kw["headers"]["X-API-Key"], KEY)
            self.assertTrue(kw["verify"])
            self.assertFalse(kw["allow_redirects"])
            self.assertFalse(http.trust_env)

    def test_payload_capture_and_missing(self):
        data = {"vehicle":{"fuelStatus":{"primaryEngineRange":{"currentFuelLevelInPercent":0},
                "carCapturedTimestamp":CAPTURED},"odometer":{"mileageInKm":1234,"carCapturedTimestamp":CAPTURED}},
                "errors":[]}
        rows, codes = api.parse_payload(data)
        self.assertEqual(rows[0]["fuel_pct"], 0)
        self.assertEqual(rows[0]["odometer"], 1234)
        self.assertEqual(codes, [])
        del data["vehicle"]["odometer"]["carCapturedTimestamp"]
        rows, _ = api.parse_payload(data)
        self.assertNotIn("odometer", rows[0])

    def test_timeout_no_retry(self):
        with patch("octavibro.api.requests.Session") as session:
            http = session.return_value.__enter__.return_value
            http.get.side_effect = requests.Timeout()
            with self.assertRaisesRegex(ValueError, "No retry"):
                api.sync(self.store, VIN, KEY)
            http.get.assert_called_once()

    def test_rejected_credentials_do_not_lock_manual_retry(self):
        with patch("octavibro.api.requests.Session") as session:
            http = session.return_value.__enter__.return_value
            http.get.return_value.status_code = 401
            http.get.return_value.headers = {}
            for _ in range(2):
                with self.assertRaisesRegex(ValueError, "HTTP 401"):
                    api.sync(self.store, VIN, KEY)
            self.assertEqual(http.get.call_count, 2)
            self.assertFalse(self.store.get("api_blocked"))

    def test_explicit_quota_reset_without_artificial_floor(self):
        with patch("octavibro.api.requests.Session") as session:
            http = session.return_value.__enter__.return_value
            http.get.return_value.status_code = 200
            http.get.return_value.headers = {"RateLimit-Remaining":"0","RateLimit-Reset":"10"}
            http.get.return_value.json.return_value = {"vehicle":{},"errors":[]}
            import time
            before = time.time()
            api.sync(self.store, VIN, KEY)
            until = float(self.store.get("api_wait_until"))
            self.assertGreaterEqual(until, before+10)
            self.assertLess(until, before+15)
            with self.assertRaisesRegex(ValueError, "Server cooldown"):
                api.sync(self.store, VIN, KEY)
            http.get.assert_called_once()

    def test_server_cooldown(self):
        with patch("octavibro.api.requests.Session") as session:
            http = session.return_value.__enter__.return_value
            http.get.return_value.status_code = 429
            http.get.return_value.headers = {"Retry-After":"7200"}
            with self.assertRaises(ValueError):
                api.sync(self.store, VIN, KEY)
            self.assertGreater(float(self.store.get("api_wait_until")), 0)
            with self.assertRaisesRegex(ValueError, "Server cooldown"):
                api.sync(self.store, VIN, KEY)
            http.get.assert_called_once()

    def test_csv_import_atomic_and_roundtrip(self):
        p = Path(self.temp.name)/"in.csv"
        p.write_text("kind,at,litres,total,odometer\nrefuel,2026-07-02,40,60,1000\nrefuel,invalid,20,30,1100\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.store.import_csv(p)
        self.assertEqual(self.store.rows(), [])
        p.write_text("kind,at,litres,total,odometer\nrefuel,2026-07-02,40,60,1000\n", encoding="utf-8")
        self.assertEqual(self.store.import_csv(p), (1,0))
        self.assertEqual(self.store.import_csv(p), (0,1))
        out = Path(self.temp.name)/"out.csv"
        self.store.export_csv(out)
        self.assertEqual(self.store.import_csv(out), (0,1))

    def test_empty_does_not_fabricate_zero(self):
        self.assertEqual(analytics.calculate([], "total", end="2026-07-31"), {})

    def test_reject_infinity_and_invalid_dates(self):
        with self.assertRaises(ValueError):
            normalise(dict(kind="reading", at="2026-07-02", odometer="inf"))
        with self.assertRaises(ValueError):
            normalise(dict(kind="reading", at="2026-06-30", odometer=500))

if __name__ == "__main__":
    unittest.main()
