"""The organization's do-not-call list: numbers campaigns and outbound calls skip."""

import csv
import io
from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from api.db import db_client
from api.db.models import UserModel
from api.services.auth.depends import get_user_with_selected_organization
from api.services.compliance import add_to_do_not_call, normalize_phone_number

router = APIRouter(prefix="/organizations/do-not-call", tags=["do-not-call"])

MAX_NUMBERS_PER_REQUEST = 1000
MAX_IMPORT_BYTES = 5 * 1024 * 1024
MAX_IMPORT_ROWS = 100_000


class DoNotCallEntry(BaseModel):
    id: int
    phone_number: str
    source: str
    note: str | None = None
    workflow_run_id: int | None = None
    created_at: datetime | None = None


class DoNotCallListResponse(BaseModel):
    items: list[DoNotCallEntry]
    total: int


class AddDoNotCallRequest(BaseModel):
    phone_numbers: list[str] = Field(min_length=1, max_length=MAX_NUMBERS_PER_REQUEST)
    note: str | None = Field(default=None, max_length=500)


class AddDoNotCallResponse(BaseModel):
    added: int
    invalid: list[str]


@router.get("", response_model=DoNotCallListResponse)
async def list_do_not_call(
    search: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: UserModel = Depends(get_user_with_selected_organization),
):
    digits = "".join(c for c in (search or "") if c.isdigit()) or None
    items, total = await db_client.list_do_not_call_numbers(
        user.selected_organization_id, search=digits, limit=limit, offset=offset
    )
    return DoNotCallListResponse(
        items=[
            DoNotCallEntry(
                id=i.id,
                phone_number=i.phone_number,
                source=i.source,
                note=i.note,
                workflow_run_id=i.workflow_run_id,
                created_at=i.created_at,
            )
            for i in items
        ],
        total=total,
    )


@router.post("", response_model=AddDoNotCallResponse)
async def add_do_not_call(
    request: AddDoNotCallRequest,
    user: UserModel = Depends(get_user_with_selected_organization),
):
    added, invalid = await add_to_do_not_call(
        user.selected_organization_id,
        request.phone_numbers,
        source="manual",
        note=request.note,
    )
    return AddDoNotCallResponse(added=added, invalid=invalid[:100])


def _numbers_from_csv(content: str) -> list[str]:
    """Numbers from a "phone_number" column, or from the first column when
    there is no such header."""
    rows = list(csv.reader(io.StringIO(content)))
    if not rows:
        return []
    header = [cell.strip().lower() for cell in rows[0]]
    if "phone_number" in header:
        column = header.index("phone_number")
        body = rows[1:]
    else:
        column = 0
        # A first row that isn't a number is a header of some other name.
        body = (
            rows if normalize_phone_number(rows[0][0] if rows[0] else "") else rows[1:]
        )
    return [
        row[column].strip() for row in body if len(row) > column and row[column].strip()
    ]


@router.post("/import", response_model=AddDoNotCallResponse)
async def import_do_not_call(
    file: UploadFile = File(...),
    user: UserModel = Depends(get_user_with_selected_organization),
):
    raw = await file.read(MAX_IMPORT_BYTES + 1)
    if len(raw) > MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="The file is larger than 5 MB.")
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="Upload a UTF-8 CSV file.")
    numbers = _numbers_from_csv(content)
    if not numbers:
        raise HTTPException(
            status_code=400, detail="No phone numbers found in the file."
        )
    if len(numbers) > MAX_IMPORT_ROWS:
        raise HTTPException(
            status_code=400,
            detail=f"Import at most {MAX_IMPORT_ROWS} numbers at a time.",
        )

    added_total = 0
    invalid: list[str] = []
    for start in range(0, len(numbers), MAX_NUMBERS_PER_REQUEST):
        added, bad = await add_to_do_not_call(
            user.selected_organization_id,
            numbers[start : start + MAX_NUMBERS_PER_REQUEST],
            source="import",
            note=file.filename,
        )
        added_total += added
        invalid.extend(bad)
    return AddDoNotCallResponse(added=added_total, invalid=invalid[:100])


@router.delete("/{entry_id}", status_code=204)
async def delete_do_not_call(
    entry_id: int,
    user: UserModel = Depends(get_user_with_selected_organization),
):
    if not await db_client.delete_do_not_call_number(
        user.selected_organization_id, entry_id
    ):
        raise HTTPException(status_code=404, detail="Number not found")
