"""Stage, install, or remove RAUL-owned Linux browser deployment files."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from .bridge import pairing_token

POLICIES = (
    Path("/etc/opt/chrome/policies/managed/raul.json"),
    Path("/etc/brave/policies/managed/raul.json"),
)
HOST = "org.raul.browser"


def extension_id(public_key: bytes) -> str:
    return "".join(
        chr(97 + int(nibble, 16)) for nibble in hashlib.sha256(public_key).hexdigest()[:32]
    )


def write(path: Path, text: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)


def prepare(root: Path, data: Path, home: Path) -> Path:
    bundle = data / "browser-install"
    bundle.mkdir(parents=True, exist_ok=True)
    bundle.chmod(0o700)
    source = bundle / "extension"
    shutil.copytree(root / "browser-extension", source, dirs_exist_ok=True)
    key = bundle / "extension.pem"
    if not key.exists():
        subprocess.run(
            ["openssl", "genrsa", "-out", str(key), "2048"], check=True, capture_output=True
        )
    key.chmod(0o600)
    public = subprocess.run(
        ["openssl", "rsa", "-in", str(key), "-pubout", "-outform", "DER"],
        check=True,
        capture_output=True,
    ).stdout
    identity = extension_id(public)
    manifest = json.loads((source / "manifest.json").read_text())
    manifest["key"] = base64.b64encode(public).decode()
    manifest["update_url"] = "http://127.0.0.1:8766/update.xml"
    write(source / "manifest.json", json.dumps(manifest, indent=2))
    (bundle / "extension.crx").unlink(missing_ok=True)
    subprocess.run(
        [
            "/opt/brave.com/brave/brave",
            f"--pack-extension={source}",
            f"--pack-extension-key={key}",
            "--no-message-box",
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    public_dir = bundle / "public"
    public_dir.mkdir(exist_ok=True)
    shutil.copyfile(bundle / "extension.crx", public_dir / "extension.crx")
    write(
        public_dir / "update.xml",
        f'''<?xml version="1.0"?>
<gupdate xmlns="http://www.google.com/update2/response" protocol="2.0">
<app appid="{identity}"><updatecheck codebase="http://127.0.0.1:8766/extension.crx"
version="{manifest["version"]}" /></app></gupdate>''',
    )
    pairing_token(data / "browser-token")
    write(
        bundle / "native.json",
        json.dumps({"extension_id": identity, "token_file": str(data / "browser-token")}),
    )
    launcher = bundle / "native-host"
    write(
        launcher,
        "#!/bin/sh\nexec "
        + " ".join(
            shlex.quote(str(value))
            for value in (sys.executable, root / "raul/browser/native.py", bundle / "native.json")
        )
        + ' "$@"\n',
        0o700,
    )
    native_manifest = json.dumps(
        {
            "name": HOST,
            "description": "RAUL browser connector",
            "path": str(launcher),
            "type": "stdio",
            "allowed_origins": [f"chrome-extension://{identity}/"],
        },
        indent=2,
    )
    files = {}
    for browser_path in ("google-chrome", "BraveSoftware/Brave-Browser"):
        files[str(home / ".config" / browser_path / "NativeMessagingHosts" / f"{HOST}.json")] = (
            native_manifest
        )
    # Only the two fixed package filenames are exposed by this read-only update service.
    unit = home / ".config/systemd/user/raul-browser-updates.service"
    command = " ".join(
        '"' + str(part).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'
        for part in (sys.executable, root / "raul/browser/updates.py", public_dir)
    )
    files[str(unit)] = f"""[Unit]
Description=RAUL local browser extension updates
[Service]
ExecStart={command}
Restart=on-failure
NoNewPrivileges=true
[Install]
WantedBy=default.target
"""
    policy = json.dumps(
        {
            "ExtensionInstallForcelist": [f"{identity};http://127.0.0.1:8766/update.xml"],
            "ExtensionInstallBlocklist": [extension_id(str(root / "browser-extension").encode())],
        },
        indent=2,
    )
    staged = {
        "uid": os.getuid(),
        "extension_id": identity,
        "files": files,
        "policies": {str(path): policy for path in POLICIES},
    }
    write(bundle / "install.json", json.dumps(staged, indent=2))
    return bundle


def install(bundle: Path, *, remove: bool = False) -> None:
    staged = json.loads((bundle / "install.json").read_text())
    if os.getuid() != staged["uid"]:
        raise ValueError("Run as the staging user; sudo is used only for system policy files")
    # Check policy conflicts before making any changes.
    for raw, content in staged["policies"].items():
        path = Path(raw)
        for other in path.parent.glob("*.json"):
            if other == path and other.read_text() == content:
                continue
            existing = json.loads(other.read_text())
            if any(
                key in existing
                for key in (
                    "ExtensionInstallForcelist",
                    "ExtensionSettings",
                    "ExtensionInstallBlocklist",
                )
            ):
                raise ValueError(f"Existing extension policy conflicts: {other}; no files changed")
    auth = subprocess.run(["sudo", "-n", "true"], capture_output=True)
    if auth.returncode:
        raise PermissionError(
            "Administrator authentication required: run sudo -v, then retry installation."
        )
    if not remove:
        for raw, content in staged["files"].items():
            path = Path(raw)
            if path.exists() and path.read_text() != content:
                raise ValueError(f"Refusing to overwrite existing file: {path}")
        for raw, content in staged["files"].items():
            write(Path(raw), content)
        for raw, content in staged["policies"].items():
            path = Path(raw)
            subprocess.run(["sudo", "install", "-d", "-m", "755", str(path.parent)], check=True)
            staged_file = bundle / (
                "chrome-policy.json" if "chrome" in raw else "brave-policy.json"
            )
            write(staged_file, content)
            subprocess.run(["sudo", "install", "-m", "644", str(staged_file), raw], check=True)
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
        subprocess.run(
            ["systemctl", "--user", "enable", "--now", "raul-browser-updates.service"], check=True
        )
    else:
        subprocess.run(
            ["systemctl", "--user", "disable", "--now", "raul-browser-updates.service"], check=True
        )
        for raw, content in staged["policies"].items():
            path = Path(raw)
            if path.exists():
                if path.read_text() != content:
                    raise ValueError(f"Policy changed; refusing to remove {path}")
                subprocess.run(["sudo", "rm", "--", raw], check=True)
        for raw, content in staged["files"].items():
            path = Path(raw)
            if path.exists() and path.read_text() == content:
                path.unlink()
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["prepare", "install", "uninstall"])
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    if args.action == "prepare":
        print(prepare(Path(__file__).resolve().parents[2], args.data.resolve(), Path.home()))
    elif args.bundle:
        try:
            install(args.bundle.resolve(), remove=args.action == "uninstall")
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            parser.exit(1, f"Browser setup failed: {exc}\n")
    else:
        parser.error("--bundle is required")


if __name__ == "__main__":
    main()
