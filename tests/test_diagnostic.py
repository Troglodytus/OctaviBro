import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from diagnose_vehicle import SECTIONS, diagnose, capability_report
from octavibro.store import Store

class DiagnosticTests(unittest.TestCase):
    def test_all_sections_one_get_and_private_output(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            store = Store(root / "test.sqlite3")
            vin = "TMB00000000000000"
            payload = {"vehicle": {"vin": vin, "name": "Private Name", "licensePlate": "PRIVATE",
                       "fuelStatus": {"primaryEngineRange": {"currentFuelLevelInPercent": 45}},
                       "parkingPosition": {"latitude": 12.345, "longitude": 67.890},
                       "status": {"overall": {"locked": "YES"}},
                       "operations": [{"operationId": "startAuxiliaryHeating"}]},
                       "errors": [{"type": "ODOMETER_DISABLED", "detail": "private text"}]}
            with patch("diagnose_vehicle.requests.Session") as session:
                http = session.return_value.__enter__.return_value
                http.get.return_value.status_code = 200
                http.get.return_value.headers = {"RateLimit-Remaining": "19"}
                http.get.return_value.json.return_value = payload
                report = diagnose(vin, "synthetic-key", save_raw=True, store=store, directory=root/"raw")
                http.get.assert_called_once()
                _, kw = http.get.call_args
                self.assertEqual(set(kw["params"]["include"].split(",")), set(SECTIONS))
                self.assertTrue(kw["verify"])
                self.assertFalse(kw["allow_redirects"])
                self.assertFalse(http.trust_env)
                self.assertEqual(report["sections"]["odometer"]["errors"], ["ODOMETER_DISABLED"])
                self.assertEqual(report["sections"]["status"]["fields"]["overall"]["locked"], "str")
                output = json.dumps(report)
                for secret in (vin, "Private Name", "PRIVATE", "12.345", "67.89", "private text", "synthetic-key"):
                    self.assertNotIn(secret, output)
                self.assertTrue(report["raw_saved_locally"])
                self.assertEqual(json.loads(next((root/"raw").glob("*.json")).read_text()), payload)
                self.assertEqual(store.rows(), [])

    def test_rate_limit_respected(self):
        with tempfile.TemporaryDirectory() as d:
            store = Store(Path(d)/"test.sqlite3")
            with patch("diagnose_vehicle.requests.Session") as session:
                http = session.return_value.__enter__.return_value
                http.get.return_value.status_code = 429
                http.get.return_value.headers = {"Retry-After": "120"}
                http.get.return_value.json.return_value = {"detail":"private"}
                result = diagnose("TMB00000000000000", "fake", store=store)
                self.assertEqual(result["http_status"], 429)
                with self.assertRaisesRegex(ValueError, "Server cooldown"):
                    diagnose("TMB00000000000000", "fake", store=store)
                http.get.assert_called_once()

if __name__ == "__main__":
    unittest.main()
