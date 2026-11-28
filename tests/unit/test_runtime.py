from raul import cli, runtime
from raul.config import RaulConfig
from raul.memory.archive import ConversationArchive


class Model:
    def __init__(self, config):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def health(self):
        return True


class Bridge:
    def __init__(self, token):
        self.token = token

    def start(self):
        pass

    def close(self):
        pass


def test_shared_session_uses_real_archive_and_plain_tool_path(tmp_path, monkeypatch):
    config = RaulConfig(persona_file=tmp_path / "persona.md")
    config.persona_file.write_text("You are RAUL.")
    config.paths.data_dir = tmp_path / "data"
    config.paths.log_dir = tmp_path / "logs"
    config.paths.notes_dir = tmp_path / "data/notes"
    config.ensure_dirs()
    monkeypatch.setattr(runtime, "LLMClient", Model)
    monkeypatch.setattr(runtime, "BrowserBridge", Bridge)
    notices = []
    with runtime.open_session(
        config, password=lambda _: "test-password", notify=lambda *event: notices.append(event)
    ) as session:
        assert session.command("Write down shared runtime test").tool_events[-1].ok
        assert "shared runtime test" in session.command("Read my notes").text
        assert session.inspect("tools")["tools"]
        session_id = session.agent.session_id
        assert "Archived history was retained" in session.command("/reset").text
    with ConversationArchive(config.paths.data_dir / "conversation-archive.sqlite3") as archive:
        archive.unlock("test-password")
        assert any(r.get("tool") == "notes.append" for r in archive.turns(session_id))
    assert ("status", {"archive": "Unlocked"}) in notices


def test_notes_survive_session_restart(tmp_path, monkeypatch):
    config = RaulConfig(persona_file=tmp_path / "persona.md")
    config.persona_file.write_text("You are RAUL.")
    config.paths.data_dir = tmp_path / "data"
    config.paths.log_dir = tmp_path / "logs"
    config.paths.notes_dir = tmp_path / "data/notes"
    config.ensure_dirs()
    monkeypatch.setattr(runtime, "LLMClient", Model)
    monkeypatch.setattr(runtime, "BrowserBridge", Bridge)
    notices = []

    with runtime.open_session(
        config, password=lambda _: "test-password", notify=lambda *event: notices.append(event)
    ) as session:
        assert session.command("Write down the restart persistence check").tool_events[-1].ok
        notes_file = config.paths.notes_dir / "notes.md"
        assert notes_file.is_file()

    with runtime.open_session(
        config, password=lambda _: "test-password", notify=lambda *event: notices.append(event)
    ) as session:
        result = session.command("Read my notes")
        assert "restart persistence check" in result.text
        assert (config.paths.notes_dir / "notes.md").is_file()


def test_non_tty_and_explicit_plain_modes_keep_cli(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "_chat", lambda args: calls.append(args.plain) or 0)
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: False)
    assert cli.main(["chat"]) == 0
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli.sys.stdout, "isatty", lambda: True)
    assert cli.main(["chat", "--plain"]) == 0
    assert calls == [False, True]


def test_plain_startup_error_is_readable(monkeypatch, capsys):
    from raul.core.llm import LLMError

    def unavailable(_):
        raise LLMError("Local model is unreachable")

    monkeypatch.setattr(cli, "_chat", unavailable)
    assert cli.main(["chat", "--plain"]) == 1
    assert "Local model is unreachable" in capsys.readouterr().out
