import pytest

from raul.memory import keyring


@pytest.fixture(autouse=True)
def isolate_desktop_keyring(monkeypatch):
    """Unit tests must never store test archive credentials in the owner's vault."""
    monkeypatch.setattr(keyring, "request", lambda *_: (False, None))
