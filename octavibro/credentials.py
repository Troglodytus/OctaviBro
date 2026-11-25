"""Optional native Windows Credential Manager. Never fall back to file keyrings."""
import json
import sys

SERVICE = "OctaviBro"
ACCOUNT = "vehicle-api"

def vault():
    if sys.platform != "win32":
        raise ValueError("Persistent credentials are available only through Windows Credential Manager. Use session-only entry.")
    from keyring.backends.Windows import WinVaultKeyring
    backend = WinVaultKeyring()
    if backend.priority <= 0:
        raise ValueError("Windows Credential Manager is unavailable.")
    return backend

def load():
    raw = vault().get_password(SERVICE, ACCOUNT)
    if not raw:
        return "", ""
    d = json.loads(raw)
    return d["vin"], d["key"]

def save(vin, key):
    vault().set_password(SERVICE, ACCOUNT, json.dumps({"vin": vin, "key": key}))

def forget():
    backend = vault()
    if backend.get_password(SERVICE, ACCOUNT):
        backend.delete_password(SERVICE, ACCOUNT)
