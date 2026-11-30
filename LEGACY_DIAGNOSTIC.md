# Legacy MySkoda diagnostic

Experimental local test of the discontinued/possibly inaccessible older interface. Separate from the working public API. Python 3.13 is required by myskoda 2.12.0. In PowerShell from the repository root:

    py -3.13 -m venv .venv-legacy
    .\.venv-legacy\Scripts\python.exe -m pip install myskoda==2.12.0
    .\.venv-legacy\Scripts\python.exe diagnose_legacy_trips.py --save-raw

Default: one login, garage lookup, one individual trip-statistics getter for the last seven days. Only if successful, optionally run with --all --save-raw to probe all 11 listed getters. --days 1–30 changes the trip window. There are no vehicle write commands, MQTT subscriptions or application-level retries; the library handles authentication exchanges. Stop after failed authentication, access denial, rate limiting or unexpected errors. Do not attempt to circumvent restrictions. The report displays types and array counts, not raw values. Private JSON files in %LOCALAPPDATA%/OctaviBro/legacy_diagnostics may contain exact locations and identifiers and are unencrypted by this app. Never upload them publicly. No data are automatically imported into OctaviBro or Supabase.
