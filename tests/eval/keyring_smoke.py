"""Real desktop keyring round trip using only a disposable archive and credential."""

import secrets
import tempfile
from pathlib import Path
from unittest.mock import patch

from raul import cli
from raul.memory import keyring
from raul.memory.archive import ConversationArchive


def main():
    identity = None
    with tempfile.TemporaryDirectory(prefix="raul-keyring-smoke-") as folder:
        path = Path(folder) / "archive.sqlite3"
        password = secrets.token_urlsafe(32)
        try:
            with ConversationArchive(path) as archive:
                archive.setup(password)
                identity = archive.keyring_identity
                available, _ = keyring.request("set", identity, archive.export_key())
                assert available, "Desktop keyring unavailable or locked"
                archive.commit_user_request("test", "disposable test data")
                archive.commit_answer("test", "saved")
            with ConversationArchive(path) as archive:
                with patch.object(
                    cli, "_archive_passphrase", side_effect=AssertionError("prompted")
                ):
                    cli._unlock_archive(archive)
                assert archive.turns("test")[0]["data"]["text"] == "disposable test data"
            assert keyring.request("forget", identity)[0]
            assert keyring.request("get", identity) == (True, None)
            print("PASS: real keyring store, restart unlock, forget, missing-key lookup")
        finally:
            if identity:
                keyring.request("forget", identity)


if __name__ == "__main__":
    main()
