from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.exceptions import already_exists
from app.models import Source
from app.schemas import SourceCreate, SourceResponse

router = APIRouter(tags=["sources"])


@router.post("/sources", response_model=SourceResponse, status_code=201)
def create_source(payload: SourceCreate, db: Session = Depends(get_db)) -> Source:
    existing = db.query(Source).filter(Source.name == payload.name).first()
    if existing:
        raise already_exists("source", payload.name)
    source = Source(name=payload.name)
    db.add(source)
    db.commit()
    db.refresh(source)
    return source
