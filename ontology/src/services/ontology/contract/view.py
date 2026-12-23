"""Resolve one application's saved selection against this request's publication inventory."""

from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from ontology.model import Relation
from src.lib.db.session import DbSession
from src.schemas.ontology.catalog import ObjectType
from src.schemas.ontology.inputs import InputEvaluation
from src.schemas.ontology.publication import DatasetRead
from src.schemas.ontology.run import ObjectRead
from src.services.ontology.catalog.service import CatalogService
from src.services.ontology.contract.inputs import ResolvedInput, resolve
from src.services.ontology.contract.service import ContractService
from src.services.ontology.management.store import installed
from src.services.ontology.publication.service import PublicationService


class ContractView:
    def __init__(self, application_id: UUID, service: ContractService):
        self.publications = service.publications
        contract = service.get_contract(application_id)
        objects = service.catalog.get_object_types()
        links = service.catalog.get_link_types()
        choices = contract.resources if contract else []
        selected = {(r.kind, r.name): r.definition for r in choices if r.provided and r.definition}
        pipelines = {name for kind, name in selected if kind == "dataset"}
        pipelines.update(obj.pipeline for name, obj in objects.items() if ("object", name) in selected)
        pipelines.update(link.pipeline for link in links if ("link", link.name) in selected)
        publications = self.publications.get_datasets(pipelines) if pipelines else []
        current = [r for r in service.describe(publications) if selected.get((r.kind, r.name)) == r.definition]
        active = {(r.kind, r.name) for r in current}
        self.evaluation, self.inputs = resolve(contract, current) if contract else (InputEvaluation(requirements=None, capabilities=[]), {})
        self.datasets = {d.pipeline: d for d in publications if ("dataset", d.pipeline) in active}
        self.objects = {name: obj for name, obj in objects.items() if ("object", name) in active}
        self.links = [link for link in links if ("link", link.name) in active and link.source in self.objects and link.target in self.objects]
        self.roles = {(link.source, link.forward) for link in self.links} | {(link.target, link.reverse) for link in self.links}
        self.relationships = {(link.source, link.forward) for link in self.links if link.backing == "foreign_key"}
        self.hidden: dict[str, set[str]] = {}
        for link in links:
            if (
                link.backing == "foreign_key"
                and link.source not in service.catalog.installation.projections
                and (link.source, link.forward) not in self.relationships
            ):
                self.hidden.setdefault(link.source, set()).add(link.target_field)

    def catalog(self) -> list[DatasetRead]:
        interfaces = {d.interface for d in self.datasets.values() if d.interface}
        return [
            d.model_copy(update={"relationships": {k: r for k, r in d.relationships.items() if r.interface in interfaces}})
            for d in self.datasets.values()
        ] + [self._project_dataset(i) for i in self.inputs.values() if i.resource.kind == "dataset"]

    def _project_dataset(self, item: ResolvedInput) -> DatasetRead:
        dataset = self.datasets[item.resource.name]
        fields = item.binding.fields
        names = {local: logical for logical, local in fields.items()}
        output = Relation(
            fields={k: dataset.output.fields[v] for k, v in fields.items()},
            key=[names[k] for k in dataset.output.key],
            units={names[k]: unit for k, unit in dataset.output.units.items() if k in names},
            nullable=[names[k] for k in dataset.output.nullable if k in names],
            time_series=[names[k] for k in dataset.output.time_series if k in names],
        )
        measures = {names[k]: v for k, v in dataset.measures.items() if k in names}
        return dataset.model_copy(update={"pipeline": item.alias, "output": output, "measures": measures, "interface": None, "relationships": {}})

    def named(self, alias: str, kind: str) -> ResolvedInput:
        item = self.inputs.get(alias)
        if not item or item.resource.kind != kind:
            raise HTTPException(404, "Input unavailable")
        return item

    def project_input(self, item: ResolvedInput, obj: ObjectRead) -> ObjectRead:
        obj = self.project(obj)
        values = {**obj.properties, "ref": obj.ref, "label": obj.label}
        fields = {k: values[v] for k, v in item.binding.fields.items()}
        return obj.model_copy(
            update={
                "object_type": item.alias,
                "ref": fields.pop("ref"),
                "label": fields.pop("label"),
                "properties": fields,
                "relationships": {},
            }
        )

    def columns(self, pipeline: str) -> dict[str, str] | None:
        return self.named(pipeline, "dataset").binding.fields if pipeline in self.inputs else None

    def dataset(self, pipeline: str) -> DatasetRead:
        if pipeline in self.inputs:
            pipeline = self.named(pipeline, "dataset").resource.name
        if pipeline not in self.datasets:
            raise HTTPException(404, "Publication unavailable")
        return self.datasets[pipeline]

    def object_types(self) -> dict[str, ObjectType]:
        return {
            name: obj.model_copy(
                update={
                    "targets": {k: v for k, v in obj.targets.items() if (name, k) in self.relationships},
                    "inverses": {k: v for k, v in obj.inverses.items() if (name, k) in self.relationships},
                }
            )
            for name, obj in self.objects.items()
        }

    def project(self, obj: ObjectRead) -> ObjectRead:
        """Hide the raw foreign key as well as the relationship on every returned object."""
        hidden = self.hidden.get(obj.object_type, set())
        return obj.model_copy(
            update={
                "properties": {k: v for k, v in obj.properties.items() if k not in hidden},
                "relationships": {k: v for k, v in obj.relationships.items() if (obj.object_type, k) in self.relationships},
            }
        )


def get_contract_view(application_id: UUID, session: DbSession, request: Request) -> ContractView:
    """A concurrent activation cannot split the model, Contract and publication selection."""
    try:
        session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        catalog = CatalogService(installed(session, request.app.state.installation))
        service = ContractService(session, catalog, PublicationService(session, catalog))
        return ContractView(application_id, service)
    except SQLAlchemyError as exc:
        raise HTTPException(503, "Could not load the Contract. Retry the request.") from exc


ContractViewDep = Annotated[ContractView, Depends(get_contract_view)]
