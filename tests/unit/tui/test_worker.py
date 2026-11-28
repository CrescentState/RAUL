from contextlib import contextmanager
from queue import Queue
from threading import Event, get_ident
from types import SimpleNamespace

from raul.core.agent import AgentResult
from raul.memory.archive import ConversationArchive
from raul.tui.worker import SessionWorker


def test_worker_owns_archive_and_serializes_commands_and_shutdown(tmp_path):
    messages = Queue()
    entered = Event()
    release = Event()
    owner = []
    calls = []

    @contextmanager
    def factory(_config, **_callbacks):
        owner.append(get_ident())
        with ConversationArchive(tmp_path / "archive.sqlite3") as archive:
            archive.setup("test-only-password")

            def command(text, cancel_event):
                assert get_ident() == owner[0]
                entered.set()
                release.wait(2)
                archive.commit_user_request("test", text)
                archive.commit_answer("test", "done")
                calls.append(text)
                return AgentResult("done")

            yield SimpleNamespace(command=command, agent=SimpleNamespace())
        calls.append("closed")

    worker = SessionWorker(
        lambda kind, value: messages.put((kind, value)),
        session_factory=factory,
        config_loader=lambda _: None,
    )
    worker.start()
    assert messages.get(timeout=3)[0] == "ready"
    assert worker.submit("command", "one")
    assert entered.wait(2)
    assert not worker.submit("command", "two")
    worker.request_stop()
    assert worker.cancel.is_set()
    release.set()
    while messages.get(timeout=3)[0] != "idle":
        pass
    worker.close()
    worker.thread.join(timeout=3)
    assert not worker.thread.is_alive()
    assert owner[0] != get_ident() and calls == ["one", "closed"]


def test_closing_while_waiting_for_password_releases_worker():
    messages = Queue()

    @contextmanager
    def factory(_config, password, **_callbacks):
        assert password("Archive passphrase") is None
        yield SimpleNamespace()

    worker = SessionWorker(
        lambda kind, value: messages.put((kind, value)),
        session_factory=factory,
        config_loader=lambda _: None,
    )
    worker.start()
    assert messages.get(timeout=2)[0] == "password"
    worker.close()
    worker.thread.join(timeout=2)
    assert not worker.thread.is_alive()


def test_startup_failure_is_reported_without_a_traceback():
    messages = Queue()

    def loader(_):
        raise ValueError("Model configuration missing")

    worker = SessionWorker(lambda kind, value: messages.put((kind, value)), config_loader=loader)
    worker.start()
    assert messages.get(timeout=2) == ("fatal", "Model configuration missing")
    assert messages.get(timeout=2)[0] == "closed"
    worker.thread.join(timeout=2)
