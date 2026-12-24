"""Read published data selected for one registered application."""

from fastapi import APIRouter, Depends, Response

from src.lib.db.pagination import Page
from src.routes.ontology.arrow import EXTRACT_RESPONSES, arrow_response
from src.routes.ontology.router import Limit, reject_obsolete_scope
from src.schemas.ontology.catalog import LinkType, ObjectType
from src.schemas.ontology.inputs import CapabilityStatus
from src.schemas.ontology.publication import DatasetRead, PublicationBatch, PublicationExtract, PublicationQuery
from src.schemas.ontology.run import ObjectRead, RowsRead
from src.services.ontology.contract.view import ContractViewDep

router = APIRouter(prefix="/applications/{application_id}/ontology", tags=["applications"], dependencies=[Depends(reject_obsolete_scope)])


@router.get("/publications")
def list_application_datasets(view: ContractViewDep) -> list[DatasetRead]:
    return view.catalog()


@router.post("/publications/{pipeline}/query")
def query_application_dataset(pipeline: str, body: PublicationQuery, view: ContractViewDep) -> RowsRead:
    return view.query(pipeline, body)


@router.post("/publications/{pipeline}/batch")
def batch_application_dataset(pipeline: str, body: PublicationBatch, view: ContractViewDep) -> dict[str, RowsRead]:
    return view.batch(pipeline, body)


@router.post("/publications/{pipeline}/extract", response_class=Response, responses=EXTRACT_RESPONSES)
def extract_application_dataset(pipeline: str, body: PublicationExtract, view: ContractViewDep) -> Response:
    return arrow_response(*view.extract(pipeline, body))


@router.get("/object-types")
def list_application_object_types(view: ContractViewDep) -> dict[str, ObjectType]:
    return view.object_types()


@router.get("/link-types")
def list_application_link_types(view: ContractViewDep) -> list[LinkType]:
    return view.links


@router.get("/objects/{object_type}/{ref}")
def get_application_object(object_type: str, ref: str, view: ContractViewDep) -> ObjectRead:
    return view.get_object(object_type, ref)


@router.get("/objects/{object_type}/{ref}/relationships/{relationship}")
def get_application_relationship(object_type: str, ref: str, relationship: str, view: ContractViewDep) -> ObjectRead:
    return view.get_relationship(object_type, ref, relationship)


@router.get("/objects/{object_type}/{ref}/links/{role}")
def get_application_links(
    object_type: str, ref: str, role: str, view: ContractViewDep, limit: Limit = 50, cursor: str | None = None
) -> Page[ObjectRead]:
    return view.get_links(object_type, ref, role, limit, cursor)


@router.get("/inputs")
def list_application_inputs(view: ContractViewDep) -> list[CapabilityStatus]:
    return view.evaluation.capabilities


@router.get("/inputs/{alias}/objects/{ref}")
def get_input_object(alias: str, ref: str, view: ContractViewDep) -> ObjectRead:
    return view.get_input_object(alias, ref)


@router.get("/inputs/{alias}/links/{ref}")
def get_input_links(
    alias: str, ref: str, view: ContractViewDep, reverse: bool = False, limit: Limit = 50, cursor: str | None = None
) -> Page[ObjectRead]:
    return view.get_input_links(alias, ref, reverse, limit, cursor)
