"""Seed an isolated mock PostgreSQL ERP and deliver the quality export through the upload API."""

import csv
import io
import json
import os
from datetime import datetime
from time import monotonic, sleep
from urllib.request import Request, urlopen
from uuid import uuid4

import psycopg
from psycopg import sql

from examples.demo import request
from examples.erp.seed import datasets, publish

API = "http://api:8000"
ROOT = f"{API}/ontology"


def populate_erp(tables: dict[str, list[dict]]) -> None:
    """The demo owner creates missing tables. Only the read-only role is configured in Ontology."""
    types = {str: "text", int: "bigint", bool: "boolean", datetime: "timestamptz"}
    with psycopg.connect(os.environ["ERP_DEMO_URL"]) as db:
        if not db.execute("SELECT 1 FROM pg_roles WHERE rolname = 'erp_reader'").fetchone():
            db.execute("CREATE ROLE erp_reader LOGIN PASSWORD 'development'")
        for name, rows in tables.items():
            relation = sql.Identifier(name.removeprefix("erp_"))
            if not db.execute("SELECT to_regclass(%s)", (name.removeprefix("erp_"),)).fetchone()[0]:
                columns = []
                for key in rows[0]:
                    kind = next(type(row[key]) for row in rows if row[key] is not None)
                    columns.append(sql.SQL("{} {}").format(sql.Identifier(key), sql.SQL(types[kind])))
                db.execute(sql.SQL("CREATE TABLE {} ({})").format(relation, sql.SQL(", ").join(columns)))
                with db.cursor().copy(sql.SQL("COPY {} FROM STDIN").format(relation)) as writer:
                    for row in rows:
                        writer.write_row([row[key] for key in rows[0]])
            db.execute(sql.SQL("GRANT SELECT ON {} TO erp_reader").format(relation))


def export_csv(rows: list[dict]) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode()


def upload(name: str, content: bytes) -> dict:
    url = f"{ROOT}/syncs/{name}/uploads?request_id={uuid4()}&filename=inspection-results.csv"
    with urlopen(Request(url, data=content, headers={"Content-Type": "application/octet-stream"}), timeout=30) as response:
        return json.load(response)


def seed() -> None:
    tables = datasets()
    results = export_csv(tables.pop("erp_results"))
    populate_erp(tables)
    registered = {sync["name"]: sync for sync in request(f"{ROOT}/syncs")}
    resources = {name: ("factory_erp", name.removeprefix("erp_")) for name in tables}
    resources["erp_results"] = ("quality_exports", "inspection_results")
    resources["erp_shifts"] = ("quality_exports", "shifts")
    for name, (connection, resource) in resources.items():
        body = {"name": name, "connection": connection, "resource": resource, "destination": f"raw.{name}"}
        sync = registered.get(name) or request(f"{ROOT}/syncs", body)
        if not sync["installed"] or any(sync[key] != value for key, value in body.items()):
            raise ValueError(f"Unexpected sync for {name}")
        # Keep user replacements and leave the optional workbook ready for its first upload.
        if sync["checkpoint"] or name == "erp_shifts":
            continue
        run = sync["latest_run"]
        if not run or run["status"] not in ("queued", "running"):
            run = upload(name, results) if name == "erp_results" else request(f"{ROOT}/syncs/{name}/runs", {"request_id": str(uuid4())})
        deadline = monotonic() + 90
        while run["status"] in ("queued", "running"):
            if monotonic() > deadline:
                raise TimeoutError(f"Check worker logs for sync {name}")
            sleep(0.25)
            run = request(f"{ROOT}/sync-runs/{run['id']}")
        if run["status"] != "succeeded":
            raise RuntimeError(f"{name}: {run['error']}")
        print(f"{connection}.{resource} → {sync['destination']} ({run['row_count']} rows)")
    publish(API)


if __name__ == "__main__":
    seed()
