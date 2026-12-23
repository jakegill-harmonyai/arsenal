"""Editor-only policy, human confirmation and local file access."""

import asyncio
import hashlib
import json
from pathlib import Path

import httpx
from fastmcp import Context
from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import Middleware
from fastmcp.tools import ToolResult
from pydantic import BaseModel, Field


class Approval(BaseModel):
    approve: bool = Field(default=False, strict=True, title="Apply this change")


class EditorPolicy(Middleware):
    def __init__(self, admin):
        self.admin = admin
        self.writes: set[str] = set()

    async def approve(self, ctx, name, args):
        target = self.admin.target
        review = args
        if name == "append_run" and args.get("body", {}).get("kind") not in (
            "refresh",
            "validation",
        ):
            raise ToolError("Specify validation or refresh explicitly")
        if name == "save_contract":
            change = await asyncio.to_thread(
                self.admin.registrar.review_contract, **args
            )
            review = change.model_dump(mode="json")
        if name == "finalize_pipeline_draft":
            draft = await asyncio.to_thread(
                self.admin.ontology.get_pipeline_draft, draft_id=args["draft_id"]
            )
            review = {**args, "pipeline": draft.spec.name}
        message = (
            f"{target.name} — {name}\nOntology {target.ontology}\nRegistrar {target.registrar}\n"
            + json.dumps(review, indent=2, ensure_ascii=False)
        )
        approval = await ctx.elicit(message, response_type=Approval)
        if approval.action != "accept" or approval.data.approve is not True:
            raise ToolError("Declined. No change submitted.")

    async def on_call_tool(self, context, call_next):
        name = context.message.name
        try:
            if name in self.writes:
                await self.approve(
                    context.fastmcp_context, name, context.message.arguments or {}
                )
            result = await call_next(context)
        except httpx.HTTPStatusError as exc:
            raise ToolError(
                f"Review rejected ({exc.response.status_code}). Reload and review the change."
            ) from exc
        if result.is_error:
            return result
        data = result.structured_content
        if (result.meta or {}).get("fastmcp", {}).get("wrap_result"):
            data = data["result"]
        return ToolResult(
            structured_content={
                "target": self.admin.target.name,
                "operation": name,
                "result": data,
            }
        )


def selected_files(paths: list[Path]) -> dict[str, Path]:
    files = {}
    for path in paths:
        if not path.is_file() or path.is_symlink() or path.name in files:
            raise ValueError("Select unique regular files by path")
        files[path.name] = path.resolve(strict=True)
    return files


def read_selected(files, name):
    path = files.get(name)
    if not path or path.is_symlink() or not path.is_file():
        raise ToolError("Choose a file explicitly supplied at server startup")
    with path.open("rb") as stream:
        data = stream.read(32 * 1024 * 1024 + 1)
    if not 0 < len(data) <= 32 * 1024 * 1024:
        raise ToolError("Select a nonempty file of at most 32 MiB")
    return data


def file_tools(server, policy, files):
    """Keep bytes out of MCP. Send the exact reviewed file to the binary HTTP endpoint."""

    async def send(ctx, operation, file, **params):
        data = await asyncio.to_thread(read_selected, files, file)
        review = dict(
            params, file=file, size=len(data), sha256=hashlib.sha256(data).hexdigest()
        )
        await policy.approve(ctx, operation.__name__, review)
        result = await asyncio.to_thread(operation, data, **params)
        return result.model_dump(mode="json")

    write = server.tool(
        annotations={"readOnlyHint": False, "destructiveHint": True}, output_schema=None
    )

    @write
    async def upload_sync_file(
        ctx: Context,
        name: str,
        file: str,
        request_id: str,
        source_version: int | None = None,
        complete_through: str | None = None,
    ):
        """Deliver a selected file by basename and request UUID. Poll get_sync_run."""
        return await send(
            ctx,
            policy.admin.ontology.upload_sync_file,
            file,
            filename=file,
            name=name,
            request_id=request_id,
            source_version=source_version,
            complete_through=complete_through,
        )

    @write
    async def stage_extraction_file(ctx: Context, name: str, sync: str, file: str):
        """Stage a selected file by basename for an extraction group."""
        return await send(
            ctx, policy.admin.ontology.stage_extraction_file, file, name=name, sync=sync
        )
