"""Conservative statistics; unknowns remain unknown, purchases are not consumption."""
from collections import defaultdict
from datetime import date, timedelta

def day(row):
    return date.fromisoformat(row["at"][:10])

def period(d, mode):
    if mode == "week":
        y, w, _ = d.isocalendar()
        return f"{y}-W{w:02d}"
    if mode == "month":
        return d.strftime("%Y-%m")
    return "Total"

def calculate(rows, mode="month", basis="odometer", start="2026-07-01", end=None):
    lo = date.fromisoformat(start)
    hi = date.fromisoformat(end) if end else date.today()
    if hi < lo:
        raise ValueError("End date precedes start date.")
    rows = sorted(rows, key=lambda x: (x["at"], x.get("id", 0)))
    def blank():
        return {"purchased": 0., "spent": 0., "unknown_qty": 0, "unknown_cost": 0,
                "refuels": 0, "km": None, "consumed": None, "replacement": None,
                "matched_km": None, "consumption_km": None, "cost_km": None}
    buckets = defaultdict(blank)
    def add(d, k, value):
        if lo <= d <= hi and value is not None:
            b = buckets[period(d, mode)]
            b[k] = (b[k] or 0.) + value
    def spread(a, b, **values):
        # Distribute odometer/anchor interval uniformly by calendar day, not measured daily usage.
        n = max(1, (b-a).days)
        first, last = (a, b-timedelta(days=1)) if b > a else (a, a)
        d = max(first, lo)
        last = min(last, hi)
        while d <= last:
            for k, val in values.items():
                if val is not None:
                    add(d, k, val/n)
            d += timedelta(days=1)
    refuels = [r for r in rows if r["kind"] == "refuel"]
    for r in refuels:
        d = day(r)
        if lo <= d <= hi:
            b = buckets[period(d, mode)]
            b["refuels"] += 1
            if r["litres"] is None:
                b["unknown_qty"] += 1
            else:
                b["purchased"] += r["litres"]
            if r["total"] is None:
                b["unknown_cost"] += 1
            else:
                b["spent"] += r["total"]
    if basis == "trips":
        # Use one weighted price across the selected range; do not substitute unknown prices.
        purchases = [r for r in refuels if lo <= day(r) <= hi]
        weighted = None
        if purchases and all(r["litres"] is not None and r["total"] is not None for r in purchases):
            quantity = sum(r["litres"] for r in purchases)
            if quantity > 0:
                weighted = sum(r["total"] for r in purchases) / quantity
        for r in rows:
            if r["kind"] == "trip":
                add(day(r), "km", r["distance"])
                add(day(r), "consumed", r["litres"])
                add(day(r), "consumption_km", r["distance"])
                if weighted is not None:
                    add(day(r), "replacement", r["litres"] * weighted)
                    add(day(r), "matched_km", r["distance"])
    else:
        odos = [r for r in rows if r["odometer"] is not None and r["kind"] != "trip"]
        for a, b in zip(odos, odos[1:]):
            km = b["odometer"] - a["odometer"]
            if km >= 0:
                spread(day(a), day(b), km=km)
        anchors = [i for i, r in enumerate(refuels) if r["full"] and r["odometer"] is not None]
        for i, j in zip(anchors, anchors[1:]):
            a, b = refuels[i], refuels[j]
            km = b["odometer"] - a["odometer"]
            if km <= 0:
                continue
            segment = refuels[i+1:j+1]
            if any(r["litres"] is None for r in segment):
                continue
            litres = sum(r["litres"] for r in segment)
            if litres <= 0:
                continue
            cost = None if any(r["total"] is None for r in segment) else sum(r["total"] for r in segment)
            spread(day(a), day(b), consumed=litres, consumption_km=km,
                   replacement=cost, matched_km=km if cost is not None else None)
    for b in buckets.values():
        km = b["consumption_km"]
        b["l100"] = b["consumed"] / km * 100 if km and b["consumed"] is not None else None
        b["cost_km"] = b["replacement"] / b["matched_km"] if b["matched_km"] else None
        b["cost100"] = b["cost_km"] * 100 if b["cost_km"] is not None else None
        b["avg_price"] = b["spent"] / b["purchased"] if b["purchased"] and not (b["unknown_qty"] or b["unknown_cost"]) else None
    return dict(sorted(buckets.items()))

def candidates(rows, tank=None):
    """Positive fuel changes are suggestions only; never add synthetic purchases."""
    readings = [r for r in rows if r["kind"] == "reading" and r["fuel_pct"] is not None]
    readings.sort(key=lambda r: (r["at"], r.get("id", 0)))
    refuels = [r for r in rows if r["kind"] == "refuel"]
    result = []
    for a, b in zip(readings, readings[1:]):
        delta = b["fuel_pct"] - a["fuel_pct"]
        if delta < 10 or b["at"] <= a["at"]:
            continue
        if any(a["at"][:10] <= r["at"][:10] <= b["at"][:10] for r in refuels):
            continue
        result.append({"from": a["at"], "to": b["at"], "delta": delta,
                       "net_litres": tank*delta/100 if tank else None})
    return result
