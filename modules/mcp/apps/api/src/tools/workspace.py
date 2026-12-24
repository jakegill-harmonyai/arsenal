"""Identify the deployment before requesting changes."""

from ..registration import ToolRegistry


def register(registry: ToolRegistry) -> None:
    @registry.tool("inspect")
    def inspect_workspace() -> dict[str, str | bool]:
        """Identify the deployment and whether reviewed changes are enabled."""
        return {"name": registry.target, "writes": "write" in registry.allowed}
