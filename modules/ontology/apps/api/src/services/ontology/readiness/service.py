"""Trace each saved Contract to its active resources in one read-only ledger snapshot."""

from typing import Annotated

from fastapi import Depends, Request
from fastmcp.dependencies import Depends as Inject
from fastmcp.server.dependencies import get_http_request
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from src.lib.db.session import DbSession
from src.lib.installation import Installation
from src.schemas.ontology.contract import ContractRead, PublishedResource
from src.schemas.ontology.inputs import ApplicationInput, InputStatus
from src.schemas.ontology.readiness import (
    ApplicationReadiness,
    CapabilityReadiness,
    InputReadiness,
    PipelineReadiness,
    ReadinessReport,
    ResourceReadiness,
)
from src.services.ontology.catalog.service import CatalogService
from src.services.ontology.contract.inputs import resolve
from src.services.ontology.contract.service import ContractService
from src.services.ontology.management.store import installed
from src.services.ontology.publication.service import PublicationService
from src.services.ontology.refresh.policy import RefreshPolicyService
from src.services.ontology.refresh.service import RefreshService

from .pipelines import assess_pipelines, latest_refreshes, strictest_limit, worst


def assess_resources(installation: Installation, published: dict[tuple[str, str], PublishedResource], pipelines: dict[str, PipelineReadiness]):
    """Link traversal needs both endpoint publications, including for a foreign key."""
    dependencies = {key: {item.pipeline} for key, item in published.items()}
    for name, obj in installation.types.items():
        dependencies["object", name] = {obj.pipeline}
    for link in installation.links:
        dependencies["link", link.name] = {link.pipeline, installation.types[link.source].pipeline, installation.types[link.target].pipeline}
    resources = {}
    for key, names in sorted(dependencies.items()):
        pending = list(names)
        while pending:
            for parent in pipelines[pending.pop()].parents:
                if parent not in names:
                    names.add(parent)
                    pending.append(parent)
        state = worst([pipelines[name].state for name in names]) if key in published else "unavailable"
        resources[key] = ResourceReadiness(kind=key[0], name=key[1], pipelines=sorted(names), state=state)
    return resources


def _input(
    requirement: ApplicationInput,
    status: InputStatus,
    name: str | None,
    resource: ResourceReadiness | None,
    pipelines: dict[str, PipelineReadiness],
) -> InputReadiness:
    names = resource.pipelines if resource else []
    state = resource.state if resource and status.status == "bound" else "unavailable"
    expired, unknown = set(), set()
    expired_coverage, unknown_coverage = set(), set()
    for pipeline in names:
        for table, delivery in pipelines[pipeline].sources.items():
            delivery_limit = strictest_limit(requirement.max_source_age_seconds, delivery.max_age_seconds)
            source_limit = delivery.definition.max_coverage_age_seconds if delivery.definition else None
            coverage_limit = strictest_limit(requirement.max_coverage_age_seconds, source_limit)
            if delivery_limit:
                if delivery.age_seconds is None:
                    unknown.add(table)
                elif delivery.age_seconds > delivery_limit:
                    expired.add(table)
            if coverage_limit:
                if delivery.coverage_age_seconds is None:
                    unknown_coverage.add(table)
                elif delivery.coverage_age_seconds > coverage_limit:
                    expired_coverage.add(table)
    if unknown or unknown_coverage:
        state = "unavailable"
    elif expired or expired_coverage:
        state = worst([state, "stale"])
    return InputReadiness(
        **status.model_dump(),
        state=state,
        required=requirement.required,
        resource=name,
        pipelines=names,
        max_source_age_seconds=requirement.max_source_age_seconds,
        max_coverage_age_seconds=requirement.max_coverage_age_seconds,
        expired_coverage=sorted(expired_coverage),
        unknown_coverage=sorted(unknown_coverage),
        expired_sources=sorted(expired),
        unknown_sources=sorted(unknown),
    )


def assess_application(
    contract: ContractRead,
    published: dict[tuple[str, str], PublishedResource],
    resources: dict[tuple[str, str], ResourceReadiness],
    pipelines: dict[str, PipelineReadiness],
) -> ApplicationReadiness:
    selected = {}
    current = []
    for item in contract.resources:
        if not item.provided:
            continue
        key = (item.kind, item.name)
        if key in published and published[key].definition == item.definition:
            selected[key] = resources[key]
            current.append(published[key])
        else:
            selected[key] = ResourceReadiness(kind=item.kind, name=item.name, pipelines=[], state="unavailable")

    evaluation, _ = resolve(contract, current)
    bindings = {(b.capability, b.input): b.resource for b in contract.bindings}
    capabilities = []
    specs = contract.requirements.capabilities if contract.requirements else []
    for spec, capability in zip(specs, evaluation.capabilities, strict=True):
        inputs = []
        for requirement, status in zip(spec.inputs, capability.inputs, strict=True):
            name = bindings.get((spec.name, requirement.name))
            resource = selected.get((requirement.kind, name))
            inputs.append(_input(requirement, status, name, resource, pipelines))
        by_name = {item.input: item for item in inputs}
        for definition in spec.inputs:
            if definition.kind == "link":
                link = by_name[definition.name]
                link.state = worst([link.state, by_name[definition.source].state, by_name[definition.target].state])
        states = [i.state if i.required or i.usable else "degraded" for i in inputs]
        capabilities.append(CapabilityReadiness(capability=spec.name, version=spec.version, inputs=inputs, state=worst(states)))

    return ApplicationReadiness(
        application_id=contract.application_id, contract_revision=contract.revision, resources=list(selected.values()), capabilities=capabilities
    )


class ReadinessService:
    def __init__(self, session: Session, inventory: Installation):
        self.session = session
        self.inventory = inventory

    def report(self) -> ReadinessReport:
        session = self.session
        session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        now = session.scalar(select(func.now()))
        installation = installed(session, self.inventory)
        catalog = CatalogService(installation)
        publications = PublicationService(session, catalog)
        contracts = ContractService(session, catalog, publications)
        planner = RefreshService(session, installation, publications)

        runs = {run.binding.pipeline: run for run in publications.get_current_runs()}
        attempts = latest_refreshes(session, installation.name)
        sources = planner.sources()
        policies = RefreshPolicyService(session, planner).assess(now, runs, sources)
        pipelines = assess_pipelines(session, installation, now, runs, attempts, sources, policies)
        datasets = publications.describe_runs(list(runs.values()))
        published = {(item.kind, item.name): item for item in contracts.describe(datasets)}
        resources = assess_resources(installation, published, pipelines)
        return ReadinessReport(
            checked_at=now,
            ontology_revision=installation.model_revision,
            pipelines=pipelines,
            resources=list(resources.values()),
            applications=[assess_application(c, published, resources, pipelines) for c in contracts.get_contracts()],
        )


def get_readiness_service(session: DbSession, request: Annotated[Request, Inject(get_http_request)]) -> ReadinessService:
    return ReadinessService(session, request.app.state.installation)


ReadinessServiceDep = Annotated[ReadinessService, Depends(get_readiness_service), Inject(get_readiness_service)]
