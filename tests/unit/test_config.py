from __future__ import annotations

from pathlib import Path

import pytest

from raul.config import ConfigError, load_config

CONFIG = """
persona_file = "persona.md"

[owner]
title = "Sir"

[paths]
data_dir = "data"
notes_dir = "data/notes"
allowed_dirs = ["data/notes"]
log_dir = "logs"

[llm]
max_tool_iterations = 3
"""


def test_load_config_resolves_paths(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text(CONFIG, encoding="utf-8")
    config = load_config(tmp_path / "config.toml")
    assert config.owner.title == "Sir"
    assert config.llm.max_tool_iterations == 3
    assert config.paths.data_dir == (tmp_path / "data").resolve()
    assert config.paths.notes_dir == (tmp_path / "data" / "notes").resolve()
    assert config.paths.allowed_dirs == [(tmp_path / "data" / "notes").resolve()]
    assert config.persona_file == (tmp_path / "persona.md").resolve()
    assert config.paths.data_dir.is_dir()


def test_missing_config_raises(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_config(tmp_path / "nope.toml")


def test_invalid_toml_raises(tmp_path: Path) -> None:
    bad = tmp_path / "config.toml"
    bad.write_text("this is not = valid = toml", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(bad)


def test_defaults_applied(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text("", encoding="utf-8")
    config = load_config(tmp_path / "config.toml")
    assert config.owner.title == "Sir"
    assert config.llm.base_url == "http://127.0.0.1:8080"
    assert config.llm.max_answer_tokens == 400


def test_repository_config_loads() -> None:
    root = Path(__file__).resolve().parents[2]
    config = load_config(root / "config.toml")
    assert config.owner.title == "Sir"
    assert config.tools.system.apps.get("browser") == "com.brave.Browser.desktop"
    assert config.tools.system.browser_profile_dir is not None
    assert config.persona_file.is_file()


LOOPBACK_BASE_URLS = [
    "http://127.0.0.1:8080",
    "http://localhost:8080",
    "http://[::1]:8080",
]

NON_LOOPBACK_BASE_URLS = [
    "http://example.com:8080",
    "http://192.168.0.10:8080",
    "https://127.0.0.1:8080",
    "http://127.0.0.1",
    "ftp://127.0.0.1:8080",
]


@pytest.mark.parametrize("base_url", LOOPBACK_BASE_URLS)
def test_loopback_base_url_is_accepted(tmp_path: Path, base_url: str) -> None:
    config_file = tmp_path / "config.toml"
    config_file.write_text(f'[llm]\nbase_url = "{base_url}"\n', encoding="utf-8")
    config = load_config(config_file)
    assert config.llm.base_url == base_url


@pytest.mark.parametrize("base_url", NON_LOOPBACK_BASE_URLS)
def test_non_loopback_or_insecure_base_url_is_rejected(tmp_path: Path, base_url: str) -> None:
    config_file = tmp_path / "config.toml"
    config_file.write_text(f'[llm]\nbase_url = "{base_url}"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="loopback"):
        load_config(config_file)
