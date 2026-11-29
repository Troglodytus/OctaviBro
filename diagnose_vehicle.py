"""Manual-only full capability diagnostic. No write calls or automatic retries."""
import argparse
import getpass
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import requests

from octavibro.api import BASE, seconds
from octavibro.store import Store, data_path

# All data sections documented by the public API. Operations are metadata only.
SECTIONS = {
    "info": "INFO", "status": "VEHICLE_STATUS", "fuelStatus": "FUEL_STATUS",
    "odometer": "ODOMETER", "parkingPosition": "PARKING_POSITION",
    "airConditioning": "AIR_CONDITIONING", "auxiliaryHeating": "AUXILIARY_HEATING",
    "activeVentilation": "ACTIVE_VENTILATION", "charging": "CHARGING",
    "chargingProfiles": "CHARGING_PROFILES", "operations": "OPERATIONS",
}
SAFE_OPERATIONS = {
    "startCharging", "stopCharging", "setChargingLimit", "setChargeMode",
    "updateChargingProfile", "startAirConditioning", "stopAirConditioning",
    "startAuxiliaryHeating", "stopAuxiliaryHeating", "startActiveVentilation",
    "stopActiveVentilation", "startWindowHeating", "stopWindowHeating",
}
SAFE_HEADERS = ("RateLimit-Limit", "RateLimit-Remaining", "RateLimit-Reset", "Retry-After")
PRIVATE_SUBTREES = {"parkingPosition", "chargingProfiles"}

def shape(value, depth=0):
    """Report field names and types, never actual vehicle values."""
    if depth >= 7:
        return type(value).__name__
    if isinstance(value, dict):
        result = {}
        for k, v in list(value.items())[:100]:
            # Suppress unusual/dynamic keys (VINs, coordinates, UUIDs, addresses).
            if not isinstance(k, str) or not re.fullmatch(r"[a-z][A-Za-z0-9_]{0,59}", k):
                continue
            if re.search(r"\d{4,}", k):
                continue
            result[k] = shape(v, depth+1)
        return result
    if isinstance(value, list):
        # Merge a few distinct shapes, with no array values or counts.
        types = []
        for v in value[:20]:
            item = shape(v, depth+1)
            if item not in types:
                types.append(item)
        return types
    return "null" if value is None else type(value).__name__

def capability_report(payload, status, headers):
    result = {"http_status": status, "quota": {}, "sections": {}, "error_codes": []}
    for name in SAFE_HEADERS:
        v = headers.get(name)
        if v is not None and str(v).isdigit():
            result["quota"][name] = int(v)
    if status != 200 or not isinstance(payload, dict) or not isinstance(payload.get("vehicle"), dict):
        result["note"] = "No usable vehicle object returned. No retry."
        return result
    vehicle = payload["vehicle"]
    errors = payload.get("errors", [])
    if not isinstance(errors, list):
        errors = []
    prefixes = tuple(SECTIONS.values()) + ("STATUS", "VEHICLE_INFO")
    codes = []
    for e in errors:
        if not isinstance(e, dict):
            continue
        code = e.get("type")
        if isinstance(code, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,79}", code) and any(
                code.startswith(prefix+"_") for prefix in prefixes):
            codes.append(code)
        else:
            codes.append("OTHER_ERROR_TYPE_REDACTED")
    result["error_codes"] = sorted(set(codes))
    for section, prefix in SECTIONS.items():
        value = vehicle.get(section)
        aliases = (prefix, "STATUS") if section == "status" else (prefix, "VEHICLE_INFO") if section == "info" else (prefix,)
        relevant = [c for c in codes if any(c.startswith(p+"_") for p in aliases)]
        item = {"state": "present" if value is not None else "omitted_or_null", "errors": sorted(set(relevant))}
        if value is not None:
            if section in PRIVATE_SUBTREES:
                item["fields"] = "Withheld from report (potential location data)"
            elif section == "operations":
                ops = value if isinstance(value, list) else []
                found = []
                for op in ops:
                    name = op.get("operationId") if isinstance(op, dict) else op
                    if isinstance(name, str) and name in SAFE_OPERATIONS:
                        found.append(name)
                item["known_operation_ids"] = sorted(set(found))
                item["fields"] = shape(value)
            else:
                item["fields"] = shape(value)
        result["sections"][section] = item
    result["note"] = "Field types only; actual values, timestamps and identifiers are not printed. Review before sharing."
    return result

def write_raw(payload, directory):
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid4().hex[:8] + ".json"
    path = directory / name
    # Exclusive creation; no accidental overwrites, owner-only mode on POSIX.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return path

def diagnose(vin, key, *, save_raw=False, store=None, directory=None):
    vin, key = vin.strip().upper(), key.strip()
    if not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", vin) or not key or "\r" in key or "\n" in key:
        raise ValueError("Invalid VIN or API key.")
    store = store if store is not None else Store()
    # Share the GUI's server-provided cooldown; no additional local frequency limit.
    store.reserve_request()
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.get(
                BASE + "/api/v1/vehicles/" + vin,
                headers={"X-API-Key": key, "Accept": "application/json", "User-Agent": "OctaviBro-diagnostic/0.1"},
                params={"include": ",".join(SECTIONS)},
                timeout=(10, 30), verify=True, allow_redirects=False,
            )
    except requests.RequestException:
        raise ValueError("Secure connection failed or timed out. No retry.") from None
    h = response.headers
    delay = seconds(h.get("Retry-After"))
    if response.status_code == 429 or h.get("RateLimit-Remaining") == "0":
        delay = max(delay, seconds(h.get("RateLimit-Reset")))
    if delay > 0:
        store.set("api_wait_until", time.time()+delay)
    try:
        payload = response.json()
    except ValueError:
        payload = None
    report = capability_report(payload, response.status_code, h)
    report["raw_saved_locally"] = False
    if save_raw and response.status_code == 200 and isinstance(payload, dict):
        try:
            path = write_raw(payload, directory if directory is not None else data_path().parent / "diagnostics")
        except OSError:
            report["raw_save_error"] = "Could not save local raw response."
        else:
            report["raw_saved_locally"] = True
            # The report deliberately omits the absolute path and filename.
    return report

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stdin", action="store_true", help="Read credentials via private stdin pipe from local notebook.")
    parser.add_argument("--save-raw", action="store_true", help="Save full private JSON response under local app data.")
    args = parser.parse_args()
    try:
        if args.stdin:
            config = json.load(sys.stdin)
            vin, key = config["vin"], config["key"]
        else:
            vin = getpass.getpass("VIN (hidden): ")
            key = getpass.getpass("MySkoda API key (hidden): ")
            if input("Send ONE read-only request for all data sections? [y/N]: ").strip().lower() != "y":
                print("Cancelled. No request.")
                return 0
        report = diagnose(vin, key, save_raw=args.save_raw)
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0 if report["http_status"] == 200 else 1
    except (ValueError, KeyError, TypeError, OSError):
        # Avoid dumping exceptions or raw responses that could reveal credentials.
        print("Diagnostic aborted (invalid input, server cooldown, network or local storage error). No automatic retry.", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("Cancelled. No automatic retry.", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
