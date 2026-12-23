"""Manage registered applications' Contracts. Ontology owns validation and atomic persistence."""

import difflib
import json
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException
from fastmcp.dependencies import Depends as Inject

from src.schemas.contract import ContractRead, ContractResource, ContractReview, ContractWrite
from src.services.application.service import ApplicationService, ApplicationServiceDep
from src.services.ontology import OntologyDep, OntologyService


def _lines(contract: ContractWrite) -> list[str]:
    return json.dumps(contract.model_dump(mode="json"), sort_keys=True, indent=2).splitlines(True)


class ContractService:
    def __init__(self, applications: ApplicationService, ontology: OntologyService):
        self.applications = applications
        self.ontology = ontology

    def _registered(self, application_id: UUID) -> None:
        self.applications.get(application_id)
        # Release the registration connection before contacting Ontology.
        self.applications.session.close()

    def list(self) -> list[ContractRead]:
        registered = {row.id for row in self.applications.list()}
        self.applications.session.close()
        return [item for item in self.ontology.contracts() if item.application_id in registered]

    def get(self, application_id: UUID) -> ContractRead | None:
        self._registered(application_id)
        return self.ontology.contract(application_id)

    def save(self, application_id: UUID, body: ContractWrite) -> ContractRead:
        self._registered(application_id)
        return self.ontology.save(application_id, body)

    def _current(self, application_id: UUID) -> ContractWrite:
        saved = self.get(application_id)
        if saved is None:
            return ContractWrite(revision=0, resources=[])
        return ContractWrite.model_validate(saved.model_dump(include=set(ContractWrite.model_fields)))

    def review_dataset(self, application_id: UUID, pipeline: str, provided: bool) -> ContractReview:
        current = self._current(application_id)
        dataset = next((r for r in self.ontology.resources() if r.kind == "dataset" and r.name == pipeline), None)
        if dataset is None:
            raise HTTPException(422, "No published dataset with this name and version")
        choice = ContractResource(kind="dataset", name=pipeline, provided=provided, definition=dataset.definition if provided else None)
        resources = list(current.resources)
        for i, item in enumerate(resources):
            if item.kind == "dataset" and item.name == pipeline:
                resources[i] = choice
                break
        else:
            resources.append(choice)
        draft = current.model_copy(update={"resources": resources})
        return self._review(application_id, current, draft)

    def review(self, application_id: UUID, draft: ContractWrite) -> ContractReview:
        current = self._current(application_id)
        if current.revision != draft.revision:
            raise HTTPException(409, "Contract changed. Reload and review the new revision.")
        if (current.requirements or current.bindings) and not {"requirements", "bindings"} <= draft.model_fields_set:
            raise HTTPException(409, "Include existing requirements and bindings in the reviewed draft")
        return self._review(application_id, current, draft)

    def _review(self, application_id: UUID, current: ContractWrite, draft: ContractWrite) -> ContractReview:
        changes = difflib.unified_diff(_lines(current), _lines(draft), "current", "proposed")
        return ContractReview(application_id=application_id, draft=draft, diff="".join(changes), evaluation=self.ontology.evaluate(draft))


def get_contract_service(applications: ApplicationServiceDep, ontology: OntologyDep) -> ContractService:
    return ContractService(applications, ontology)


ContractServiceDep = Annotated[ContractService, Depends(get_contract_service), Inject(get_contract_service)]
