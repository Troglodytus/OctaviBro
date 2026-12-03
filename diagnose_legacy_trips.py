"""Local-only diagnostic for the legacy MySkoda mobile-service library.

Do not run in a cloud notebook or on a schedule. No vehicle commands, MQTT,
or application-level retries. Login itself involves several HTTP exchanges.
"""
import argparse
import asyncio
import getpass
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

METHODS = (
    "get_single_trip_statistics",
    "get_trip_statistics",
    "get_driving_score",
    "get_health",
    "get_maintenance",
    "get_maintenance_report",
    "get_positions",
    "get_parking_position",
    "get_info",
    "get_vehicle_info",
    "get_vehicle_equipment",
)

def shape(v, depth=0):
    if depth >= 9:
        return type(v).__name__
    if isinstance(v, dict):
        return {k: shape(x, depth+1) for k, x in list(v.items())[:100]
                if re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]{0,59}", k)
                and not re.search(r"\d{4,}", k)}
    if isinstance(v, list):
        variants = []
        for x in v[:20]:
            item = shape(x, depth+1)
            if item not in variants:
                variants.append(item)
        return {"count": len(v), "item_shapes": variants}
    return "null" if v is None else type(v).__name__

def save_private(name, raw):
    base = Path(os.environ.get("LOCALAPPDATA", Path.home()/".local"/"share"))
    path = base/"OctaviBro"/"legacy_diagnostics"
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    file = path/(datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"_"+name+"_"+uuid4().hex[:8]+".json")
    fd = os.open(file, os.O_CREAT|os.O_EXCL|os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False, indent=2)

def error_info(exc):
    status = getattr(exc, "status", None)
    if not isinstance(status, int):
        status = getattr(exc, "status_code", None)
    if not isinstance(status, int):
        status = None
    return {"exception": type(exc).__name__, "http_status": status}

async def run(args, email, password, vin):
    from aiohttp import ClientSession, ClientTimeout
    from myskoda import MySkoda
    report = {"login": "not_attempted", "endpoints": {}}
    async with ClientSession(timeout=ClientTimeout(total=40), trust_env=False) as session:
        client = MySkoda(session, mqtt_enabled=False)
        try:
            print("Authenticating once...", flush=True)
            try:
                await asyncio.wait_for(client.connect(email=email, password=password), timeout=90)
            except Exception as exc:
                report["login"] = "failed"
                report["login_error"] = error_info(exc)
                return report
            report["login"] = "successful"
            # Verify account ownership before requesting vehicle data.
            try:
                vins = await asyncio.wait_for(client.list_vehicle_vins(), timeout=40)
            except Exception as exc:
                report["garage_error"] = error_info(exc)
                return report
            if vin not in [str(v).upper() for v in vins]:
                report["vehicle"] = "VIN not listed in this account"
                return report
            report["vehicle"] = "VIN matched"
            if args.token_only:
                token = client.authorization.idk_session.access_token
                base = Path(os.environ.get("LOCALAPPDATA", Path.home()/".local"/"share"))
                folder = base/"OctaviBro"/"legacy_diagnostics"
                folder.mkdir(parents=True, exist_ok=True, mode=0o700)
                path = folder/("access_token_"+uuid4().hex[:8]+".txt")
                fd = os.open(path, os.O_CREAT|os.O_EXCL|os.O_WRONLY, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(token)
                print("Short-lived access token saved privately to: "+str(path))
                print("Paste only into Supabase Edge Function Secrets; delete this local file afterwards.")
                report["token_saved_locally"] = True
                return report
            names = METHODS if args.all else METHODS[:1]
            for i, name in enumerate(names):
                print("Testing "+name+"...", flush=True)
                getter = getattr(client.rest_api, name, None)
                if not callable(getter):
                    report["endpoints"][name] = {"state": "not_in_installed_version"}
                    continue
                try:
                    kwargs = {}
                    if name == "get_single_trip_statistics":
                        end = datetime.now(timezone.utc)
                        kwargs = {"start": end-timedelta(days=args.days), "end": end}
                    result = await asyncio.wait_for(getter(vin, **kwargs), timeout=45)
                    raw = json.loads(result.raw)
                    entry = {"state": "returned", "shape": shape(raw), "raw_saved": False}
                    if args.save_raw:
                        try:
                            save_private(name, raw)
                            entry["raw_saved"] = True
                        except OSError:
                            entry["raw_save_error"] = True
                    report["endpoints"][name] = entry
                except Exception as exc:
                    info = error_info(exc)
                    report["endpoints"][name] = {"state": "failed", **info}
                    # Abort on account/rate-limit or network problems. A route-specific
                    # 403 may also indicate revoked access; do not keep probing.
                    if info["http_status"] in (401, 403, 429, 430) or info["http_status"] is None or info["http_status"]>=500:
                        report["stopped"] = "Authentication, access, rate limit, network or server failure; no retry."
                        break
                if i+1<len(names):
                    await asyncio.sleep(2)
        finally:
            try:
                await asyncio.wait_for(client.disconnect(), timeout=5)
            except Exception:
                pass
    return report

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--token-only", action="store_true", help="Login and verify VIN, then save a short-lived access token privately; no trip getter.")
    parser.add_argument("--all", action="store_true", help="Test all listed getters sequentially after login (up to 11 vehicle reads).")
    parser.add_argument("--days", type=int, default=7, help="Individual trip history window, 1–30 days.")
    parser.add_argument("--save-raw", action="store_true", help="Save private raw JSON outside Git, including any GPS/trip records.")
    args = parser.parse_args()
    if not 1<=args.days<=30:
        parser.error("--days must be 1–30")
    # Suppress third-party logs that might contain URLs, identifiers or tokens.
    logging.disable(logging.CRITICAL)
    try:
        import myskoda
        import aiohttp
    except ImportError:
        print("Install myskoda==2.12.0 in a separate Python 3.13 environment first.")
        return 1
    print("Legacy interface: separate account login, not the public API key.")
    print("No vehicle commands. Login and garage verification are additional requests.")
    print("The library may no longer be authorized. Stop after a failed login or rate limit.")
    email = input("MySkoda account email: ").strip()
    password = getpass.getpass("MySkoda account password (hidden): ")
    vin = getpass.getpass("VIN (hidden): ").strip().upper()
    if not email or not password or not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", vin):
        print("Invalid credentials or VIN format. No requests made.")
        return 1
    count = 0 if args.token_only else len(METHODS) if args.all else 1
    if input(f"Proceed with one login and up to {count} vehicle getters? [y/N]: ").lower().strip() != "y":
        print("Cancelled.")
        return 0
    try:
        report = asyncio.run(run(args, email, password, vin))
        print(json.dumps(report, indent=2))
        print("Share only the reviewed report, never private raw files or login details.")
        return 0 if report["login"] == "successful" else 1
    except (KeyboardInterrupt, EOFError):
        print("Cancelled. No retry.")
        return 1
    except Exception as exc:
        print(json.dumps({"aborted": error_info(exc)}))
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
