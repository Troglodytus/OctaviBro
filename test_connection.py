
import json
import re
from getpass import getpass

import requests


BASE_URL = "https://public.api.connect.skoda-auto.cz"


def main():

    print("=" * 50)
    print("OctaviBro - Read-only API connection test")
    print("=" * 50)

    vin = input("Enter your vehicle VIN: ").strip().upper()

    if not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", vin):
        print("Invalid VIN. Expected 17 characters.")
        return

    api_key = getpass("Enter your MySkoda API key: ").strip()

    if not api_key:
        print("No API key entered.")
        return

    url = f"{BASE_URL}/api/v1/vehicles/{vin}"

    headers = {
        "X-API-Key": api_key,
        "Accept": "application/json",
        "User-Agent": "OctaviBro/0.1",
    }

    params = {
        "include": "fuelStatus,odometer"
    }

    print("\nPerforming ONE read-only request...")

    try:
        with requests.Session() as session:

            # Do not automatically use environment proxies.
            session.trust_env = False

            response = session.get(
                url,
                headers=headers,
                params=params,
                timeout=(10, 30),
                verify=True,
                allow_redirects=False,
            )

    except requests.exceptions.SSLError:
        print("TLS certificate verification failed.")
        print("Connection aborted for security reasons.")
        return

    except requests.exceptions.Timeout:
        print("Request timed out. No retry performed.")
        return

    except requests.exceptions.RequestException:
        print("Connection failed. No retry performed.")
        return

    print(f"\nHTTP status: {response.status_code}")

    print("\n--- API information ---")

    for name in (
        "RateLimit-Limit",
        "RateLimit-Remaining",
        "RateLimit-Reset",
        "Retry-After",
        "X-API-Key-Expires-At",
    ):
        print(f"{name}: {response.headers.get(name, 'N/A')}")

    if response.status_code != 200:

        messages = {
            401: "Invalid or expired API key.",
            403: "API key not authorized for this vehicle.",
            404: "Vehicle not found.",
            429: "Request limit or vehicle restriction.",
        }

        print(messages.get(
            response.status_code,
            "Unexpected server response."
        ))

        print("No further requests will be made.")
        return

    try:
        data = response.json()
    except ValueError:
        print("Invalid JSON response.")
        return

    vehicle = data.get("vehicle", {})

    # Only display data relevant to our application.
    # Do not print VIN, registration, or parking location.
    result = {
        "fuelStatus": vehicle.get("fuelStatus"),
        "odometer": vehicle.get("odometer"),
        "errors": [
            error.get("type")
            for error in data.get("errors", [])
            if isinstance(error, dict)
        ],
    }

    print("\n--- Vehicle data ---")
    print(json.dumps(result, indent=4, ensure_ascii=False))

    print("\nConnection successful.")
    print("No vehicle commands were sent.")
    print("No credentials or vehicle data were saved.")
    print("No further requests will be made.")


if __name__ == "__main__":
    main()
