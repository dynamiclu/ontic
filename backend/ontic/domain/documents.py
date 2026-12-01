"""文档（Document）与分块（Chunk）：模型 + CRUD。

- `documents.status` 生命周期：uploaded → parsing → chunking → extracting → review → ready / error。
- 原始文件落对象存储（`storage_key`），不落关系库；`document_chunks.content` 落库供召回/引用。
- 删除文档 → 行 + 对象一起清理（归档策略后续再加），其派生的审核事实在 R3 处理下线。
"""

from __future__ import annotations

import enum
import json
import uuid
from datetime import UTC, datetime

import aiosqlite
from pydantic import BaseModel

from ontic.chunking import Chunk, estimate_tokens


def new_id() -> str:
    return uuid.uuid4().hex


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _loads(text: str | None, default):
    if text is None:
        return default
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return default


class DocumentStatus(enum.StrEnum):
    uploaded = "uploaded"
    parsing = "parsing"
    chunking = "chunking"
    extracting = "extracting"
    review = "review"
    ready = "ready"
    error = "error"


class Document(BaseModel):
    id: str
    tenant_id: str
    title: str
    file_name: str
    file_type: str
    file_size: int = 0
    mime_type: str | None = None
    storage_key: str | None = None
    checksum: str | None = None
    status: DocumentStatus = DocumentStatus.uploaded
    version: int = 1
    app_id: str | None = None
    uploaded_by: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


async def create_document(
    conn: aiosqlite.Connection,
    *,
    tenant_id: str,
    title: str,
    file_name: str,
    file_type: str,
    file_size: int,
    mime_type: str | None,
    storage_key: str,
    checksum: str,
    uploaded_by: str | None = None,
    app_id: str | None = None,
) -> Document:
    doc = Document(
        id=new_id(),
        tenant_id=tenant_id,
        title=title,
        file_name=file_name,
        file_type=file_type,
        file_size=file_size,
        mime_type=mime_type,
        storage_key=storage_key,
        checksum=checksum,
        app_id=app_id,
        uploaded_by=uploaded_by,
        created_at=now_iso(),
        updated_at=now_iso(),
    )
    await conn.execute(
        """
        INSERT INTO documents (id, tenant_id, app_id, title, file_name, file_type,
                               file_size, mime_type, storage_key, checksum, status,
                               version, uploaded_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            doc.id, doc.tenant_id, doc.app_id, doc.title, doc.file_name, doc.file_type,
            doc.file_size, doc.mime_type, doc.storage_key, doc.checksum, doc.status.value,
            doc.version, doc.uploaded_by, doc.created_at, doc.updated_at,
        ),
    )
    await conn.commit()
    return doc


async def get_document(
    conn: aiosqlite.Connection, tenant_id: str, document_id: str
) -> Document | None:
    cursor = await conn.execute(
        "SELECT * FROM documents WHERE id = ? AND tenant_id = ?", (document_id, tenant_id)
    )
    r = await cursor.fetchone()
    return _row_to_document(r) if r is not None else None


async def list_documents(
    conn: aiosqlite.Connection, tenant_id: str,
    file_type: str | None = None, status: str | None = None,
) -> list[Document]:
    q = "SELECT * FROM documents WHERE tenant_id = ?"
    params: list = [tenant_id]
    if file_type:
        q += " AND file_type = ?"
        params.append(file_type)
    if status:
        q += " AND status = ?"
        params.append(status)
    q += " ORDER BY created_at DESC"
    rows = await conn.execute_fetchall(q, tuple(params))
    return [_row_to_document(r) for r in rows]


async def update_document_status(
    conn: aiosqlite.Connection, document_id: str, status: DocumentStatus
) -> None:
    await conn.execute(
        "UPDATE documents SET status = ?, updated_at = ? WHERE id = ?",
        (status.value, now_iso(), document_id),
    )
    await conn.commit()


async def delete_document(
    conn: aiosqlite.Connection, tenant_id: str, document_id: str
) -> Document | None:
    doc_row = await conn.execute(
        "SELECT * FROM documents WHERE id = ? AND tenant_id = ?", (document_id, tenant_id)
    )
    r = await doc_row.fetchone()
    if r is None:
        return None
    # 级联清理关联数据：分块 / 摄入任务 / ETL 映射 / 抽取批次与候选。
    await conn.execute("DELETE FROM document_chunks WHERE document_id = ?", (document_id,))
    await conn.execute("DELETE FROM ingestion_jobs WHERE document_id = ?", (document_id,))
    await conn.execute("DELETE FROM etl_mappings WHERE document_id = ?", (document_id,))
    await conn.execute(
        "DELETE FROM extraction_candidates WHERE batch_id IN "
        "(SELECT id FROM extraction_batches WHERE document_id = ?)",
        (document_id,),
    )
    await conn.execute("DELETE FROM extraction_batches WHERE document_id = ?", (document_id,))
    await conn.execute(
        "DELETE FROM documents WHERE id = ? AND tenant_id = ?", (document_id, tenant_id)
    )
    await conn.commit()
    return _row_to_document(r)


# --- 分块 ---


async def save_chunks(
    conn: aiosqlite.Connection, tenant_id: str, document_id: str, chunks: list[Chunk]
) -> None:
    await conn.execute("DELETE FROM document_chunks WHERE document_id = ?", (document_id,))
    for chunk in chunks:
        await conn.execute(
            """
            INSERT INTO document_chunks
                (id, document_id, tenant_id, chunk_index, content, start_offset,
                 end_offset, page_num, heading_path, token_count, parent_chunk_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                chunk.id, document_id, tenant_id, chunk.chunk_index, chunk.content,
                chunk.start_offset, chunk.end_offset, chunk.page,
                _dumps(chunk.heading_path), estimate_tokens(chunk.content),
                chunk.parent_chunk_id,
            ),
        )
    await conn.commit()


async def list_chunks(
    conn: aiosqlite.Connection, tenant_id: str, document_id: str
) -> list[dict]:
    rows = await conn.execute_fetchall(
        "SELECT * FROM document_chunks WHERE tenant_id = ? AND document_id = ? "
        "ORDER BY chunk_index",
        (tenant_id, document_id),
    )
    return [
        {
            "id": r["id"],
            "chunk_index": r["chunk_index"],
            "content": r["content"],
            "start_offset": r["start_offset"],
            "end_offset": r["end_offset"],
            "page_num": r["page_num"],
            "heading_path": _loads(r["heading_path"], []),
            "token_count": r["token_count"],
            "parent_chunk_id": r["parent_chunk_id"],
        }
        for r in rows
    ]


def _row_to_document(r: aiosqlite.Row) -> Document:
    return Document(
        id=r["id"],
        tenant_id=r["tenant_id"],
        app_id=r["app_id"],
        title=r["title"],
        file_name=r["file_name"],
        file_type=r["file_type"],
        file_size=r["file_size"],
        mime_type=r["mime_type"],
        storage_key=r["storage_key"],
        checksum=r["checksum"],
        status=r["status"],
        version=r["version"],
        uploaded_by=r["uploaded_by"],
        created_at=r["created_at"],
        updated_at=r["updated_at"],
    )
