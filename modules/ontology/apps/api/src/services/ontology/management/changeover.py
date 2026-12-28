"""Review a replacement against the exact publications and Contracts that would change."""

from dataclasses import asdict, dataclass, field

from sqlalchemy import func, select

from src.lib.installation import Installation
from src.models.ontology.model import OntologyContract, OntologyRun
from src.schemas.ontology.contract import ContractRead, PublishedResource
from src.schemas.ontology.management import ContractMigration, Definition, Review
from src.services.ontology.catalog.service import CatalogService
from src.services.ontology.contract.service import ContractService
from src.services.ontology.publication.service import PublicationService
from src.services.ontology.readiness.pipelines import assess_pipelines
from src.services.ontology.readiness.service import assess_application, assess_resources
from src.services.ontology.refresh.service import RefreshService

from .candidates import Candidates
from .comparison import PinnedOutput, check_keys
from .review import meaning


def _inventory(candidates: Candidates, view: Installation, runs: dict[str, OntologyRun]) -> dict[tuple[str, str], PublishedResource]:
    catalog = CatalogService(view)
    publications = PublicationService(candidates.session, catalog)
    contracts = ContractService(candidates.session, catalog, publications)
    return {(r.kind, r.name): r for r in contracts.describe(publications.describe_runs(list(runs.values())))}


def _compatible(old: PublishedResource, new: PublishedResource, base: Definition, proposal: Definition) -> bool:
    if old.kind == "dataset":
        return old.definition == new.definition
    if old.kind == "link":
        return meaning(base.links[old.name]) == meaning(proposal.links[old.name])

    def shape(model: Definition) -> dict:
        return {k: v for k, v in meaning(model.objects[old.name]).items() if k != "implements"}

    # A new interface only adds a guarantee. Losing one would break the inputs bound through it.
    return (
        shape(base) == shape(proposal)
        and old.key == new.key
        and old.columns == new.columns
        and old.interface == new.interface
        and set(old.interfaces) <= set(new.interfaces)
    )


@dataclass
class ContractPlan:
    updates: list[tuple[OntologyContract, list[dict]]] = field(default_factory=list)
    revisions: dict[str, int] = field(default_factory=dict)

    comparisons: dict[str, tuple[PinnedOutput, PinnedOutput]] = field(default_factory=dict)

    def evidence(self):
        return {name: [asdict(column) for column in pair] for name, pair in self.comparisons.items()}

    def verify(self, view: Installation, review: Review):
        """Scan only immutable pins, after releasing the PostgreSQL transaction."""
        for name, pair in sorted(self.comparisons.items()):
            try:
                check = check_keys(view, name, *pair)
                review.identity_checks.append(check)
                if check.missing:
                    review.issues.append(f"{name}: replacement loses {check.missing} existing object keys.")
            except ValueError as exc:
                review.issues.append(str(exc))
        if review.issues:
            review.review_token = None

    def apply(self):
        """The caller owns the active revision lock and commits once after promotion."""
        for row, resources in self.updates:
            row.resources = resources
            row.revision += 1

    def review(
        self,
        review: Review,
        candidates: Candidates,
        before: Installation,
        base: Definition,
        proposal: Definition,
        affected: set[tuple[str, str]],
        contracts: list[OntologyContract],
    ):
        if not contracts:
            return
        runs = candidates.proposed_runs
        previous = _inventory(candidates, before, candidates.current)
        following = _inventory(candidates, candidates.view, runs)
        session, view = candidates.session, candidates.view
        sources = RefreshService(session, view, PublicationService(session, candidates.catalog)).sources()
        pipelines = assess_pipelines(session, view, session.scalar(select(func.clock_timestamp())), runs, {}, sources, {})
        resources = assess_resources(view, following, pipelines)
        for row in contracts:
            app = str(row.application_id)
            self.revisions[app] = row.revision
            contract = ContractRead.model_validate(row, from_attributes=True)
            migrated = []
            for item in contract.resources:
                key = item.kind, item.name
                if not item.provided or key not in affected:
                    continue
                old, new = previous.get(key), following.get(key)
                label = f"{item.kind} {item.name}"
                if not old or old.definition != item.definition:
                    review.issues.append(f"{app}: review the existing selection for {label}.")
                    continue
                if not new or not _compatible(old, new, base, proposal):
                    review.issues.append(f"{app}: {label} would disappear or change its public definition.")
                    continue
                if old.definition == new.definition:
                    continue
                if new.pipeline not in candidates.outputs:
                    review.issues.append(f"{app}: {label} requires a reviewed candidate publication.")
                    continue
                if item.kind == "object":
                    self.comparisons[item.name] = (PinnedOutput.capture(candidates.current[old.pipeline]), PinnedOutput.capture(runs[new.pipeline]))
                item.definition = new.definition
                migrated.append(label)

            evaluation = assess_application(contract, following, resources, pipelines)
            for capability in evaluation.capabilities:
                for status in capability.inputs:
                    if status.issues:
                        review.issues.append(f"{app}: {status.alias}: {' '.join(status.issues)}")
                    if status.required and status.status == "bound" and not status.usable and candidates.needed.intersection(status.pipelines):
                        sources_at_risk = sorted(set(status.expired_sources + status.unknown_sources))
                        coverage = sorted(set(status.expired_coverage + status.unknown_coverage))
                        reasons = []
                        if sources_at_risk:
                            reasons.append(f"source age unavailable or expired for {', '.join(sources_at_risk)}")
                        if coverage:
                            reasons.append(f"coverage unavailable or expired for {', '.join(coverage)}")
                        problem = ". ".join(reasons) or status.state
                        review.issues.append(f"{app}: {status.alias}: {problem}")
            if migrated:
                review.contract_migrations.append(ContractMigration(application_id=app, revision=row.revision, resources=sorted(migrated)))
                self.updates.append((row, contract.model_dump()["resources"]))
