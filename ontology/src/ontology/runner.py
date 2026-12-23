'''Track standalone runs and their published results independently of the service.'''

import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from .execution import execute_run
from .iceberg import open_catalog, pin, resolve, tables
from .model import Binding, DuckDB, PipelineDefinition, Run, Runtimes, Snapshot


class Runner:
    def __init__(self, home: Path, catalog: str = "local", runtimes: Runtimes | None = None):
        '''Local runs survive restarts in the same spoke directory.'''
        home.mkdir(parents=True, exist_ok=True)
        self.location = home / "runs.db"
        self.catalog = open_catalog(home, catalog)
        self.name = catalog
        self.runtimes = runtimes or Runtimes(installed={"local": DuckDB()})
        with closing(self._db()) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, catalog TEXT, pipeline TEXT,
                    replay_of TEXT, status TEXT, manifest TEXT, error TEXT,
                    started_at TEXT DEFAULT CURRENT_TIMESTAMP, finished_at TEXT
                )
            """)

            self._upgrade_ledger(db)

    @staticmethod
    def _upgrade_ledger(db: sqlite3.Connection) -> None:
        """Keep a standalone history intact, including its pinned Iceberg snapshot IDs."""
        with db:
            db.execute("BEGIN IMMEDIATE")
            if not any(column[1] == "customer" for column in db.execute("PRAGMA table_info(runs)")):
                return
            scopes = db.execute("""
                SELECT customer FROM runs
                UNION SELECT json_extract(manifest, '$.binding.customer') FROM runs
                LIMIT 2
            """).fetchall()
            if len(scopes) > 1:
                raise ValueError("Separate the environments into independent homes before upgrading")
            db.execute("UPDATE runs SET manifest=json_remove(manifest, '$.binding.customer')")
            db.execute("ALTER TABLE runs DROP COLUMN customer")

    def _db(self):
        return sqlite3.connect(self.location, isolation_level=None)

    def get(self, run_id: str) -> Run:
        '''A run ID is valid only in the selected catalog.'''
        with closing(self._db()) as db:
            row = db.execute("SELECT manifest FROM runs WHERE id=? AND catalog=?", (run_id, self.name)).fetchone()
        if not row:
            raise ValueError(f"unknown run {run_id}")
        return Run.model_validate_json(row[0])

    def history(self) -> list[dict]:
        '''Operators can inspect failed attempts alongside successful runs.'''
        with closing(self._db()) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                """SELECT id, pipeline, status, replay_of, error, started_at, finished_at
                   FROM runs WHERE catalog=? ORDER BY rowid DESC""",
                (self.name,),
            )
            return [dict(row) for row in rows]

    def current(self, pipeline: str) -> Run:
        '''A failure or replay leaves the latest successful refresh current.'''
        with closing(self._db()) as db:
            row = db.execute(
                """SELECT manifest FROM runs
                   WHERE catalog=? AND pipeline=? AND status='succeeded' AND replay_of IS NULL
                   ORDER BY rowid DESC LIMIT 1""",
                (self.name, pipeline),
            ).fetchone()
        if not row:
            raise ValueError(f"no published output for {pipeline}")
        return Run.model_validate_json(row[0])

    def read(self, run: Run, limit: int | None = None):
        '''A preview reads the output snapshot recorded by the run.'''
        if run.catalog != self.name or not run.output:
            raise ValueError("run has no output in this catalog")
        table = resolve(self.catalog, run.output)
        return table.scan(snapshot_id=run.output.snapshot_id, limit=limit).to_arrow()

    def run(self, pipeline: PipelineDefinition, binding: Binding, runtime: str | None = None) -> Run:
        '''Pin primary sources and lookup tables before execution starts.'''
        binding.check(pipeline)
        runtime = self.runtimes.selection(runtime)
        self.runtimes.resolve(runtime, pipeline)
        inputs = {name: pin(self.catalog, name) for name in tables(binding)}
        return self._execute(pipeline, binding, runtime, inputs)

    def replay(self, run_id: str, runtime: str | None = None) -> Run:
        '''Changing engines preserves the original pipeline definition, binding and inputs.'''
        original = self.get(run_id)
        return self._execute(
            original.pipeline, original.binding, runtime or original.runtime, original.inputs, original.id
        )

    def _execute(
        self,
        pipeline: PipelineDefinition,
        binding: Binding,
        runtime: str,
        inputs: dict[str, Snapshot],
        replay_of: str | None = None,
    ) -> Run:
        '''Record failed attempts without exposing their candidate tables.'''
        config = self.runtimes.resolve(runtime, pipeline)
        run = Run(
            id=uuid4().hex,
            pipeline=pipeline,
            binding=binding,
            runtime=runtime,
            engine=config.engine,
            engine_version="pending",
            catalog=self.name,
            inputs=inputs,
            replay_of=replay_of,
        )
        with closing(self._db()) as db:
            db.execute(
                """INSERT INTO runs (id, catalog, pipeline, replay_of, status, manifest)
                   VALUES (?, ?, ?, ?, 'running', ?)""",
                (run.id, self.name, pipeline.identifier, replay_of, run.model_dump_json()),
            )
            try:
                execute_run(self.catalog, run, config)
            except BaseException as exc:
                db.execute(
                    """UPDATE runs SET status='failed', finished_at=CURRENT_TIMESTAMP, manifest=?, error=?
                       WHERE id=?""",
                    (
                        run.model_dump_json(),
                        str(exc) if isinstance(exc, ValueError) else type(exc).__name__,
                        run.id,
                    ),
                )
                raise
            db.execute(
                "UPDATE runs SET status='succeeded', finished_at=CURRENT_TIMESTAMP, manifest=? WHERE id=?",
                (run.model_dump_json(), run.id),
            )
        return run
