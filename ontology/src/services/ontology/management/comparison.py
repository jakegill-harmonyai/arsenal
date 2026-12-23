"""Compare immutable Iceberg outputs using the object properties of each revision."""

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from decimal import Decimal

import duckdb
from fastapi import HTTPException
from pyiceberg.exceptions import NoSuchTableError

from ontology.iceberg import resolve as retained
from ontology.model import Snapshot
from ontology.relational import LOCAL_SQL
from src.lib.installation import Installation
from src.models.ontology.model import OntologyRun
from src.schemas.ontology.management import (
    Definition,
    Evidence,
    IdentityCheck,
    ObjectComparison,
    ObjectComparisonRequest,
    ObjectExample,
    PropertyComparison,
    Review,
    pipeline_of,
)

from .candidates import Candidates


@dataclass(frozen=True)
class PinnedOutput:
    run_id: int
    key: str
    snapshot: dict

    @classmethod
    def capture(cls, run: OntologyRun):
        (key,) = run.binding.pipeline_definition["output"]["key"]
        return cls(run.id, key, run.output)


@contextmanager
def _scan(view: Installation, previous: PinnedOutput, replacement: PinnedOutput, columns: tuple[tuple[str, ...], tuple[str, ...]] = ((), ())):
    """Read the key and only the requested columns. Both streams are consumed once."""
    try:
        with ExitStack() as stack:
            db = stack.enter_context(duckdb.connect(config={"threads": 2, "memory_limit": "256MB", "enable_external_access": False}))
            for alias, run, fields in (("prior_rows", previous, columns[0]), ("next_rows", replacement, columns[1])):
                snapshot = Snapshot.model_validate(run.snapshot)
                table = retained(view.catalog, snapshot)
                scan = table.scan(snapshot_id=snapshot.snapshot_id, selected_fields=(run.key, *fields))
                db.register(alias, stack.enter_context(scan.to_arrow_batch_reader()))
            yield db
    except (NoSuchTableError, ValueError, OSError, duckdb.Error) as exc:
        raise ValueError("Could not compare the retained object snapshots") from exc


def check_keys(view: Installation, name: str, previous: PinnedOutput, replacement: PinnedOutput) -> IdentityCheck:
    """Activation only needs key continuity and never returns business values."""
    try:
        with _scan(view, previous, replacement) as db:
            existing, missing = db.execute("""
                WITH prior(id) AS (SELECT * FROM prior_rows), replacement(id) AS (SELECT * FROM next_rows)
                SELECT count(*), count(*) FILTER (WHERE replacement.id IS NULL)
                FROM prior LEFT JOIN replacement ON prior.id = replacement.id
            """).fetchone()
    except ValueError as exc:
        raise ValueError(f"{name}: could not verify retained object keys") from exc
    return IdentityCheck(object_type=name, previous_run=previous.run_id, replacement_run=replacement.run_id, existing=existing, missing=missing)


def _columns(model: Definition, name: str) -> dict[str, str]:
    mapping = model.object_mappings[name]
    if isinstance(mapping, str):
        return {prop: prop for prop in model.objects[name].properties}
    return mapping.fields


@dataclass(frozen=True)
class ObjectPair:
    previous: PinnedOutput
    replacement: PinnedOutput
    key: str
    columns: dict[str, tuple[str, str]]

    @classmethod
    def capture(cls, candidates: Candidates, base: Definition, proposed: Definition, body: ObjectComparisonRequest):
        name = body.object_type
        if name not in base.object_mappings or name not in proposed.object_mappings:
            raise HTTPException(422, f"{name} needs an existing and a proposed mapping")
        previous = candidates.current.get(pipeline_of(base.object_mappings[name]))
        replacement = candidates.outputs.get(pipeline_of(proposed.object_mappings[name]))
        if not previous or not replacement:
            raise HTTPException(409, f"{name} needs a live publication and a replacement candidate")
        old, new = base.objects[name], proposed.objects[name]
        if old.key != new.key:
            raise HTTPException(409, f"{name} changed its identity property")
        fields = body.properties or sorted((old.properties.keys() | new.properties.keys()) - {old.key})
        if len(fields) > 64:
            raise HTTPException(422, "Select up to 64 properties for comparison")
        before, after = _columns(base, name), _columns(proposed, name)
        columns = {}
        for field in fields:
            if field == old.key:
                raise HTTPException(422, f"{name}.{field} already identifies matching objects")
            if field not in before or field not in after or old.properties[field].type != new.properties[field].type:
                raise HTTPException(422, f"{name}.{field} must have the same type on both mappings. Select comparable properties.")
            columns[field] = (before[field], after[field])
        return cls(PinnedOutput.capture(previous), PinnedOutput.capture(replacement), old.key, columns)

    def compare(self, view: Installation, review: Review, body: ObjectComparisonRequest, evidence: Evidence) -> ObjectComparison:
        """Compute exact totals and a bounded sample in one full join, outside the ledger transaction."""
        left, right = zip(*self.columns.values(), strict=True)
        query, parameters = self._query(body.sample_refs)
        with _scan(view, self.previous, self.replacement, (left, right)) as db:
            added, removed, changed, unchanged, sample, *counts = db.execute(query, parameters).fetchone()
        properties = {
            name: PropertyComparison(previous_column=old, replacement_column=new, changed=count)
            for (name, (old, new)), count in zip(self.columns.items(), counts, strict=True)
        }
        examples = {}
        for row in sample or []:
            before = row["prior"] if row["status"] != "added" else None
            after = row["replacement"] if row["status"] != "removed" else None
            fields = [name for name in properties if before and after and before[name] != after[name]]
            for values in (before, after):
                if values:
                    for field, value in values.items():
                        if isinstance(value, Decimal):
                            values[field] = str(value)
            examples[row["ref"]] = ObjectExample(ref=row["ref"], status=row["status"], before=before, after=after, changed_properties=fields)
        refs = body.sample_refs or sorted(examples, key=lambda ref: (examples[ref].status == "unchanged", ref))
        return ObjectComparison(
            change_id=review.change_id,
            version=review.version,
            base_revision=review.base_revision,
            object_type=body.object_type,
            key=self.key,
            previous_run=self.previous.run_id,
            replacement_run=self.replacement.run_id,
            evidence=evidence,
            added=added,
            removed=removed,
            changed=changed,
            unchanged=unchanged,
            properties=properties,
            examples=[examples[ref] for ref in refs if ref in examples],
            unmatched_refs=[ref for ref in refs if ref not in examples],
        )

    def _query(self, refs: list[str] | None) -> tuple[str, list]:
        """Use only mapped identifiers in SQL. Reference values restrict the sample, never the totals."""
        quote = LOCAL_SQL.quote
        old_key, new_key = f"o.{quote(self.previous.key)}", f"n.{quote(self.replacement.key)}"
        prior, replacement, differences, totals = [], [], [], []
        for i, (name, (old, new)) in enumerate(self.columns.items()):
            prior.append(f"{quote(name)} := o.{quote(old)}")
            replacement.append(f"{quote(name)} := n.{quote(new)}")
            differences.append(f"o.{quote(old)} IS DISTINCT FROM n.{quote(new)} AS d{i}")
            totals.append(f"count(*) FILTER (WHERE status = 'changed' AND d{i})")
        changed = " OR ".join(f"d{i}" for i in range(len(self.columns)))
        selected = "FILTER (WHERE ref IN (SELECT unnest(?)))" if refs else ""
        query = f"""
            WITH pairs AS (
                SELECT coalesce({old_key}, {new_key}) AS ref, {old_key} IS NULL AS added, {new_key} IS NULL AS removed,
                       struct_pack({", ".join(prior)}) AS prior, struct_pack({", ".join(replacement)}) AS replacement,
                       {", ".join(differences)}
                FROM prior_rows o FULL OUTER JOIN next_rows n ON {old_key} = {new_key}
            ), classified AS (
                SELECT *, CASE WHEN added THEN 'added' WHEN removed THEN 'removed'
                               WHEN {changed} THEN 'changed' ELSE 'unchanged' END AS status
                FROM pairs
            )
            SELECT count(*) FILTER (WHERE added), count(*) FILTER (WHERE removed),
                   count(*) FILTER (WHERE status = 'changed'), count(*) FILTER (WHERE status = 'unchanged'),
                   arg_min(struct_pack(ref, status, prior, replacement), struct_pack(unchanged := status = 'unchanged', ref := ref), ?) {selected},
                   {", ".join(totals)}
            FROM classified
        """
        return query, [len(refs), refs] if refs else [10]
