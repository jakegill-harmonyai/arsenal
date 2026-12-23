"""Registration and installation linking within a single spoke."""

from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException
from fastmcp.dependencies import Depends as Inject
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.lib.db.session import DbSession
from src.models.application import Application
from src.schemas.application import ApplicationCreate, ApplicationRead, ApplicationUpdate


class ApplicationService:
    def __init__(self, session: Session):
        self.session = session

    def list(self) -> list[ApplicationRead]:
        rows = self.session.scalars(select(Application).order_by(Application.name, Application.id))
        return [ApplicationRead.model_validate(row, from_attributes=True) for row in rows]

    def get(self, application_id: UUID) -> ApplicationRead:
        row = self._require(application_id)
        return ApplicationRead.model_validate(row, from_attributes=True)

    def create(self, body: ApplicationCreate) -> ApplicationRead:
        row = Application(**body.model_dump())
        self.session.add(row)
        return self._save(row)

    def update(self, application_id: UUID, body: ApplicationUpdate) -> ApplicationRead:
        row = self._require(application_id, lock=True)
        if body.revision != row.revision:
            raise HTTPException(409, "Registration changed. Reload before saving.")
        if row.parent_product and body.product == row.parent_product:
            raise HTTPException(422, "A fork must use its own installation")
        for key, value in body.model_dump(exclude={"revision"}).items():
            setattr(row, key, value)
        row.revision += 1
        return self._save(row)

    def _require(self, application_id: UUID, *, lock: bool = False) -> Application:
        row = self.session.get(Application, application_id, with_for_update=lock)
        if row is None:
            raise HTTPException(404, "Unknown application registration")
        return row

    def _save(self, row: Application) -> ApplicationRead:
        try:
            self.session.flush()
            result = ApplicationRead.model_validate(row, from_attributes=True)
            self.session.commit()
            return result
        except IntegrityError as error:
            self.session.rollback()
            if getattr(error.orig, "sqlstate", None) == "23505":
                raise HTTPException(409, "Installation already linked. Open its existing registration.") from error
            raise


def get_application_service(session: DbSession) -> ApplicationService:
    return ApplicationService(session)


ApplicationServiceDep = Annotated[ApplicationService, Depends(get_application_service), Inject(get_application_service)]
