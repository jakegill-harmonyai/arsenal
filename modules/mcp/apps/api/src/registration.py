"""Shared access policy and HTTP error handling for explicitly registered tools."""

import asyncio
import json
from collections.abc import Callable
from functools import wraps
from typing import Any, Literal

import httpx
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_context
from fastmcp.tools import ToolResult
from pydantic import BaseModel, Field, TypeAdapter

wire = TypeAdapter(Any)
type Access = Literal["inspect", "check", "write"]


class Approval(BaseModel):
    approve: bool = Field(default=False, strict=True, title="Apply this change")


async def confirm(target: str, name: str, review: object) -> None:
    payload = wire.dump_python(review, mode="json", exclude_unset=True)
    message = f"{target} — {name}\n" + json.dumps(payload, indent=2, ensure_ascii=False)
    answer = await get_context().elicit(message, response_type=Approval)
    if answer.action != "accept" or answer.data.approve is not True:
        raise ToolError("Declined. No change submitted.")


def http_error(response: httpx.Response) -> ToolResult:
    status = response.status_code
    detail = "Management API unavailable"
    if 400 <= status < 500:
        try:
            detail = response.json().get("detail", "Request rejected")
        except (ValueError, AttributeError):
            detail = "Request rejected"
    return ToolResult(structured_content={"status": status, "error": detail}, is_error=True)


class ToolRegistry:
    """Register transport wrappers with FastMCP and preserve the typed SDK functions for editors."""

    def __init__(self, server: FastMCP, target: str, *, write: bool):
        self.server = server
        self.target = target
        self.allowed: set[Access] = {"inspect"}
        if target != "production":
            self.allowed.add("check")
        if write:
            if target == "production":
                raise PermissionError("Production is inspection only")
            self.allowed.add("write")

    def tool(self, access: Access, *, review: Callable[..., object] | None = None):
        def decorate[F: Callable[..., Any]](fn: F) -> F:
            if access not in self.allowed:
                return fn
            mutation = access == "write"
            domain = fn.__module__.removeprefix("src.tools.")

            @wraps(fn)
            async def invoke(**arguments):
                try:
                    if mutation:
                        preview = await asyncio.to_thread(review, **arguments) if review else arguments
                        await confirm(self.target, fn.__name__, preview)
                    value = await asyncio.to_thread(fn, **arguments)
                except httpx.HTTPStatusError as exc:
                    return http_error(exc.response)
                except httpx.RequestError as exc:
                    raise ToolError("Management API unreachable. Check current state before retrying.") from exc
                return ToolResult(
                    structured_content={
                        "target": self.target,
                        "operation": fn.__name__,
                        "result": wire.dump_python(value, mode="json", exclude_unset=True),
                    }
                )

            self.server.tool(
                invoke,
                output_schema=None,
                tags={domain},
                meta={"access": access, "domain": domain},
                annotations={"readOnlyHint": not mutation, "destructiveHint": mutation},
            )
            return fn

        return decorate
