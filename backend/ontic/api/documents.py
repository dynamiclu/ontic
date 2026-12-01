"""文档 API：上传 / 列表 / 详情 / 删除 / 重解析 / 分块 / 进度。

上传即同步完成解析+分块（R1 dev 同步执行），原始文件落对象存储，sha256 去重。
"""

from __future__ import annotations

import hashlib
import os
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status

from ontic.api.deps import CurrentAccount, DbConn, TenantId
from ontic.domain import documents as docs
from ontic.domain import ingestion as jobs
from ontic.ingest import process_document
from ontic.storage import get_storage

router = APIRouter(prefix="/documents", tags=["documents"])

_ALLOWED_TYPES = {"pdf", "docx", "xlsx", "md", "csv", "txt", "html", "owl", "ttl", "rdf"}


def _file_type_from_name(filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in _ALLOWED_TYPES:
        raise HTTPException(status_code=400, detail=f"不支持的文件类型: .{ext}")
    return ext


def _check_magic(data: bytes, file_type: str) -> None:
    """魔数校验：声明类型与实际字节不一致即拒绝（防伪造上传）。"""
    if file_type == "pdf" and not data.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="文件内容不是 PDF")
    if file_type in ("docx", "xlsx") and not data.startswith(b"PK"):
        raise HTTPException(status_code=400, detail="文件内容不是 Office 文档")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_document(
    conn: DbConn,
    tenant_id: TenantId,
    account: CurrentAccount,
    file: Annotated[UploadFile, File()],
    title: Annotated[str, Form()] = "",
    app_id: Annotated[str | None, Form()] = None,
):
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="空文件")
    file_type = _file_type_from_name(file.filename or "")
    _check_magic(data, file_type)
    checksum = _sha256(data)

    doc = await docs.create_document(
        conn,
        tenant_id=tenant_id,
        title=title or os.path.splitext(file.filename or "")[0],
        file_name=file.filename or "",
        file_type=file_type,
        file_size=len(data),
        mime_type=file.content_type,
        storage_key=f"{tenant_id}/{checksum}/{file.filename}",
        checksum=checksum,
        uploaded_by=account.id,
        app_id=app_id,
    )
    storage = get_storage()
    if not await storage.exists(doc.storage_key):
        await storage.save(doc.storage_key, data)

    job = await jobs.create_job(conn, tenant_id=tenant_id, document_id=doc.id, type="parse")
    await process_document(conn, job.id)
    fresh = await docs.get_document(conn, tenant_id, doc.id)
    return {"document": fresh.model_dump() if fresh else doc.model_dump(), "job_id": job.id}


@router.get("")
async def list_documents(
    conn: DbConn, tenant_id: TenantId, file_type: str | None = None, status: str | None = None
):
    items = await docs.list_documents(conn, tenant_id, file_type=file_type, status=status)
    return {"documents": [d.model_dump() for d in items]}


@router.get("/{document_id}")
async def get_document(document_id: str, conn: DbConn, tenant_id: TenantId):
    doc = await docs.get_document(conn, tenant_id, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    return {"document": doc.model_dump()}


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(document_id: str, conn: DbConn, tenant_id: TenantId):
    doc = await docs.delete_document(conn, tenant_id, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    if doc.storage_key:
        try:
            await get_storage().delete(doc.storage_key)
        except FileNotFoundError:
            pass


@router.post("/{document_id}/reparse")
async def reparse_document(document_id: str, conn: DbConn, tenant_id: TenantId):
    doc = await docs.get_document(conn, tenant_id, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    job = await jobs.create_job(conn, tenant_id=tenant_id, document_id=doc.id, type="parse")
    await process_document(conn, job.id)
    return {"job_id": job.id, "status": "success"}


@router.get("/{document_id}/chunks")
async def list_chunks(document_id: str, conn: DbConn, tenant_id: TenantId):
    return {"chunks": await docs.list_chunks(conn, tenant_id, document_id)}


@router.post("/{document_id}/extract")
async def extract_document(document_id: str, conn: DbConn, tenant_id: TenantId):
    from ontic import llm
    from ontic.domain.extraction import run_extraction

    try:
        batch_id, count = await run_extraction(
            conn, tenant_id, document_id, llm.extract_candidates
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"batch_id": batch_id, "candidates": count}


@router.get("/{document_id}/progress")
async def progress(document_id: str, conn: DbConn, tenant_id: TenantId):
    job_list = await jobs.list_jobs(conn, tenant_id, document_id=document_id)
    latest = job_list[0] if job_list else None
    return {"job": latest.model_dump() if latest else None}
