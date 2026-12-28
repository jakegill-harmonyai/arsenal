"""Resolve proposed edits and reject changes that would reinterpret a live application selection."""

from typing import TYPE_CHECKING

from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session

from src.models.ontology.management import InterfaceRow, LinkRow, ObjectProperty, ObjectRow, Revision
from src.models.ontology.model import OntologyContract
from src.models.ontology.values import QuantityKindRow, UnitRow, ValueTypeRow
from src.schemas.ontology.management import Definition, Difference, Edits, pipeline_of

if TYPE_CHECKING:
    from src.lib.installation import Installation


def _ordered(interfaces: list[str], prior: list[str]) -> str | list[str] | None:
    """Keep the first interface stable, since single-interface clients read it, and ignore the order of the rest."""
    if len(interfaces) < 2:
        return next(iter(interfaces), None)
    first = prior[0] if prior and prior[0] in interfaces else interfaces[0]
    return [first, *sorted(set(interfaces) - {first})]


def apply_edits(base: Definition, edits: Edits) -> Definition:
    candidate = base.model_copy(deep=True)
    for section in Edits.model_fields:
        members = getattr(candidate, section)
        for name, edit in getattr(edits, section).items():
            if edit is None:
                members.pop(name, None)
            else:
                members[name] = edit if isinstance(edit, str) else edit.model_copy(deep=True)
    for name, obj in candidate.objects.items():
        obj.implements = _ordered(obj.interfaces, base.objects[name].interfaces if name in base.objects else [])
    for members in (candidate.interfaces, candidate.objects):
        for member in members.values():
            for prop in member.properties.values():
                if prop.type is None and prop.value_type in candidate.value_types:
                    prop.type = candidate.value_types[prop.value_type].base_type
    return candidate


def _value(member):
    return member.model_dump(mode="json") if hasattr(member, "model_dump") else member


def differences(base: Definition, candidate: Definition) -> list[Difference]:
    changes = []
    for section in Definition.model_fields:
        before, after = getattr(base, section), getattr(candidate, section)
        for name in sorted(before.keys() | after.keys()):
            if before.get(name) != after.get(name):
                action = "add" if name not in before else "remove" if name not in after else "replace"
                changes.append(Difference(section=section, name=name, action=action, before=_value(before.get(name)), after=_value(after.get(name))))
    return changes


def check_identities(session: Session, catalog: str, base: Definition, candidate: Definition, restoring: bool) -> list[str]:
    issues = []
    immutable = (("interfaces", InterfaceRow), ("value_types", ValueTypeRow), ("quantity_kinds", QuantityKindRow), ("units", UnitRow))
    for section, _ in immutable:
        old, new = getattr(base, section), getattr(candidate, section)
        for name in old.keys() & new.keys():
            if old[name] != new[name]:
                issues.append(f"{name} is immutable. Declare a new identifier or version.")
    if not restoring:
        for section, table in (("objects", ObjectRow), ("links", LinkRow), *immutable):
            added = getattr(candidate, section).keys() - getattr(base, section).keys()
            if added:
                query = select(table.name).join(Revision).where(Revision.catalog == catalog, table.name.in_(added)).distinct()
                for name in session.scalars(query):
                    issues.append(f"Retired {section} identifier {name}. Restore a revision to recover it.")
        additions = [
            (name, field)
            for name, obj in candidate.objects.items()
            if name in base.objects
            for field in obj.properties.keys() - base.objects[name].properties.keys()
        ]
        if additions:
            query = (
                select(ObjectProperty.owner, ObjectProperty.name)
                .join(Revision)
                .where(Revision.catalog == catalog, tuple_(ObjectProperty.owner, ObjectProperty.name).in_(additions))
                .distinct()
            )
            for owner, field in session.execute(query):
                issues.append(f"Retired property identifier {owner}.{field}. Restore a revision to recover it.")
    return sorted(issues)


def _affected(model: Definition, objects: set[str], links: set[str]) -> tuple[set[tuple[str, str]], set[str]]:
    """Include endpoint dependencies, mapped outputs and potential changes to dataset classification."""
    resources = {("object", name) for name in objects}
    pipelines = {pipeline_of(model.object_mappings[name]) for name in objects if name in model.object_mappings}
    for name, link in model.links.items():
        if name in links or link.source in objects or link.target in objects:
            resources.add(("link", name))
            if mapping := model.link_mappings.get(name):
                pipelines.add(mapping.pipeline)
                if mapping.backing == "foreign_key":
                    resources.add(("object", link.source))
    resources.update(("dataset", name) for name in pipelines)
    return resources, pipelines


def meaning(member) -> dict:
    return member.model_dump(exclude={"display_name": True, "properties": {"__all__": {"display_name"}}})


def impact(
    session: Session, installation: "Installation", base: Definition, candidate: Definition, changes: list[Difference]
) -> tuple[list[str], set[tuple[str, str]], list[OntologyContract]]:
    """Display-only edits preserve the same application contract."""
    objects, links = set(), set()
    for change in changes:
        before = getattr(base, change.section).get(change.name)
        after = getattr(candidate, change.section).get(change.name)
        if change.action == "replace" and change.section in ("objects", "links") and meaning(before) == meaning(after):
            continue
        if change.section in ("objects", "object_mappings"):
            objects.add(change.name)
        if change.section in ("links", "link_mappings"):
            links.add(change.name)
    previous, old = _affected(base, objects, links)
    following, new = _affected(candidate, objects, links)
    resources = previous | following
    applications = []
    if resources:
        query = select(OntologyContract).where(OntologyContract.catalog == installation.name).order_by(OntologyContract.application_id)
        for contract in session.scalars(query):
            if any(r["provided"] and (r["kind"], r["name"]) in resources for r in contract.resources):
                applications.append(contract)
    return sorted(old | new), resources, applications
