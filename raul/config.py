"""Configuration loading for RAUL."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator


class ConfigError(RuntimeError):
    """Raised when the configuration cannot be loaded or validated."""


class OwnerConfig(BaseModel):
    title: str = "Sir"


class LLMConfig(BaseModel):
    base_url: str = "http://127.0.0.1:8080"
    model_path: Path = Path("~/models/Qwen3-8B-Q4_K_M.gguf")
    context_size: int = Field(default=8192, gt=512)
    max_tool_iterations: int = Field(default=5, gt=0)
    temperature: float = 0.3
    timeout_s: float = Field(default=120.0, gt=0)
    enable_thinking: bool = False
    max_answer_tokens: int = Field(default=400, gt=0)

    @field_validator("base_url")
    @classmethod
    def _validate_loopback_base_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme != "http":
            raise ValueError(
                f"llm.base_url must use the http scheme for the local model; got {value!r}"
            )
        host = parts.hostname
        if host not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError(f"llm.base_url must point at a loopback address; got {value!r}")
        if parts.port is None:
            raise ValueError(f"llm.base_url must set an explicit port; got {value!r}")
        return value


class PathsConfig(BaseModel):
    data_dir: Path = Path("data")
    notes_dir: Path = Path("data/notes")
    allowed_dirs: list[Path] = Field(default_factory=lambda: [Path("data/notes")])
    log_dir: Path = Path("logs")

    def resolved(self, base: Path) -> PathsConfig:
        return PathsConfig(
            data_dir=_resolve(self.data_dir, base),
            notes_dir=_resolve(self.notes_dir, base),
            allowed_dirs=[_resolve(path, base) for path in self.allowed_dirs],
            log_dir=_resolve(self.log_dir, base),
        )


class SystemToolsConfig(BaseModel):
    volume_step: int = 5
    apps: dict[str, str] = Field(default_factory=dict)
    browser_profile_dir: Path = Path("data/runtime/brave-raul")


class ToolsConfig(BaseModel):
    system: SystemToolsConfig = Field(default_factory=SystemToolsConfig)


class LoggingConfig(BaseModel):
    level: str = "INFO"
    json_output: bool = True


class IntegrationsConfig(BaseModel):
    calendar: bool = False
    home_assistant: bool = False


class RaulConfig(BaseModel):
    owner: OwnerConfig = Field(default_factory=OwnerConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    paths: PathsConfig = Field(default_factory=PathsConfig)
    tools: ToolsConfig = Field(default_factory=ToolsConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    integrations: IntegrationsConfig = Field(default_factory=IntegrationsConfig)
    persona_file: Path = Path("persona.md")

    def ensure_dirs(self) -> None:
        for directory in (self.paths.data_dir, self.paths.notes_dir, self.paths.log_dir):
            directory.mkdir(parents=True, exist_ok=True)
            directory.chmod(0o700)


def _resolve(path: Path, base: Path) -> Path:
    path = Path(path).expanduser()
    return path if path.is_absolute() else (base / path).resolve()


def load_config(path: str | Path | None = None) -> RaulConfig:
    raw = path or os.environ.get("RAUL_CONFIG", "config.toml")
    config_path = Path(raw).expanduser()
    if not config_path.is_file():
        raise ConfigError(f"config file not found: {config_path}")
    try:
        with config_path.open("rb") as handle:
            data = tomllib.load(handle)
        config = RaulConfig.model_validate(data)
    except (OSError, tomllib.TOMLDecodeError, ValueError) as exc:
        raise ConfigError(f"invalid config {config_path}: {exc}") from exc

    base = config_path.resolve().parent
    config.paths = config.paths.resolved(base)
    config.llm.model_path = _resolve(config.llm.model_path, base)
    config.persona_file = _resolve(config.persona_file, base)
    config.tools.system.browser_profile_dir = _resolve(
        config.tools.system.browser_profile_dir, base
    )
    try:
        config.ensure_dirs()
    except OSError as exc:
        raise ConfigError(f"cannot create config directories: {exc}") from exc
    return config
