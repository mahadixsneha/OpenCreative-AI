"""Tool registry — every agent action goes through a registered tool.

Tools are plain callables with a declared name/description/parameters.
Executing an unknown tool or passing bad arguments raises ToolError;
nothing silently succeeds.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


class ToolError(Exception):
    pass


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict  # name -> {"type": str, "required": bool}
    func: Callable[..., object]

    def run(self, **kwargs):
        for pname, spec in self.parameters.items():
            if spec.get("required") and pname not in kwargs:
                raise ToolError(f"tool '{self.name}' missing required parameter '{pname}'")
        unknown = set(kwargs) - set(self.parameters)
        if unknown:
            raise ToolError(f"tool '{self.name}' got unknown parameters: {sorted(unknown)}")
        return self.func(**kwargs)


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ToolError(f"tool '{tool.name}' already registered")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool:
        if name not in self._tools:
            raise ToolError(f"unknown tool '{name}' (available: {sorted(self._tools)})")
        return self._tools[name]

    def execute(self, name: str, **kwargs):
        return self.get(name).run(**kwargs)

    def list_tools(self) -> list[dict]:
        return [{"name": t.name, "description": t.description,
                 "parameters": t.parameters} for t in self._tools.values()]
