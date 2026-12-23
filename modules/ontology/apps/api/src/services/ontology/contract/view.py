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
from src.schemas.ontology.publication import DatasetRead, PublicationBatch, PublicationExtract, PublicationQuery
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

    def query(self, pipeline: str, body: PublicationQuery):
        dataset = self.dataset(pipeline)
        return self.publications.get_publication_rows(dataset.pipeline, body, expected=dataset, columns=self.columns(pipeline))

    def batch(self, pipeline: str, body: PublicationBatch):
        dataset = self.dataset(pipeline)
        return self.publications.query_batch(dataset.pipeline, body, expected=dataset, columns=self.columns(pipeline))

    def extract(self, pipeline: str, body: PublicationExtract):
        dataset = self.dataset(pipeline)
        return self.publications.extract(dataset.pipeline, body, expected=dataset, columns=self.columns(pipeline))

    def get_object(self, object_type: str, ref: str):
        if object_type not in self.objects:
            raise HTTPException(404, "Object unavailable")
        return self.project(self.publications.get_object(object_type, ref))

    def get_relationship(self, object_type: str, ref: str, relationship: str):
        if (object_type, relationship) not in self.relationships:
            raise HTTPException(404, "Relationship unavailable")
        page = self.publications.get_linked_objects(object_type, ref, relationship, 1, None)
        if not page.items:
            raise HTTPException(404, "Relationship unavailable")
        return self.project(page.items[0])

    def get_links(self, object_type: str, ref: str, role: str, limit: int, cursor: str | None):
        if (object_type, role) not in self.roles:
            raise HTTPException(404, "Link unavailable")
        page = self.publications.get_linked_objects(object_type, ref, role, limit, cursor)
        return page.model_copy(update={"items": [self.project(item) for item in page.items]})

    def get_input_object(self, alias: str, ref: str):
        item = self.named(alias, "object")
        return self.project_input(item, self.publications.get_object(item.resource.name, ref))

    def get_input_links(self, alias: str, ref: str, reverse: bool, limit: int, cursor: str | None):
        item = self.named(alias, "link")
        link = item.resource
        origin, role = (link.target, link.reverse) if reverse else (link.source, link.forward)
        if (origin, role) not in self.roles:
            raise HTTPException(404, "Link unavailable")
        spec = item.specification
        target = self.named(item.sibling(spec.source if reverse else spec.target), "object")
        page = self.publications.get_linked_objects(origin, ref, role, limit, cursor)
        return page.model_copy(update={"items": [self.project_input(target, obj) for obj in page.items]})

    def inspect(self) -> dict:
        return {
            "datasets": self.catalog(),
            "objects": self.object_types(),
            "links": self.links,
            "inputs": self.evaluation.capabilities,
        }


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
