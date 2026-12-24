"""Disposable integration only. Cross the SDK/MCP boundary through the workspace HTTP endpoint."""

import asyncio
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx
from industrialize.ontology.management import Conflict, Management
from industrialize.ontology.sdk import Ontology
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client

SOURCE = 'exception_no,state,shift_code\nE1,open,A\nE2," open ",A\nE3,resolved,B\n'
COLUMNS = {"exception_id": "exception_no", "status": "state"}
SPEC = {
    "name": "shift_exceptions",
    "inputs": {
        "events": {
            "key": ["exception_id"],
            "fields": {"exception_id": "string", "status": "string"},
        }
    },
    "steps": [
        {
            "id": "clean",
            "operation": "convert",
            "input": "events",
            "field": "status",
            "target": "string",
            "trim": True,
        },
        {
            "id": "selected",
            "operation": "project",
            "input": "clean",
            "fields": ["exception_id", "status"],
        },
    ],
    "output": {"step": "selected", "key": ["exception_id"]},
}


def counts(view):
    rows = view.query(
        group_by=["status"], aggregates={"records": {"op": "count"}}
    ).complete()
    return {row["status"]: row["records"] for row in rows}


async def exercise(folder):
    assert os.environ["WORKSPACE_BUILD"] == "workspace-test"
    port = int(os.environ["WORKSPACE_PORT"])
    assert port > 1024 and port not in (5391, 8080)
    root = f"http://127.0.0.1:{port}/products"
    url = root + "/ontology/api"
    app = os.environ["WORKSPACE_ANALYTICS_APPLICATION_ID"]
    other = os.environ["WORKSPACE_EXPLORER_APPLICATION_ID"]
    csv = folder / "exceptions.csv"
    csv.write_text(SOURCE)
    config = folder / "targets.toml"
    config.write_text(
        f'[targets.dev-local]\nontology="{url}"\nregistrar="{root}/registrar/api"\n'
    )
    endpoint = f"http://127.0.0.1:{port}/mcp"
    async with httpx.AsyncClient() as http:
        for service in ("ontology", "registrar"):
            reply = await http.post(f"{root}/{service}/api/mcp/", json={})
            assert reply.status_code == 404, reply.text
        forbidden = await http.post(endpoint, headers={"Origin": "https://unknown.example"}, json={})
        assert forbidden.status_code == 403, forbidden.text
    approved = False

    async def consent(ctx, params):
        assert "dev-local" in params.message and "—" in params.message
        return types.ElicitResult(action="accept", content={"approve": approved})

    async with (
        streamable_http_client(endpoint) as (reader, writer, _),
        ClientSession(reader, writer, elicitation_callback=consent) as session,
    ):
        await session.initialize()
        tools = {tool.name for tool in (await session.list_tools()).tools}
        assert {
            "inspect_workspace",
            "create_pipeline_draft",
            "append_run",
            "review_dataset",
            "save_contract",
        } <= tools

        async def call(tool, **arguments):
            reply = await session.call_tool(tool, arguments)
            assert not reply.isError, (tool, reply.content)
            assert reply.structuredContent["target"] == "dev-local"
            return reply.structuredContent["result"]

        assert await call("inspect_workspace") == {"name": "dev-local", "writes": True}
        denied = await session.call_tool("create_pipeline_draft", {"body": SPEC})
        assert denied.isError and "Declined" in denied.content[0].text
        approved = True
        with (
            Management("dev-local", config=config) as admin,
            Ontology(url, application_id=app) as consumer,
            Ontology(url, application_id=other) as explorer,
        ):
            api = admin.ontology
            assert not api.get_pipeline_drafts()
            api.create_connection({"name": "incoming"})
            api.register_resource({"name": "tickets", "format": "csv"}, name="incoming")
            api.append_sync(
                {
                    "name": "tickets",
                    "connection": "incoming",
                    "resource": "tickets",
                    "destination": "raw.shift_exceptions",
                }
            )
            receipt = admin.upload("tickets", csv, request_id=uuid4())
            first = admin.wait_sync(receipt.id)
            assert first.status == "succeeded" and first.row_count == 3, first.error
            print("Source snapshot", first.output.snapshot_id, flush=True)
            source = await call("get_source", table="raw.shift_exceptions")
            assert set(source["fields"]) == {"exception_no", "state", "shift_code"}
            with Management("dev-local", config=config) as author:
                draft = author.pipelines.create_draft(**SPEC)
            resumed = await call("get_pipeline_draft", draft_id=draft.id)
            assert resumed["version"] == draft.version
            saved = await call(
                "edit_pipeline_draft",
                draft_id=draft.id,
                body={"spec": SPEC, "version": draft.version},
            )
            assert saved["version"] > draft.version
            assert admin.pipelines.validate(draft.id).version == saved["version"]
            try:
                admin.pipelines.edit(draft.id, draft.version, **SPEC)
                raise AssertionError("stale draft edit succeeded")
            except Conflict:
                pass
            review = await call("validate_pipeline_draft", draft_id=draft.id)
            assert review["output"]["key"] == ["exception_id"] and not review["issues"]
            finalized = await call(
                "finalize_pipeline_draft",
                draft_id=draft.id,
                body={k: review[k] for k in ("version", "review_token")},
            )
            pipeline = finalized["pipeline"]
            binding = {
                "pipeline": pipeline,
                "sources": {
                    "events": {"table": "raw.shift_exceptions", "columns": COLUMNS}
                },
            }
            await call("get_binding_preview", body=dict(binding, input="events"))
            api.get_binding_validation(binding)
            bound = api.append_binding(binding)
            test = admin.pipelines.run(bound.id, kind="validation", request_id=uuid4())
            assert admin.pipelines.wait(test.id).status == "succeeded"
            validation = await call("get_run_rows", run_id=test.id)
            expected = {"E1": "open", "E2": "open", "E3": "resolved"}
            assert not validation["truncated"]
            assert {
                row["exception_id"]: row["status"] for row in validation["rows"]
            } == expected
            assert not any(r.name == pipeline for r in admin.registrar.list_resources())
            intent = {
                "binding_id": bound.id,
                "kind": "refresh",
                "request_id": str(uuid4()),
            }
            run = await call("append_run", body=intent)
            assert api.append_run(intent).id == run["id"]
            original = admin.pipelines.wait(run["id"])
            assert (
                original.status == "succeeded"
                and original.inputs["raw.shift_exceptions"].snapshot_id
                == first.output.snapshot_id
            )
            assert not any(d.pipeline == pipeline for d in consumer.datasets())
            proposal = await call(
                "review_dataset", application_id=app, pipeline=pipeline
            )
            assert pipeline in proposal["diff"]
            contract = await call(
                "save_contract", application_id=app, body=proposal["draft"]
            )
            scope = await call("inspect_application", application_id=app)
            item = next(r for r in scope["datasets"] if r["pipeline"] == pipeline)
            assert (
                set(item["output"]["fields"]) == set(COLUMNS)
                and item["run_id"] == original.id
            )
            assert not any(d.pipeline == pipeline for d in explorer.datasets())
            try:
                explorer.publication(pipeline, run_id=original.id).query()
                raise AssertionError("unselected publication visible")
            except httpx.HTTPStatusError as exc:
                assert exc.response.status_code == 404
            pinned = consumer.publication(pipeline, run_id=original.id)
            assert counts(pinned) == {"open": 2, "resolved": 1}
            assert pinned.extract().table.num_rows == 3
            print(
                "Published",
                pipeline,
                "draft",
                draft.id,
                "binding",
                bound.id,
                "run",
                original.id,
                "contract",
                contract["revision"],
                flush=True,
            )

            def chart(mode, run_id):
                subprocess.run(
                    [
                        "node",
                        "verify-chart.mjs",
                        mode,
                        str(folder / "chart"),
                        pipeline,
                        str(run_id),
                    ],
                    check=True,
                )

            await asyncio.to_thread(chart, "create", original.id)
            csv.write_text(SOURCE.replace('" open "', "resolved"))
            assert (
                admin.wait_sync(
                    admin.upload("tickets", csv, request_id=uuid4()).id
                ).status
                == "succeeded"
            )
            refreshed = admin.pipelines.wait(
                admin.pipelines.run(bound.id, kind="refresh", request_id=uuid4()).id
            )
            assert refreshed.status == "succeeded"
            assert counts(consumer.publication(pipeline)) == {"open": 1, "resolved": 2}
            assert counts(pinned) == {"open": 2, "resolved": 1}
            await asyncio.to_thread(chart, "reopen", refreshed.id)
            # A new client can still explain and replay the previous run after a correction.
            step = await call(
                "get_step_rows", run_id=original.id, step="clean", limit=3
            )
            assert {
                row["exception_id"]: row["status"] for row in step["rows"]
            } == expected
            replay = await call(
                "append_replay", run_id=original.id, body={"request_id": str(uuid4())}
            )
            with Management("dev-local", config=config) as reviewer:
                repeated = reviewer.pipelines.wait(replay["id"])
                assert (
                    repeated.status == "succeeded" and repeated.replay_of == original.id
                )
                assert repeated.inputs == original.inputs
                rows = reviewer.ontology.get_run_rows(run_id=repeated.id)
                assert {
                    row["exception_id"]: row["status"] for row in rows.rows
                } == expected
            assert (
                next(d.run_id for d in consumer.datasets() if d.pipeline == pipeline)
                == refreshed.id
            )
            print(
                "Verified validation rows, step preview and non-publishing replay",
                repeated.id,
                flush=True,
            )
            csv.write_text(SOURCE + "E1,resolved,B\n")
            assert (
                admin.wait_sync(
                    admin.upload("tickets", csv, request_id=uuid4()).id
                ).status
                == "succeeded"
            )
            failed = admin.pipelines.wait(
                admin.pipelines.run(bound.id, kind="refresh", request_id=uuid4()).id
            )
            assert failed.status == "failed"
            assert (
                next(d.run_id for d in consumer.datasets() if d.pipeline == pipeline)
                == refreshed.id
            )

            assert "exceptions_v1" in api.discover_relations(profile="exception_export")
            api.create_connection({"name": "committed", "profile": "exception_export"})
            api.register_resource(
                {"name": "latest", "relation": "exceptions_v1"}, name="committed"
            )
            api.append_sync(
                {
                    "name": "submitted",
                    "connection": "committed",
                    "resource": "latest",
                    "destination": "raw.submitted",
                }
            )
            sql = admin.wait_sync(
                api.append_sync_run({"request_id": str(uuid4())}, name="submitted").id
            )
            assert sql.status == "succeeded" and sql.row_count == 3, sql.error
            binding["sources"]["events"] = {
                "table": "raw.submitted",
                "columns": {"exception_id": "ticket", "status": "current_status"},
            }
            sql_binding = api.append_binding(binding)
            delivered = admin.pipelines.wait(
                admin.pipelines.run(
                    sql_binding.id, kind="refresh", request_id=uuid4()
                ).id
            )
            assert delivered.status == "succeeded", delivered.error
            assert counts(consumer.publication(pipeline)) == {"open": 1, "resolved": 2}
            await asyncio.to_thread(chart, "reopen", delivered.id)
            remove = admin.review_dataset(app, pipeline, provided=False)
            admin.registrar.save_contract(remove["draft"], application_id=app)
            assert pipeline not in [d.pipeline for d in consumer.datasets()]
            try:
                pinned.query()
                raise AssertionError("withdrawn run still accessible")
            except httpx.HTTPStatusError as exc:
                assert exc.response.status_code == 404
            print(
                "Correction, pinned query, failed refresh, SQL rebinding and withdrawal verified."
            )


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        asyncio.run(exercise(Path(temp)))
