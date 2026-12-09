"""/api/knowledge/* and the ontology block of a dataset: business terms from the family's central memory.

Read-only towards the central memory; the only write here is Nightingale's own setting ``knowledge.ontology``.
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


@router.get("/knowledge/terms")
@api_errors
def terms(request: Request, dataset: Optional[str] = None, term: Optional[str] = None, limit: int = 50):
    return services(request).data_terms(dataset, term, max(1, min(limit, 200)))
