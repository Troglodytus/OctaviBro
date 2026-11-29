# OctaviBro v0.1.1

Private offline-first fuel ledger for a single Škoda Octavia. Python 3.10+ / Tkinter / SQLite; optional Windows Credential Manager. No web server, no command endpoints, no scheduled or startup vehicle calls.

## Run on Windows

Open OctaviBro.ipynb in local Jupyter. Run Setup once (creates .venv if needed and installs dependencies); run Launch to open the desktop window. Calling the environment's Python executable directly is equivalent to activation and works even if Jupyter uses another kernel. Do not run on a remote/cloud notebook: the GUI is local.

Alternatively in PowerShell from the repo:

    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    .\.venv\Scripts\python.exe main.py

Tkinter is included in the standard Windows Python installer if Tcl/Tk support was selected. On Linux install python3-tk if necessary.

## First connection

The earlier test returned HTTP 200 but FUEL_STATUS_DISABLED and ODOMETER_DISABLED. The key/VIN were accepted, but no usable data was delivered. Check MyŠkoda whether mileage and fuel are actually visible, check primary user/consents and active Remote Access/Connect services, and verify the car's privacy/online mode. Do not broadly disable privacy settings. Contact official Škoda support if both remain disabled. See https://public.api.connect.skoda-auto.cz/docs and https://public.api.connect.skoda-auto.cz/problems/operation-disabled.

Settings → Enter credentials; paste locally, optionally remember in the native Windows credential store. Loading/saving credentials sends no request. Click Synchronise vehicle and explicitly confirm. One GET for fuelStatus,odometer only. Disabled data or rejected credentials are displayed without locking manual requests. There is no local minimum interval or daily cap. Explicit server Retry-After and exhausted-quota reset headers are respected across restarts. One request at a time in the GUI. No automatic retries. API GET may still contact the vehicle: conservative policy is not a guarantee about battery impact. The API key may itself have write permissions outside this app; revoke it in MyŠkoda if compromised. Never put VIN/key in notebook, Git or logs. The old test_connection.py is retained as a diagnostic but does not share server cooldown handling; do not run it repeatedly.

## Ledger and historical import

History starts 2026-07-01. Add readings (date, mileage and/or fuel %), refuels (date, optional mileage, litres and either unit price or receipt total, full tank flag) and trips (date, km and consumed litres). Edit any entry later; totals update automatically. Blank values are unknown. Suggested refuels are never written automatically; use your receipt to confirm. Mark full tank only when genuinely filled to comparable levels. Do not count the same trip or purchase twice.

CSV import accepts comma, semicolon or tab delimiter, UTF-8, ISO dates and decimal commas when properly quoted or semicolon-delimited. See examples/history_template.csv or export the current ledger for headers. The app supports a normalised schema, not yet a specific MyŠkoda export layout. Example rows (fictional, not imported automatically):

    kind,at,odometer,fuel_pct,litres,unit_price,total,full,distance,note
    reading,2026-07-01,30000,75,,,,0,,Starting odometer
    refuel,2026-07-10,30500,,40,1.55,,1,,Receipt
    refuel,2026-07-24,31200,,42,,65.10,1,,Receipt
    trip,2026-07-25,,,3.2,,,0,60,Trip report

Imports validate the whole file before adding anything; exact measurement duplicates are skipped. Edited records are not automatically reconciled against old imports; review overlaps manually. MyŠkoda public API only supplies current state; no historical retrieval or push channel is implemented. Historical reports, receipts and exports must be imported locally. No actual data or credentials are included.

## Statistics

Choose dates and weekly, monthly or total aggregation. Odometer mode interpolates between readings (uniform daily allocation, not measured daily driving); full-to-full consumption is the sum of purchases after the first full anchor through the second full anchor, assuming all intervening purchases are recorded. Replacement cost uses those purchases; not precise inventory accounting. Unpriced intervals have no estimated cost. Trip mode uses only recorded trip distances and litres to avoid double-counting; its costs are estimates priced using complete known purchase data in the selected range. Purchases/spending always come from refuelling receipts, not trips. Unknowns and incomplete known subtotals are explicit. Cost per km and L/100 km use matched coverage only; calendar means normalise recorded purchases over selected dates. Sparse readings cannot identify every refuel or date. No assumption that zero recorded events means zero spending. This is fuel cost only, not total vehicle ownership cost.

## Storage & security

Local database: %LOCALAPPDATA%/OctaviBro/octavibro.sqlite3 on Windows, ~/.local/share/OctaviBro/octavibro.sqlite3 otherwise. Credentials optional, native Windows vault only; session-only elsewhere. No raw API payload, VIN or key saved to SQLite. Database is not encrypted by the app; use BitLocker/account access control. CSV exports are private. Do not commit data or notebook outputs containing private information. Backup the local database when app is closed. To reset credentials, use Forget credentials and optionally revoke the key in MyŠkoda.

## Offline tests

    .\.venv\Scripts\python.exe -m unittest discover -s tests -v

Tests use temporary databases and mock HTTP sessions. No live vehicle calls.

## Full capability diagnostic (manual only)

Open Vehicle_Diagnostic.ipynb in local Jupyter, run setup then the request cell. Close the desktop app first. Alternatively run ` .\.venv\Scripts\python.exe diagnose_vehicle.py --save-raw` (omit --save-raw if you only want the report). One request includes all 11 documented sections. The shared server cooldown still applies. No commands, retries, background requests, or historical data endpoint. The printed report lists section presence, error codes, field names/types and known operation IDs, not actual vehicle values. Review it before sharing. The optional raw JSON is stored under the local application data diagnostics directory, outside Git, and can contain VIN, exact GPS and vehicle state. Do not upload it, share it, or commit notebook outputs. Raw files are not encrypted by OctaviBro; delete them when no longer needed. No diagnostics are imported into the fuel ledger automatically. For older data, explore the official EU Data Act portal: https://www.skoda-auto.com/other/eu-data-act.
