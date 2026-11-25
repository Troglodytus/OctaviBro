"""Local SQLite ledger. No raw API responses, keys, VINs or locations."""
import csv
import math
import os
import sqlite3
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

START = "2026-07-01"
FIELDS = ("kind", "at", "odometer", "fuel_pct", "litres", "unit_price", "total", "full", "distance", "note", "source")
NUMBERS = ("odometer", "fuel_pct", "litres", "unit_price", "total", "distance")

def data_path():
    root = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share")) if sys.platform == "win32" else Path.home() / ".local" / "share"
    return root / "OctaviBro" / "octavibro.sqlite3"

def number(value, name):
    if value is None or str(value).strip() == "":
        return None
    try:
        v = float(str(value).strip().replace(",", "."))
    except (TypeError, ValueError):
        raise ValueError(f"{name}: enter a number or leave blank.") from None
    if not math.isfinite(v) or v < 0:
        raise ValueError(f"{name}: enter a finite nonnegative number.")
    return v

def normalise(row):
    r = {k: row.get(k) for k in FIELDS}
    if r["kind"] not in ("reading", "refuel", "trip"):
        raise ValueError("Kind must be reading, refuel or trip.")
    try:
        dt = datetime.fromisoformat(str(r["at"]).strip())
        if dt.tzinfo:
            dt = dt.astimezone().replace(tzinfo=None)
        r["at"] = dt.isoformat(timespec="seconds")
    except (ValueError, TypeError):
        raise ValueError("Use YYYY-MM-DD or YYYY-MM-DD HH:MM for date/time.") from None
    if r["at"][:10] < START or dt > datetime.now() + timedelta(minutes=5):
        raise ValueError(f"Date must be between {START} and now.")
    for k in NUMBERS:
        r[k] = number(r[k], k)
    if r["fuel_pct"] is not None and r["fuel_pct"] > 100:
        raise ValueError("Fuel percentage must be 0–100.")
    if r["litres"] is not None and r["litres"] > 150:
        raise ValueError("Litres must be at most 150.")
    r["full"] = int(str(r["full"]).lower() in ("1", "true", "yes"))
    r["note"] = str(r["note"] or "")[:500]
    r["source"] = r["source"] or "manual"
    if r["source"] not in ("manual", "import", "api"):
        raise ValueError("Invalid source.")
    if r["kind"] == "reading":
        if r["odometer"] is None and r["fuel_pct"] is None:
            raise ValueError("A reading needs mileage or fuel percentage.")
        for k in ("litres", "unit_price", "total", "distance"):
            r[k] = None
        r["full"] = 0
    elif r["kind"] == "refuel":
        r["distance"] = None
        if r["litres"] is None and r["total"] is None:
            raise ValueError("Enter litres or the receipt total.")
        if r["litres"] is None and r["unit_price"]:
            r["litres"] = round(r["total"] / r["unit_price"], 3)
        if r["litres"] is not None and not 0 < r["litres"] <= 150:
            raise ValueError("Calculated litres outside 0–150.")
        if r["litres"] is not None:
            if r["total"] is None and r["unit_price"] is not None:
                r["total"] = round(r["litres"] * r["unit_price"], 2)
            elif r["total"] is not None:
                if r["unit_price"] is not None and abs(r["total"] - r["unit_price"] * r["litres"]) > 0.03:
                    raise ValueError("Price and receipt total disagree. Clear one to recalculate.")
                r["unit_price"] = round(r["total"] / r["litres"], 5)
    else:
        if not r["distance"] or r["litres"] is None:
            raise ValueError("Trip requires positive distance and consumed litres.")
        r["odometer"] = r["fuel_pct"] = r["unit_price"] = r["total"] = None
        r["full"] = 0
    return r

class Store:
    def __init__(self, path=None):
        self.path = Path(path or data_path())
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path.touch(mode=0o600, exist_ok=True)
        with self.connect() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, at TEXT NOT NULL,
                    odometer REAL, fuel_pct REAL, litres REAL, unit_price REAL, total REAL,
                    full INTEGER NOT NULL, distance REAL, note TEXT NOT NULL, source TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS attempts (at REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS events_date ON events(at);
            """)

    @contextmanager
    def connect(self):
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            with c:
                yield c
        finally:
            c.close()

    def get(self, key, default=""):
        with self.connect() as c:
            row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            return row[0] if row else default

    def set(self, key, value):
        with self.connect() as c:
            c.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, str(value)))

    def rows(self):
        with self.connect() as c:
            return [dict(x) for x in c.execute("SELECT * FROM events ORDER BY at,id")]

    @staticmethod
    def _insert(c, r, dedupe):
        vals = tuple(r[k] for k in FIELDS)
        if dedupe:
            # Exact measurements, not date-only guesses; an edited receipt is not overwritten.
            where = " AND ".join(k + " IS ?" for k in FIELDS if k not in ("source", "note"))
            args = tuple(r[k] for k in FIELDS if k not in ("source", "note"))
            if c.execute("SELECT 1 FROM events WHERE " + where, args).fetchone():
                return False
        c.execute("INSERT INTO events (" + ",".join(FIELDS) + ") VALUES (" + ",".join("?" for _ in vals) + ")", vals)
        return True

    def save(self, row, event_id=None):
        r = normalise(row)
        with self.connect() as c:
            if event_id is None:
                return self._insert(c, r, True)
            c.execute("UPDATE events SET " + ",".join(k+"=?" for k in FIELDS) + " WHERE id=?",
                      (*[r[k] for k in FIELDS], event_id))
            return True

    def delete(self, event_id):
        with self.connect() as c:
            c.execute("DELETE FROM events WHERE id=?", (event_id,))

    def import_csv(self, path):
        with open(path, encoding="utf-8-sig", newline="") as f:
            sample = f.read(4096)
            f.seek(0)
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
            reader = csv.DictReader(f, dialect=dialect)
            if not {"kind", "at"}.issubset(reader.fieldnames or []):
                raise ValueError("CSV needs kind and at columns. See README or export a template.")
            rows = []
            for i, row in enumerate(reader, 2):
                try:
                    rows.append(normalise({**row, "source": "import"}))
                except ValueError as e:
                    raise ValueError(f"CSV line {i}: {e}") from None
        with self.connect() as c:
            added = sum(self._insert(c, r, True) for r in rows)
        return added, len(rows) - added

    def export_csv(self, path):
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            for row in self.rows():
                r = {k: row[k] for k in FIELDS}
                # Prevent spreadsheet formula injection in free text.
                if r["note"].lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
                    r["note"] = "'" + r["note"]
                w.writerow(r)

    def reserve_request(self, now=None):
        """Atomic and persistent across processes/restarts; failed calls count too."""
        now = time.time() if now is None else now
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            settings = dict(c.execute("SELECT key,value FROM settings"))
            if settings.get("api_blocked"):
                raise ValueError("API paused: " + settings["api_blocked"] + ". Review settings before unlocking.")
            until = float(settings.get("api_wait_until", "0"))
            if until > now:
                raise ValueError(f"Server cooldown: wait {math.ceil((until-now)/60)} minutes.")
            recent = [x[0] for x in c.execute("SELECT at FROM attempts WHERE at>? ORDER BY at", (now-86400,))]
            if recent and now - recent[-1] < 900:
                raise ValueError("Safety cooldown: at least 15 minutes between attempts.")
            if len(recent) >= 6:
                raise ValueError("Safety limit: six attempts per rolling 24 hours.")
            c.execute("INSERT INTO attempts VALUES (?)", (now,))
            c.execute("DELETE FROM attempts WHERE at<?", (now-7*86400,))
