"""Document access endpoints (source PDFs by content hash)."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...api.deps import get_session
from ...db.models import Document

router = APIRouter(tags=["documents"])

_SHA256_RE = re.compile(r"^[a-f0-9]{64}$")


def _validate_sha(sha256: str) -> str:
    if not _SHA256_RE.fullmatch(sha256):
        raise HTTPException(status_code=400, detail="invalid document hash")
    return sha256


@router.get("/documents/{sha256}.pdf", response_class=FileResponse)
async def get_document(
    sha256: str,
    session: AsyncSession = Depends(get_session),
) -> FileResponse:
    sha256 = _validate_sha(sha256)
    document = (
        await session.execute(select(Document).where(Document.sha256 == sha256))
    ).scalar_one_or_none()
    if document is None:
        raise HTTPException(status_code=404, detail="document not found")
    return FileResponse(
        document.path,
        media_type="application/pdf",
        filename=f"{sha256[:12]}.pdf",
    )


@router.get("/documents/{sha256}")
async def get_document_meta(
    sha256: str,
    session: AsyncSession = Depends(get_session),
) -> dict:
    sha256 = _validate_sha(sha256)
    document = (
        await session.execute(select(Document).where(Document.sha256 == sha256))
    ).scalar_one_or_none()
    if document is None:
        raise HTTPException(status_code=404, detail="document not found")
    return {
        "sha256": document.sha256,
        "size_bytes": document.size_bytes,
        "mime_type": document.mime_type,
        "pages": document.pages,
        "first_seen_at": document.first_seen_at.isoformat() if document.first_seen_at else None,
        "pdf_url": f"/api/v1/documents/{sha256}.pdf",
    }
