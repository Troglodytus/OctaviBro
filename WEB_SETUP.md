# OctaviBro Web — setup

The frontend is in docs/. The Supabase project is already provisioned with the schema and deployed function. No secrets are committed. GitHub Pages serves only static assets; the browser uses the public publishable key and a short-lived access token held in memory. Signing in again after reload is intentional. No signup UI. No automatic vehicle requests.

## Required owner setup

1. Supabase Dashboard > Authentication > Users > Add user > Create new user. Choose your own email and a unique password; auto-confirm the email for this private account. Disable new user signups and anonymous sign-ins in Authentication settings. Do not send passwords in chat.
2. In SQL Editor, run the following with your exact email substituted (only you should do this):

    insert into public.octavi_owner(user_id) select id from auth.users where email = 'YOUR_EMAIL' on conflict do nothing;

   Verify exactly one owner row. Do not authorize other accounts. This is the actual access gate for both database and sync.
3. Edge Functions > Secrets: create SKODA_VIN and SKODA_API_KEY with your values. Do not use GitHub Variables or frontend code for these values. The function rejects requests until both are configured.
4. GitHub repository Settings > Pages > Deploy from a branch > octavibro-v0.1 > /docs > Save. Private repository Pages availability depends on your GitHub plan; if unavailable, use a separate public repository containing ONLY docs/ static assets (no vehicle data or secrets), or another static host after updating the function origin. The configured origin is https://troglodytus.github.io. The expected site path is /OctaviBro/.
5. Open the published site, sign in, and press Synchronise explicitly. The app reads status, fuel, mileage, ventilation; parking GPS is intentionally excluded. View or export data without touching the vehicle.

## Security and operations

RLS and an admin-managed owner allowlist deny all other accounts. The sync function validates the access token with Supabase Auth and checks the owner before accessing secrets. It uses a fixed GET and rejects redirects, with a 90-second concurrency lease and server-specified cooldown. It never schedules a request or sends vehicle commands. The gateway JWT check is disabled to support modern keys; authentication is enforced explicitly inside the function. No raw payloads are persisted. The browser does not persist credentials or access tokens. Supabase stores private data in Frankfurt; backups downloaded to your phone contain vehicle history. Full JSON export includes snapshots; ledger import supports JSON events and CSV, not restoration of server snapshots. Historical MySkoda formats still require an adapter. No live vehicle requests were used during deployment. 

The schema is saved in supabase/schema.sql as a reference to the already applied migration; do not run it twice. The desktop database is unchanged; export its ledger CSV and import it in the website.

## GPS and trips
Parking coordinates are collected on manual sync, without address lookup or continuous tracking. Exact coordinates are sensitive; JSON backups now contain them. The Journeys tab shows odometer observation intervals (not actual journeys) and timestamp-near parking positions, plus optional tank and consumption estimates. Verified/manual/imported trip records support start timestamp, driving duration and endpoint coordinates. No inferred intervals are automatically inserted as trips. The CSV schema adds trip_start,duration_min,start_lat,start_lon,end_lat,end_lon. Keep the existing owner allowlist. Migration parking_and_trip_metadata.sql has been applied to the live project.

## Status artwork, GPS diagnostics and trip CSV mapping
Only seven vehicle artwork PNGs are published in docs/images; private reference screenshots remain outside the published folder. Unknown vehicle states have no overlay. Parking reports lacking a vehicle timestamp are saved with retrieval time explicitly marked and are excluded from timestamp-matched trip endpoints. The backup page includes a local column-mapped CSV importer for actual MyŠkoda or other trip exports. Verify units and date/time columns; local dates use the browser timezone. No undocumented mobile API is used. Importing actual trips makes zero vehicle requests.

## Daily sync, weather and analytics
One nightly cron attempt at 23:59 UTC (00:59 CET / 01:59 CEST). The Vault token never appears in Git or frontend. The service-only RPC verifies the token and atomically claims one UTC day; existing server cooldown and concurrency lease still apply. No retries. Disable in Supabase Cron or run select cron.unschedule('octavi-daily-utc');. Weather is best-effort Open-Meteo current conditions on a rounded 0.1-degree parking grid, at most once per stored hour; no VIN/key/exact coordinates sent to weather provider. It does not represent actual route weather. The advanced analytics derive interval fuel balances from snapshot gauge differences plus known receipts; uncertainty only accounts for percentage rounding, not nonlinear calibration or missed refuels. Results are recomputed from persisted snapshots and ledger records and can be exported. Date filtering assigns an entire interval to its end date in this view; ledger statistics retain their own allocation rules. No fabricated individual trips. 

## Maps and advanced analytics
OSM standard raster tiles use the documented endpoint, attribution and normal browser caching. No SLA; markers and coordinate details remain available if tiles fail. Tile requests reveal the viewed area to OSM, not VIN or API credentials. Inferred/recorded endpoint connections are dashed, never actual route traces. Retrieved GPS can be associated with an odometer received timestamp within 90 seconds only and remains labelled uncertain. Default tank assumption 45 L for FWD 2023 150 PS DSG; change to 55 L for 4x4 after verification. Existing local settings preserved. Rolling comparisons, scatter plots, weather groups and reference fuel price are derived analysis; weather groups do not establish road conditions or causality.

## Optional MyŠkoda history
The separate octavi-legacy-trips function supports raw single-trip JSON import and manual retrieval with MYSKODA_ACCESS_TOKEN, a short-lived token issued locally by diagnose_legacy_trips.py --token-only. Do not store your password. Trip IDs are upserted in an owner-protected read-only table; official status sync and cron remain unchanged. The importer interprets HH:mm using Europe/Berlin, skips ambiguous or invalid timestamps, keeps missing values null and preserves reported currency. On dates with MyŠkoda trips, recorded-trip aggregates use those instead of manual imports to avoid overlapping counts; manual records are retained separately. JSON backups export legacy_trips separately. No GPS route in the returned trip model. No automatic legacy refresh, retries, or scheduled calls.
