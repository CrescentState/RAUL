"""One native-messaging handshake; stdout is reserved for framed JSON."""

import base64
import hashlib
import json
import os
import shlex
import struct
import sys
import time
import uuid
from pathlib import Path


def handshake(config: dict, origin: str, request: dict, parent_executable: str) -> dict:
    if origin != f"chrome-extension://{config['extension_id']}/":
        raise ValueError("Extension origin is not allowed")
    if request.get("action") != "connect":
        raise ValueError("Unsupported native request")
    executable = parent_executable.lower()
    if "brave" in executable:
        browser = "Brave"
    elif "chrome" in executable:
        browser = "Chrome"
    else:
        raise ValueError("Unknown parent browser")
    token = Path(config["token_file"]).read_text().strip()
    if len(token) < 32:
        raise ValueError("Invalid RAUL credential")
    return {"token": token, "browser": browser}


def profile_name(user_data: Path, extension: str, profile_id: str, details=False):
    """Match the extension's own stored marker, never the last-used profile."""
    # shortcut: compressed/missing storage markers remain unnamed; never guess a profile.
    marker = str(uuid.UUID(profile_id)).encode()
    cache = (
        json.loads((user_data / "Local State").read_text()).get("profile", {}).get("info_cache", {})
    )
    cache = dict(cache)
    for folder in user_data.iterdir():
        if folder.name == "Default" or folder.name.startswith(("Profile ", "RAUL-")):
            preferences = folder / "Preferences"
            if folder.name not in cache and preferences.is_file():
                name = json.loads(preferences.read_text()).get("profile", {}).get("name")
                if name:
                    cache[folder.name] = {"name": name}
    matches = []
    for directory, metadata in cache.items():
        if directory in {".", ".."} or Path(directory).name != directory:
            continue
        store = user_data / directory / "Local Extension Settings" / extension
        found = False
        for file in store.glob("*"):
            if file.suffix in {".log", ".ldb"} and file.stat().st_size <= 8_000_000:
                if marker in file.read_bytes():
                    found = True
                    break
        if found and isinstance(metadata.get("name"), str) and metadata["name"].strip():
            matches.append({"name": metadata["name"].strip(), "directory": directory})
    if len(matches) != 1:
        return None
    return matches[0] if details else matches[0]["name"]


def resolve_profile(
    extension: str, profile_id: str, parent: int, arguments: list[str], details=False
):
    # Chromium can supply the exact profile in its native reconnect command.
    for argument in arguments:
        if argument.startswith("--reconnect-command="):
            command = json.loads(base64.b64decode(argument.split("=", 1)[1], validate=True))
            flags = dict(
                value[2:].split("=", 1)
                for value in command
                if value.startswith("--") and "=" in value
            )
            directory = flags.get("user-data-dir")
            profile = flags.get("profile-directory")
            if directory and profile and Path(profile).name == profile:
                cache = json.loads((Path(directory) / "Local State").read_text())
                name = cache.get("profile", {}).get("info_cache", {}).get(profile, {}).get("name")
                if isinstance(name, str) and name.strip():
                    return (
                        {"name": name.strip(), "directory": profile, "root": directory}
                        if details
                        else name.strip()
                    )
    directory = None
    current = parent
    for _ in range(8):
        executable = os.readlink(f"/proc/{current}/exe").lower()
        if "brave" not in executable and "chrome" not in executable:
            break
        command = Path(f"/proc/{current}/cmdline").read_bytes().decode().rstrip("\0").split("\0")
        if len(command) == 1:
            command = shlex.split(
                command[0]
            )  # Chromium rewrites argv into one process-title string.
        for index, value in enumerate(command):
            if value.startswith("--user-data-dir="):
                directory = value.split("=", 1)[1]
            elif value == "--user-data-dir" and index + 1 < len(command):
                directory = command[index + 1]
        if directory:
            break
        current = int(Path(f"/proc/{current}/stat").read_text().rsplit(")", 1)[1].split()[1])
    if directory is None:
        config = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
        executable = os.readlink(f"/proc/{parent}/exe").lower()
        directory = config / (
            "BraveSoftware/Brave-Browser" if "brave" in executable else "google-chrome"
        )
    found = profile_name(Path(directory), extension, profile_id, details)
    if details:
        return {**found, "root": str(Path(directory).resolve())} if found else None
    return found or "Unnamed profile"


def main() -> None:
    try:
        config = json.loads(Path(sys.argv[1]).read_text())
        header = sys.stdin.buffer.read(4)
        if len(header) != 4:
            return
        size = struct.unpack("=I", header)[0]
        if not 0 < size <= 4096:
            raise ValueError("Invalid native message size")
        raw = sys.stdin.buffer.read(size)
        if len(raw) != size:
            raise ValueError("Truncated native message")
        request = json.loads(raw)
        result = handshake(config, sys.argv[2], request, os.readlink(f"/proc/{os.getppid()}/exe"))
        result["profile"] = "Unnamed profile"
        for _ in range(3):
            try:
                found = resolve_profile(
                    config["extension_id"],
                    request["profileId"],
                    os.getppid(),
                    sys.argv[3:],
                    details=True,
                )
                if found:
                    result["profile"] = found["name"]
                    root_hash = hashlib.sha256(
                        str(Path(found["root"]).resolve()).encode()
                    ).hexdigest()[:16]
                    result["profile_id"] = (
                        f"{result['browser'].casefold()}:{root_hash}:{found['directory']}"
                    )
            except (OSError, ValueError, KeyError, TypeError):
                pass
            if result["profile"] != "Unnamed profile":
                break
            time.sleep(0.1)  # The first storage write may still be reaching the browser's log.

    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        result = {"error": str(exc)}
    encoded = json.dumps(result).encode()
    sys.stdout.buffer.write(struct.pack("=I", len(encoded)) + encoded)
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
