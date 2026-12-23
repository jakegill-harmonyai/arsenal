"""Resolve managed aliases using only operator-approved connections and relations."""

from copy import copy
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import Session

from ontology.connectors import FileConnection, FileResource, SQLConnection
from src.models.ontology.population import ConnectionProfile, ResourceVersion
from src.services.ontology.management.resolve import digest

if TYPE_CHECKING:
    from src.lib.installation import Installation


def profiles(inventory: "Installation"):
    return {
        name: config
        for name, config in inventory.connections.items()
        if isinstance(config, SQLConnection) and config.connector in ("postgresql", "mssql")
    } | inventory.sql_profiles


def profile_fingerprint(profile, relation):
    configuration = profile.model_dump(exclude={"resources"})
    if isinstance(profile, SQLConnection):
        configuration["resource"] = profile.resources.get(relation)
    return digest(configuration)


def latest(session: Session, catalog: str):
    query = select(ResourceVersion).where(ResourceVersion.catalog == catalog)
    return session.scalars(
        query.distinct(ResourceVersion.connection, ResourceVersion.name).order_by(
            ResourceVersion.connection, ResourceVersion.name, ResourceVersion.version.desc()
        )
    )


def with_connections(session: Session, inventory: "Installation"):
    view = copy(inventory)
    view.connections = inventory.connections.copy()
    view.connection_versions = {}
    configs = profiles(inventory)
    registered = {
        row.name: row
        for row in session.scalars(select(ConnectionProfile).where(ConnectionProfile.catalog == inventory.name).order_by(ConnectionProfile.name))
    }
    if not registered:
        return view
    entries = {name: {} for name in registered}
    for row in latest(session, inventory.name):
        if row.retired or row.connection not in entries:
            continue
        config = registered[row.connection]
        data = row.definition
        if config.profile is None:
            entries[config.name][row.name] = FileResource.model_validate(data)
        else:
            profile = configs.get(config.profile)
            if not profile or profile_fingerprint(profile, data["relation"]) != data["profile_fingerprint"]:
                continue
            entries[config.name][row.name] = data["table"]
    for name, row in registered.items():
        view.connection_versions[name] = row.version
        if name in view.connections:
            raise ValueError(f"Connection conflict: {name}")
        if not entries[name]:
            continue
        if row.profile:
            profile = configs[row.profile]
            view.connections[name] = SQLConnection(
                connector=profile.connector, url_env=profile.url_env, schema_name=profile.schema_name, resources=entries[name]
            )
        else:
            view.connections[name] = FileConnection(connector="files", resources=entries[name])
    return view
