"""/api/knowledge/* and dataset integration with the family's central memory.

Read business terms, export the local schema catalog, or explicitly publish a dataset card.
"""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Request
from pydantic import BaseModel

from .deps import api_errors, services

router = APIRouter(prefix="/api")


class OntologySetting(BaseModel):
    ontology: Literal["off", "suggest"]


@router.get("/knowledge/settings")
@api_errors
def get_settings(request: Request):
    return {"ontology": services(request).ontology.setting()}


@router.put("/knowledge/settings")
@api_errors
def put_settings(request: Request, body: OntologySetting):
    hints = services(request).ontology
    setting = hints.set_setting(body.ontology)
    hints.forget()
    return {"ontology": setting}


@router.get("/datasets/{name}/ontology")
@api_errors
def dataset_ontology(request: Request, name: str, version: Optional[int] = None):
    return services(request).ontology_for(name, version)


@router.post("/datasets/{name}/memory")
@api_errors
def dataset_memory(request: Request, name: str, version: Optional[int] = None):
    return services(request).publish_dataset(name, version)


@router.get("/knowledge/catalog")
@api_errors
def catalog(request: Request):
    """The datasets as a catalog source for the central memory (schema only); writes nothing."""
    return services(request).knowledge_catalog(export=False)


@router.post("/knowledge/catalog/export")
@api_errors
def catalog_export(request: Request):
    """(Re)write the schema-only SQLite file and its declaration under <data-dir>/knowledge/."""
    return services(request).knowledge_catalog(export=True)


@router.get("/knowledge/terms")
@api_errors
def terms(request: Request, dataset: Optional[str] = None, term: Optional[str] = None, limit: int = 50):
    return services(request).data_terms(dataset, term, max(1, min(limit, 200)))
