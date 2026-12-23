"""Manage file formats and approved source aliases. Syncs retain immutable resource identities."""

from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastmcp.dependencies import Depends as Inject
from fastmcp.server.dependencies import get_http_request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ontology.connectors import SQLConnection, discover
from src.lib.db.session import DbSession
from src.lib.installation import Installation
from src.models.ontology.model import OntologySync
from src.models.ontology.population import ConnectionProfile, ResourceVersion
from src.schemas.ontology.ingestion import ConnectionWrite, FileWrite, ManagedConnection, ManagedResource, ProfileRead, RelationWrite
from src.services.ontology.management.store import active_id

from .profiles import latest, profile_fingerprint, profiles


def _read(row):
    return ManagedResource(
        name=row.name, version=row.version, retired=row.retired, **{k: v for k, v in row.definition.items() if k in ("format", "sheet", "relation")}
    )


class RegistrationService:
    def __init__(self, session: Session, inventory: Installation):
        self.session = session
        self.inventory = inventory
        self.catalog = inventory.name
        self.profiles = profiles(inventory)

    def list_profiles(self):
        return [ProfileRead(name=k, connector=v.connector) for k, v in self.profiles.items()]

    def relations(self, profile: str) -> list[str]:
        config = self.profiles.get(profile)
        if config is None:
            raise HTTPException(404, "Unknown SQL profile")
        if isinstance(config, SQLConnection):
            return sorted(config.resources)
        try:
            return discover(config)
        except Exception:  # noqa: BLE001 - database drivers can include secrets in exception text
            raise HTTPException(409, "Cannot inspect the approved SQL schema") from None

    def connections(self):
        items = {}
        for row in latest(self.session, self.catalog):
            items.setdefault(row.connection, []).append(_read(row))
        return [
            ManagedConnection(name=row.name, profile=row.profile, version=row.version, resources=items.get(row.name, []))
            for row in self.session.scalars(
                select(ConnectionProfile).where(ConnectionProfile.catalog == self.catalog).order_by(ConnectionProfile.name)
            )
        ]

    def create(self, body: ConnectionWrite):
        active_id(self.session, self.catalog, lock=True)
        if body.name in self.inventory.connections or self.session.get(ConnectionProfile, (self.catalog, body.name)):
            raise HTTPException(409, "Connection name in use")
        if body.profile and body.profile not in self.profiles:
            raise HTTPException(404, "Unknown SQL profile")
        self.session.add(ConnectionProfile(catalog=self.catalog, version=1, **body.model_dump()))
        self.session.commit()
        return ManagedConnection(**body.model_dump(), version=1, resources=[])

    def register(self, name: str, body: FileWrite | RelationWrite):
        config = self._connection(name)
        if isinstance(body, FileWrite):
            if config.profile:
                raise HTTPException(422, "SQL profile requires a relation")
            data = body.model_dump(exclude={"name", "expected_version"})
        else:
            if not config.profile or body.relation not in self.relations(config.profile):
                raise HTTPException(422, "Choose a relation listed by the approved profile")
            profile = self.profiles[config.profile]
            table = profile.resources[body.relation] if isinstance(profile, SQLConnection) else body.relation
            data = {"table": table, "relation": body.relation, "profile_fingerprint": profile_fingerprint(profile, body.relation)}
        return self._version(config, body.name, body.expected_version, data)

    def _connection(self, name):
        config = self.session.get(ConnectionProfile, (self.catalog, name), with_for_update=True)
        if not config:
            raise HTTPException(404, "Unknown managed connection")
        return config

    def retire(self, name, resource, version):
        return self._version(self._connection(name), resource, version, None)

    def _version(self, connection, name, expected, data):
        prior = self.session.scalar(
            select(ResourceVersion)
            .where(ResourceVersion.catalog == self.catalog, ResourceVersion.connection == connection.name, ResourceVersion.name == name)
            .order_by(ResourceVersion.version.desc())
            .limit(1)
        )
        if (prior.version if prior else 0) != expected or (data is None and (not prior or prior.retired)):
            raise HTTPException(409, "Resource version changed or already retired")
        if self.session.scalar(
            select(OntologySync.id)
            .where(OntologySync.catalog == self.catalog, OntologySync.connection == connection.name, OntologySync.resource == name)
            .limit(1)
        ):
            raise HTTPException(409, "A sync owns this resource. Register a replacement under a new name.")
        row = ResourceVersion(
            catalog=self.catalog,
            connection=connection.name,
            name=name,
            version=expected + 1,
            definition=data if data is not None else prior.definition,
            retired=data is None,
        )
        connection.version += 1
        self.session.add(row)
        result = _read(row)
        self.session.commit()
        return result


def get_registration_service(session: DbSession, request: Annotated[Request, Inject(get_http_request)]):
    return RegistrationService(session, request.app.state.installation)


RegistrationServiceDep = Annotated[RegistrationService, Depends(get_registration_service), Inject(get_registration_service)]
