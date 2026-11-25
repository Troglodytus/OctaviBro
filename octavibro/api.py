"""Single fixed GET endpoint. No write methods, background jobs, or automatic retries."""
import math
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests

BASE = "https://public.api.connect.skoda-auto.cz"

def numeric(x, maximum=None):
    if isinstance(x, bool) or not isinstance(x, (float, int)):
        return None
    if not math.isfinite(x) or x < 0 or (maximum is not None and x > maximum):
        return None
    return x

def section(obj, key):
    v = obj.get(key)
    return v if isinstance(v, dict) else {}

def parse_payload(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("vehicle"), dict):
        raise ValueError("Unexpected response structure; no measurements saved.")
    v = payload["vehicle"]
    errors = payload.get("errors", [])
    if not isinstance(errors, list):
        raise ValueError("Unexpected error structure.")
    codes = [e["type"] for e in errors if isinstance(e, dict) and isinstance(e.get("type"), str)
             and re.fullmatch(r"[A-Z][A-Z0-9_]{0,79}", e["type"])]
    fuel, odo = section(v, "fuelStatus"), section(v, "odometer")
    engine = next((e for e in (section(fuel, "primaryEngineRange"), section(fuel, "secondaryEngineRange"))
                   if numeric(e.get("currentFuelLevelInPercent"), 100) is not None), {})
    parts = [
        (odo, "odometer", numeric(odo.get("mileageInKm")), "ODOMETER"),
        (fuel, "fuel_pct", numeric(engine.get("currentFuelLevelInPercent"), 100), "FUEL_STATUS"),
    ]
    by_time = {}
    for obj, key, value, prefix in parts:
        if value is None or any(c.startswith(prefix+"_") for c in codes):
            continue
        # Do not invent a capture timestamp from the request time.
        try:
            dt = datetime.fromisoformat(obj["carCapturedTimestamp"].replace("Z", "+00:00"))
            if dt.tzinfo is None:
                continue
            local = dt.astimezone().replace(tzinfo=None).isoformat(timespec="seconds")
        except (KeyError, AttributeError, TypeError, ValueError, OverflowError):
            continue
        by_time.setdefault(local, {"kind": "reading", "at": local, "source": "api"})[key] = value
    return list(by_time.values()), codes

def seconds(value):
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        try:
            return max(0, math.ceil(parsedate_to_datetime(value).timestamp() - time.time()))
        except (TypeError, ValueError, OverflowError, AttributeError):
            return 0

def sync(store, vin, key):
    vin = vin.strip().upper()
    key = key.strip()
    if not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", vin) or not key or "\r" in key or "\n" in key:
        raise ValueError("Enter a valid 17-character VIN and API key.")
    store.reserve_request()
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.get(BASE + "/api/v1/vehicles/" + vin,
                                   headers={"X-API-Key": key, "Accept": "application/json", "User-Agent": "OctaviBro/0.1"},
                                   params={"include": "fuelStatus,odometer"},
                                   timeout=(10, 25), verify=True, allow_redirects=False)
    except requests.RequestException:
        raise ValueError("Secure connection failed or timed out. No retry made.") from None
    h = response.headers
    if response.status_code == 429 or h.get("RateLimit-Remaining") == "0" or h.get("Retry-After"):
        delay = max(seconds(h.get("Retry-After")), seconds(h.get("RateLimit-Reset")), 3600 if response.status_code == 429 else 900)
        store.set("api_wait_until", time.time()+delay)
    if response.status_code in (401, 403):
        store.set("api_blocked", "Credentials rejected")
    if response.status_code != 200:
        raise ValueError(f"HTTP {response.status_code}. No retry made.")
    expiry = h.get("X-API-Key-Expires-At", "")
    if expiry:
        try:
            store.set("key_expiry", datetime.fromisoformat(expiry.replace("Z", "+00:00")).isoformat())
        except ValueError:
            pass
    try:
        payload = response.json()
    except ValueError:
        raise ValueError("Invalid JSON response. No measurements saved.") from None
    rows, codes = parse_payload(payload)
    disabled = [c for c in codes if c in ("FUEL_STATUS_DISABLED", "ODOMETER_DISABLED")]
    if disabled:
        store.set("api_blocked", ", ".join(disabled))
    saved = 0
    for row in rows:
        try:
            saved += int(store.save(row))
        except ValueError:
            # Out-of-window/stale future values are not observations in this ledger.
            continue
    status = "HTTP 200 | " + (", ".join(codes) if codes else "No section errors")
    status += f" | {saved} new reading(s)"
    if not rows:
        status += " | No usable timestamped fuel/mileage data"
    store.set("last_api_status", status)
    return status
