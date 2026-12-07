"""Wysyłanie materiału porcjami z możliwością wznowienia (WF-05, WF-07).

Kolejność: ``POST /api/uploads`` (nazwa i rozmiar), potem ``PUT`` kolejnych porcji od
przesunięcia ``received`` (nagłówek ``Upload-Offset``), na końcu ``POST …/complete``, które
sprawdza plik. Po przerwaniu połączenia ``GET`` podaje, od którego bajtu wznowić.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import audit
from app.audit import Action
from app.config import get_settings
from app.db import get_db
from app.deps import client_ip, require_roles
from app.models import Role, Upload, User
from app.uploads import UploadError, UploadStore, get_upload_store

router = APIRouter(prefix="/api/uploads", tags=["uploads"])

DbSession = Annotated[Session, Depends(get_db)]
Uploader = Annotated[User, Depends(require_roles(Role.OPERATOR, Role.REDAKTOR))]


def _store(db: DbSession) -> UploadStore:
    return get_upload_store(db)


Store = Annotated[UploadStore, Depends(_store)]


class UploadCreate(BaseModel):
    filename: str = Field(min_length=1, max_length=1024)
    size: int


class UploadStatus(BaseModel):
    id: uuid.UUID
    filename: str
    size: int
    received: int
    complete: bool
    media: dict[str, Any] | None


def _status(upload: Upload) -> UploadStatus:
    return UploadStatus(
        id=upload.id,
        filename=upload.filename,
        size=upload.size_bytes,
        received=upload.received_bytes,
        complete=upload.media is not None,
        media=upload.media,
    )


def _http(error: UploadError) -> HTTPException:
    return HTTPException(error.status, error.message)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_upload(
    body: UploadCreate, request: Request, user: Uploader, store: Store, db: DbSession
) -> dict[str, Any]:
    try:
        upload = store.create(user, body.filename, body.size)
    except UploadError as error:
        raise _http(error) from None
    audit.record(
        db,
        Action.UPLOAD_CREATED,
        user_id=user.id,
        ip=client_ip(request),
        object_type="upload",
        object_id=upload.id,
        details={"size": body.size},
    )
    db.commit()
    return {
        "id": upload.id,
        "chunk_bytes": get_settings().upload_chunk_bytes,
        "received": upload.received_bytes,
    }


@router.get("/{upload_id}")
def read_upload(upload_id: uuid.UUID, user: Uploader, store: Store) -> UploadStatus:
    try:
        return _status(store.get(upload_id, user))
    except UploadError as error:
        raise _http(error) from None


@router.put("/{upload_id}")
async def put_chunk(
    upload_id: uuid.UUID,
    request: Request,
    user: Uploader,
    store: Store,
    upload_offset: Annotated[int, Header(ge=0)],
) -> dict[str, int]:
    limit = get_settings().upload_chunk_bytes
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Porcja jest za duża")
    body = bytearray()
    async for part in request.stream():
        body.extend(part)
        if len(body) > limit:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Porcja jest za duża")
    try:
        upload = await run_in_threadpool(store.append, upload_id, user, upload_offset, bytes(body))
    except UploadError as error:
        raise _http(error) from None
    return {"received": upload.received_bytes}


@router.post("/{upload_id}/complete")
def complete_upload(
    upload_id: uuid.UUID, request: Request, user: Uploader, store: Store
) -> dict[str, Any]:
    try:
        info = store.complete(upload_id, user, ip=client_ip(request))
    except UploadError as error:
        raise _http(error) from None
    return {"media": info.to_json()}


@router.delete("/{upload_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_upload(upload_id: uuid.UUID, request: Request, user: Uploader, store: Store) -> Response:
    try:
        store.discard(
            store.get(upload_id, user, lock=True),
            reason="user",
            user_id=user.id,
            ip=client_ip(request),
        )
    except UploadError as error:
        raise _http(error) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)
