"""FastMCP editor bridge. Tool definitions and execution belong to the spoke."""

import argparse
import asyncio
from dataclasses import asdict
from functools import partial
from pathlib import Path

from fastmcp import Client, FastMCP
from fastmcp.server.providers.proxy import ProxyTool
from industrialize.ontology.management import Management
from industrialize.ontology.management.client import TARGETS

from .tools import EditorPolicy, file_tools, selected_files


async def build_server(admin, *, config=None, write=False, files=None):
    target = admin.target
    if write and target.name == "production":
        raise PermissionError("Production is inspection only")
    files = files or {}
    policy = EditorPolicy(admin)
    server = FastMCP("Industrialize", middleware=[policy], mask_error_details=True)
    allowed = {"inspect"}
    if target.name != "production":
        allowed.add("check")
    if write:
        allowed.add("write")

    @server.tool(annotations={"readOnlyHint": True}, output_schema=None)
    def inspect_workspace():
        """Identify this session's target, endpoints and available upload names."""
        return {**asdict(target), "files": list(files), "writes": bool(policy.writes)}

    if target.name == "staging":

        @server.tool(annotations={"readOnlyHint": True}, output_schema=None)
        def compare_pipeline(pipeline: str):
            """Compare a development definition to staging without transferring data."""
            with Management("dev-local", config=config) as source:
                return admin.compare_pipeline(source, pipeline)

    names = {
        "inspect_workspace",
        "compare_pipeline",
        "upload_sync_file",
        "stage_extraction_file",
    }
    for url in (target.ontology, target.registrar):
        client = partial(Client, url.rstrip("/") + "/mcp/", timeout=30)
        async with client() as upstream:
            tools = await upstream.list_tools()
        for tool in tools:
            access = (tool.meta or {}).get("access")
            if access not in allowed:
                continue
            if access != "write" and not (
                tool.annotations and tool.annotations.readOnlyHint
            ):
                continue
            if tool.name in names:
                raise ValueError(f"Conflicting MCP tool {tool.name}")
            names.add(tool.name)
            if access == "write":
                policy.writes.add(tool.name)
            proxy = ProxyTool.from_mcp_tool(client, tool)
            # The editor adds target and operation to the service result.
            proxy.output_schema = None
            server.add_tool(proxy)
    if files and "append_sync_run" in policy.writes:
        file_tools(server, policy, files)
    return server


async def serve(args):
    with Management(args.target, config=args.config) as admin:
        server = await build_server(
            admin, config=args.config, write=args.write, files=selected_files(args.file)
        )
        await server.run_stdio_async(show_banner=False, log_level="ERROR")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--target", choices=TARGETS, required=True)
    parser.add_argument(
        "--write",
        action="store_true",
        help="Review each mutation in development or staging",
    )
    parser.add_argument("--file", type=Path, action="append", default=[])
    args = parser.parse_args()
    if args.write and args.target == "production":
        parser.error("Production is inspection only")
    asyncio.run(serve(args))
