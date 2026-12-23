"""Spoke-local MCP transport. Only explicitly decorated handlers are tools."""

import os

from fastapi import HTTPException
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import Middleware
from fastmcp.tools import ToolResult


class ServiceErrors(Middleware):
    """Return service diagnostics while masking unexpected implementation failures."""

    async def on_call_tool(self, context, call_next):
        try:
            return await call_next(context)
        except ToolError as error:
            cause = error.__cause__
            if not isinstance(cause, HTTPException):
                raise
            return ToolResult(structured_content={"status": cause.status_code, "error": cause.detail}, is_error=True)


mcp = FastMCP("Registrar", mask_error_details=True, middleware=[ServiceErrors()])
inspect_tool = mcp.tool(annotations={"readOnlyHint": True}, meta={"access": "inspect"})
check_tool = mcp.tool(annotations={"readOnlyHint": True}, meta={"access": "check"})


def write_tool(handler):
    # AUTH Enable only in a trusted development installation until caller identity is enforced.
    if os.getenv("INDUSTRIALIZE_MCP_WRITES") == "1":
        return mcp.tool(handler, annotations={"readOnlyHint": False, "destructiveHint": True}, meta={"access": "write"})
    return handler
