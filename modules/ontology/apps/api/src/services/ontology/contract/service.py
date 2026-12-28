"""Validate curated selections against published data and save with optimistic concurrency."""

import hashlib
import json
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ontology.model import Relation
from src.lib.db.session import DbSession
from src.models.ontology.model import OntologyContract
from src.schemas.ontology.contract import ContractRead, ContractWrite, PublishedResource
from src.schemas.ontology.inputs import InputEvaluation, InputField
from src.schemas.ontology.publication import DatasetRead
from src.services.ontology.catalog.service import CatalogService, CatalogServiceDep
from src.services.ontology.contract.inputs import resolve
from src.services.ontology.management.store import active_id
from src.services.ontology.publication.service import PublicationService, PublicationServiceDep


class ContractService:
    def __init__(self, session: Session, catalog: CatalogService, publications: PublicationService):
        self.session = session
        self.catalog = catalog
        self.publications = publications
        self.installation = catalog.installation.name

    def get_resources(self) -> list[PublishedResource]:
        return self.describe(self.publications.get_datasets())

    def describe(self, datasets: list[DatasetRead]) -> list[PublishedResource]:
        """Use the same logical inventory for the editor and a subset of application publications."""
        by_pipeline = {dataset.pipeline: dataset for dataset in datasets}
        objects = {name: obj for name, obj in self.catalog.get_object_types().items() if obj.pipeline in by_pipeline}
        links = self.catalog.get_link_types()
        backing = {obj.pipeline for obj in objects.values()} | {link.pipeline for link in links}
        resources = [self._resource("dataset", d.pipeline, d) for d in datasets if d.pipeline not in backing]
        for name, obj in objects.items():
            dataset = by_pipeline[obj.pipeline]
            # A saved selection stays valid when its object type gains an interface.
            identity = obj.model_dump(mode="json", exclude={"interfaces"})
            if projection := self.catalog.installation.projections.get(name):
                output = Relation(
                    fields={k: dataset.output.fields[v] for k, v in projection.columns.items()},
                    nullable=sorted(k for k, v in projection.columns.items() if v in dataset.output.nullable),
                    units={k: dataset.output.units[v] for k, v in projection.columns.items() if v in dataset.output.units},
                    key=["ref"],
                )
                identity.update(columns=projection.columns, binding_id=dataset.binding_id)
                if projection.rules:
                    identity["value_types"] = {field: r.value_type for field, r in projection.rules.items()}
                dataset = dataset.model_copy(update={"output": output, "interface": projection.interface, "relationships": {}, "measures": {}})
            resource = self._resource("object", name, dataset, identity)
            resource.interfaces = obj.interfaces
            if projection:
                for field, rule in projection.rules.items():
                    resource.columns[field].value_type = rule.value_type
            resources.append(resource)
        for link in links:
            if link.pipeline in by_pipeline and link.source in objects and link.target in objects:
                identity = link.model_dump(mode="json")
                if link.pipeline in self.catalog.installation.selected_bindings:
                    identity.update(binding_id=by_pipeline[link.pipeline].binding_id)
                resource = self._resource("link", link.name, by_pipeline[link.pipeline], identity)
                resources.append(resource.model_copy(update=link.model_dump(include={"source", "target", "forward", "reverse", "cardinality"})))
        return resources

    @staticmethod
    def _resource(kind: Literal["dataset", "object", "link"], name: str, dataset: DatasetRead, binding: dict | None = None) -> PublishedResource:
        """Keep row refreshes independent of schema and endpoint changes."""
        schema = dataset.model_dump(mode="json", include={"pipeline", "interface", "output", "measures", "relationships"})
        definition = hashlib.sha256(json.dumps([schema, binding], sort_keys=True).encode()).hexdigest()
        columns = {}
        foreign_keys = {r.field for r in dataset.relationships.values()}
        if kind != "link":
            for field, data_type in dataset.output.fields.items():
                if kind == "object" and field in foreign_keys:
                    continue
                measure = dataset.measures.get(field)
                columns[field] = InputField(
                    type=data_type,
                    nullable=field in dataset.output.nullable,
                    grain=measure.grain if measure else None,
                    unit=measure.unit if measure else dataset.output.units.get(field),
                )
        return PublishedResource(
            kind=kind,
            name=name,
            definition=definition,
            pipeline=dataset.pipeline,
            fields=list(dataset.output.fields),
            columns=columns,
            key=dataset.output.key,
            interface=dataset.interface,
        )

    def get_contracts(self) -> list[ContractRead]:
        query = select(OntologyContract).where(OntologyContract.catalog == self.installation).order_by(OntologyContract.application_id)
        return [ContractRead.model_validate(row, from_attributes=True) for row in self.session.scalars(query)]

    def get_contract(self, application_id: UUID) -> ContractRead | None:
        row = self.session.get(OntologyContract, (self.installation, application_id))
        return ContractRead.model_validate(row, from_attributes=True) if row else None

    def evaluate(self, body: ContractWrite) -> InputEvaluation:
        return resolve(body, self.get_resources())[0]

    def validate(self, body: ContractWrite) -> list[dict]:
        inventory = {(r.kind, r.name): r for r in self.get_resources()}
        objects = {r.name for r in body.resources if r.kind == "object" and r.provided}
        selections = []
        for choice in body.resources:
            resource = inventory.get((choice.kind, choice.name))
            if resource is None:
                raise HTTPException(422, f"Unavailable {choice.kind} {choice.name}. Remove or replace the selection.")
            if choice.provided and choice.definition is not None and choice.definition != resource.definition:
                raise HTTPException(409, f"{choice.name} changed. Reload and review the current definition.")
            selections.append(choice.model_dump() | {"definition": resource.definition if choice.provided else None})
            if choice.provided and choice.kind == "link":
                for endpoint in (resource.source, resource.target):
                    if endpoint not in objects:
                        raise HTTPException(422, f"{choice.name} requires the {endpoint} object type")
        evaluation, _ = resolve(body, list(inventory.values()))
        for capability in evaluation.capabilities:
            for item in capability.inputs:
                if item.issues:
                    raise HTTPException(422, f"{item.alias} / {' '.join(item.issues)}")
        return selections

    def save(self, application_id: UUID, body: ContractWrite) -> ContractRead:
        """An absent Contract and a saved empty selection have different meanings."""
        if active_id(self.session, self.installation, lock=True) != self.catalog.installation.model_revision:
            raise HTTPException(409, "Ontology changed. Reload before saving.")
        resources = self.validate(body)
        if body.revision:
            previous = self.get_contract(application_id)
            if previous and previous.requirements:
                if not {"requirements", "bindings"}.issubset(body.model_fields_set):
                    raise HTTPException(409, "Reload the Contract and include its requirements and bindings")
                current = {(c.name, c.version): c.inputs for c in previous.requirements.capabilities}
                for capability in body.requirements.capabilities if body.requirements else []:
                    prior = current.get((capability.name, capability.version))
                    if prior and prior != capability.inputs:
                        raise HTTPException(422, f"Change the version of {capability.name} when changing its inputs")
        inputs = body.model_dump(include={"requirements", "bindings"})
        if body.revision == 0:
            statement = (
                insert(OntologyContract)
                .values(
                    catalog=self.installation,
                    application_id=application_id,
                    resources=resources,
                    revision=1,
                    **inputs,
                )
                .on_conflict_do_nothing()
            )
        else:
            statement = (
                update(OntologyContract)
                .where(
                    OntologyContract.catalog == self.installation,
                    OntologyContract.application_id == application_id,
                    OntologyContract.revision == body.revision,
                )
                .values(resources=resources, revision=body.revision + 1, **inputs)
            )
        row = self.session.scalar(statement.returning(OntologyContract).execution_options(populate_existing=True))
        if row is None:
            raise HTTPException(409, "Contract changed. Reload before saving.")
        result = ContractRead.model_validate(row, from_attributes=True)
        self.session.commit()
        return result


def get_contract_service(session: DbSession, catalog: CatalogServiceDep, publications: PublicationServiceDep) -> ContractService:
    return ContractService(session, catalog, publications)


ContractServiceDep = Annotated[ContractService, Depends(get_contract_service)]
