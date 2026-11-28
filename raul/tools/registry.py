"""Tool registry: decorator, schema generation, and dispatch."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, get_type_hints

from pydantic import BaseModel, ValidationError, create_model

from ..safety.permissions import Tier


class ToolError(RuntimeError):
    """Raised for invalid tool definitions or failed invocations."""


class UnknownTool(ToolError):
    """Raised when a requested tool is not registered."""


class ToolClarification(ToolError):
    """A selection is needed; choices come from current system inventory."""

    def __init__(self, message, choices):
        super().__init__(message)
        self.choices = choices


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    tier: Tier
    validator: Callable | None = None
    writes: bool = True


def tool(
    name: str,
    *,
    tier: Tier = Tier.SAFE,
    description: str | None = None,
    validator: Callable | None = None,
    writes: bool = True,
) -> Callable:
    """Mark a function as a RAUL tool and attach its metadata."""

    def decorator(func: Callable) -> Callable:
        func.__raul_tool__ = ToolSpec(
            name=name,
            description=description or inspect.getdoc(func) or name,
            tier=tier,
            validator=validator,
            writes=writes,
        )
        return func

    return decorator


def _args_model(func: Callable) -> type[BaseModel]:
    hints = get_type_hints(func, include_extras=True)
    signature = inspect.signature(func)
    fields: dict[str, tuple[Any, Any]] = {}
    for param_name, param in signature.parameters.items():
        if param.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        annotation = hints.get(param_name, Any)
        default = ... if param.default is inspect.Parameter.empty else param.default
        fields[param_name] = (annotation, default)
    return create_model(f"{func.__name__}_args", **fields)


class Tool:
    """A registered tool with a validated argument model."""

    def __init__(self, func: Callable) -> None:
        spec = getattr(func, "__raul_tool__", None)
        if not isinstance(spec, ToolSpec):
            raise ToolError(f"{func!r} is not decorated with @tool")
        self.spec = spec
        self.func = func
        self.args_model = _args_model(func)
        self.validator = spec.validator

    @property
    def name(self) -> str:
        return self.spec.name

    @property
    def tier(self) -> Tier:
        return self.spec.tier

    @property
    def description(self) -> str:
        return self.spec.description

    @property
    def writes(self) -> bool:
        return self.spec.writes

    def schema(self) -> dict[str, Any]:
        return self.args_model.model_json_schema()

    def catalog_entry(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.schema(),
        }

    def validate(self, args: dict[str, Any]) -> dict[str, Any]:
        try:
            validated = self.args_model.model_validate(args)
        except ValidationError as exc:
            raise ToolError(
                "; ".join(
                    f"{'.'.join(map(str, error['loc']))}: {error['msg']}"
                    for error in exc.errors(include_url=False, include_input=False)
                )
            ) from exc
        values = validated.model_dump()
        if self.validator:
            self.validator(**values)
        return values

    def invoke(self, args: dict[str, Any]) -> Any:
        return self.func(**self.validate(args))


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, func: Callable) -> Tool:
        registered = Tool(func)
        if registered.name in self._tools:
            raise ToolError(f"duplicate tool name: {registered.name}")
        self._tools[registered.name] = registered
        return registered

    def register_all(self, funcs: Iterable[Callable]) -> None:
        for func in funcs:
            self.register(func)

    def get(self, name: str) -> Tool:
        try:
            return self._tools[name]
        except KeyError as exc:
            raise UnknownTool(f"unknown tool: {name}") from exc

    def __contains__(self, name: object) -> bool:
        return name in self._tools

    def names(self) -> list[str]:
        return list(self._tools)

    def catalog(self) -> list[dict[str, Any]]:
        return [
            tool.catalog_entry() for tool in self._tools.values() if tool.tier is not Tier.BLOCKED
        ]

    def call(self, name: str, args: dict[str, Any]) -> str:
        registered = self.get(name)
        try:
            result = registered.invoke(args)
        except ToolClarification:
            raise
        except Exception as exc:  # surfaced to the model as tool output
            raise ToolError(f"{name} failed: {exc}") from exc
        return result if isinstance(result, str) else str(result)
