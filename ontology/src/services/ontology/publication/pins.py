'''Select the latest successful refresh of each participating pipeline in one ledger read.'''

from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import and_, exists, or_, select
from sqlalchemy.orm import Session

from ontology.model import PipelineDefinition, Snapshot
from src.lib.installation import Installation
from src.models.ontology.model import OntologyBinding, OntologyRun
from src.models.ontology.population import Promotion, Selection
from src.models.ontology.registry import OntologyRunKind, OntologyRunStatus


@dataclass(frozen=True)
class PublicationPin:
    run_id: int
    snapshot: Snapshot
    definition: PipelineDefinition


def published(revision: int | None, *, historical: bool = False):
    """Use the reviewed pointer for managed objects. Preserve standalone refresh history."""
    refresh = OntologyRun.kind == OntologyRunKind.REFRESH
    if historical:
        return or_(refresh, exists().where(Promotion.run_id == OntologyRun.id))
    matches = (Selection.catalog == OntologyRun.catalog, Selection.pipeline == OntologyBinding.pipeline)
    # A request using an older compiled model cannot consume a newer selection.
    return or_(
        exists().where(*matches, Selection.run_id == OntologyRun.id, Selection.revision <= (revision or 0)), and_(refresh, ~exists().where(*matches))
    )


def current_pins(session: Session, installation: Installation, pipelines: set[str]) -> dict[str, PublicationPin]:
    query = (
        select(OntologyBinding.pipeline, OntologyBinding.pipeline_definition, OntologyRun.id, OntologyRun.output, OntologyRun.inputs)
        .select_from(OntologyRun)
        .join(OntologyRun.binding)
        .where(
            OntologyRun.catalog == installation.name,
            published(installation.model_revision),
            OntologyRun.status == OntologyRunStatus.SUCCEEDED,
            OntologyBinding.pipeline.in_(pipelines),
        )
        .distinct(OntologyBinding.pipeline)
        .order_by(OntologyBinding.pipeline, OntologyRun.id.desc())
    )
    pins = {}
    for pipeline, definition, run_id, output, inputs in session.execute(query):
        installed = installation.pipeline_definitions[pipeline]
        if PipelineDefinition.model_validate(definition) != installed:
            raise HTTPException(409, f"Publication does not match the installed pipeline definition for {pipeline}")
        if {key for key in inputs if key.startswith("link:")} != set(installation.link_input_keys(pipeline).values()):
            raise HTTPException(409, f"Refresh {pipeline} with its installed link endpoints")
        pins[pipeline] = PublicationPin(run_id, Snapshot.model_validate(output), installed)
    if missing := pipelines - pins.keys():
        raise HTTPException(409, f"Publish the required pipeline first: {', '.join(sorted(missing))}")
    return pins
