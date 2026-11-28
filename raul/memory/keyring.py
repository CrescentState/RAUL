"""Desktop Secret Service access through the system's installed GI bindings."""

import base64
import json
import subprocess
from pathlib import Path


def request(operation, identity, key=None):
    """Return (available, key); never fall back to a file or expose helper errors."""
    try:
        result = subprocess.run(
            ["/usr/bin/python3", str(Path(__file__).resolve()), operation],
            input=json.dumps(
                {"identity": identity, "key": base64.b64encode(key).decode() if key else None}
            ),
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
        payload = json.loads(result.stdout)
        value = payload.get("key")
        return bool(payload["available"]), base64.b64decode(value, validate=True) if value else None
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return False, None


def main():
    import sys

    import gi

    gi.require_version("Secret", "1")
    from gi.repository import Secret

    command = json.load(sys.stdin)
    schema = Secret.Schema.new(
        "org.raul.Archive", Secret.SchemaFlags.NONE, {"archive": Secret.SchemaAttributeType.STRING}
    )
    service = Secret.Service.get_sync(Secret.ServiceFlags.OPEN_SESSION, None)
    collection = Secret.Collection.for_alias_sync(
        service, "default", Secret.CollectionFlags.NONE, None
    )
    # A locked desktop vault falls back to RAUL's passphrase, without a second GUI prompt.
    if collection is None or collection.get_locked():
        print(json.dumps({"available": False}))
        return
    attributes = {"archive": command["identity"]}
    operation = sys.argv[1]
    value = None
    if operation == "get":
        value = Secret.password_lookup_sync(schema, attributes, None)
    elif operation == "set":
        if not Secret.password_store_sync(
            schema, attributes, "default", "RAUL conversation archive", command["key"], None
        ):
            raise ValueError("Key storage failed")
    elif operation == "forget":
        Secret.password_clear_sync(schema, attributes, None)
    else:
        raise ValueError("Unknown keyring operation")
    print(json.dumps({"available": True, "key": value}))


if __name__ == "__main__":
    main()
