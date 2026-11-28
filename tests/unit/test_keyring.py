import json
import subprocess
from types import SimpleNamespace

import pytest

from raul import cli
from raul.memory import keyring
from raul.memory.archive import ArchiveError, ConversationArchive


@pytest.fixture
def vault(monkeypatch):
    values = {}
    calls = []

    def request(operation, identity, key=None):
        calls.append((operation, identity))
        if operation == "set":
            values[identity] = key
        elif operation == "forget":
            values.pop(identity, None)
        return True, values.get(identity)

    monkeypatch.setattr(keyring, "request", request)
    return values, calls


def test_setup_then_restart_uses_keyring_without_passphrase(tmp_path, monkeypatch, vault):
    path = tmp_path / "archive.sqlite3"
    monkeypatch.setattr(cli, "_archive_passphrase", lambda: "test-passphrase")
    monkeypatch.setattr(cli.getpass, "getpass", lambda *_: "test-passphrase")
    with ConversationArchive(path) as archive:
        cli._unlock_archive(archive)
        archive.commit_user_request("owner", "private text")
        archive.commit_answer("owner", "saved")
        identity = archive.keyring_identity
    assert identity in vault[0]
    monkeypatch.setattr(
        cli, "_archive_passphrase", lambda: pytest.fail("Unexpected password prompt")
    )
    with ConversationArchive(path) as archive:
        cli._unlock_archive(archive)
        assert archive.turns("owner")[0]["data"]["text"] == "private text"
    assert "test-passphrase" not in repr(vault)


@pytest.mark.parametrize("stored", [None, b"x" * 32, b"invalid"])
def test_missing_or_invalid_key_falls_back_and_refreshes(tmp_path, monkeypatch, vault, stored):
    with ConversationArchive(tmp_path / "archive.sqlite3") as archive:
        archive.setup("test-passphrase")
        identity = archive.keyring_identity
        expected = archive.export_key()
        vault[0][identity] = stored
        prompts = []
        monkeypatch.setattr(
            cli, "_archive_passphrase", lambda: prompts.append(True) or "test-passphrase"
        )
        cli._unlock_archive(archive)
        assert prompts == [True]
        assert vault[0][identity] == expected


def test_archive_replacement_has_new_keyring_identity(tmp_path):
    path = tmp_path / "archive.sqlite3"
    with ConversationArchive(path) as archive:
        archive.setup("one")
        identity, key = archive.keyring_identity, archive.export_key()
    path.unlink()
    with ConversationArchive(path) as archive:
        archive.setup("two")
        assert archive.keyring_identity != identity
        with pytest.raises(ArchiveError):
            archive.unlock_key(key)
        with pytest.raises(ArchiveError):
            archive.export_key()


def test_forget_key_cli_does_not_unlock_or_reremember(tmp_path, monkeypatch, vault):
    from raul.config import RaulConfig

    config = RaulConfig()
    config.paths.data_dir = tmp_path
    config.paths.log_dir = tmp_path / "logs"
    with ConversationArchive(tmp_path / "conversation-archive.sqlite3") as archive:
        archive.setup("test-passphrase")
        vault[0][archive.keyring_identity] = archive.export_key()
    monkeypatch.setattr(cli, "_load", lambda _: config)
    monkeypatch.setattr(cli, "_archive_passphrase", lambda: pytest.fail("Unexpected unlock"))
    assert cli.main(["history", "forget-key"]) == 0
    assert not vault[0]
    assert [c[0] for c in vault[1]] == ["forget"]


def test_helper_uses_stdin_and_hides_failures(monkeypatch):
    # Override the suite's vault isolation to exercise the real transport with a fake subprocess.
    import importlib

    importlib.reload(keyring)
    observed = []

    def run(argv, **kwargs):
        observed.append((argv, kwargs))
        return SimpleNamespace(stdout=json.dumps({"available": True, "key": None}))

    monkeypatch.setattr(keyring.subprocess, "run", run)
    assert keyring.request("set", "identity", b"secret-key") == (True, None)
    assert "secret-key" not in repr(observed[0][0])
    assert json.loads(observed[0][1]["input"])["key"]
    monkeypatch.setattr(
        keyring.subprocess,
        "run",
        lambda *_a, **_k: (_ for _ in ()).throw(subprocess.TimeoutExpired("helper", 5)),
    )
    assert keyring.request("get", "identity") == (False, None)
