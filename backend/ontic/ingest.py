"""文档摄入编排：解析 → 分块 → 状态流转。

R1 同步执行（dev 足够快、可测试）；R6 再接队列/后台。job 进度写 ingestion_jobs.steps。
"""

from __future__ import annotations

import aiosqlite

from ontic.chunking import chunk_sections
from ontic.domain import ingestion as jobs
from ontic.domain.documents import (
    DocumentStatus,
    get_document,
    save_chunks,
    update_document_status,
)
from ontic.parsing import ParseError, parse_sections
from ontic.storage import get_storage

# 表格类文档走确定性 ETL、RDF 文档走 OWL 互操作（都读原始文件），不做文本分块。
_NON_CHUNKED_FORMATS = {"csv", "xlsx", "owl", "ttl", "rdf"}


async def process_document(conn: aiosqlite.Connection, job_id: str) -> None:
    """解析 + 分块一个文档，把状态与 job 步骤一并推进。"""
    job = await jobs.get_job(conn, job_id)
    if job is None:
        return
    doc = await get_document(conn, job.tenant_id, job.document_id)
    if doc is None:
        await jobs.finish_job(conn, job_id, status=jobs.JobStatus.error, error="文档不存在")
        return

    await jobs.start_job(conn, job_id)

    # 表格类文档：分块不适用，直接 ready（ETL 会读原始文件）。
    if doc.file_type in _NON_CHUNKED_FORMATS:
        await jobs.append_step(conn, job_id, {"step": "non_chunked", "status": "done"})
        await update_document_status(conn, doc.id, DocumentStatus.ready)
        await jobs.finish_job(conn, job_id, status=jobs.JobStatus.success)
        return

    await update_document_status(conn, doc.id, DocumentStatus.parsing)
    await jobs.append_step(conn, job_id, {"step": "parsing", "status": "running"})

    try:
        storage = get_storage()
        data = await storage.read(doc.storage_key)
        sections = parse_sections(data, doc.file_type)
    except ParseError as exc:
        await update_document_status(conn, doc.id, DocumentStatus.error)
        await jobs.finish_job(conn, job_id, status=jobs.JobStatus.error, error=str(exc))
        return

    await jobs.append_step(
        conn, job_id, {"step": "parsing", "status": "done", "sections": len(sections)}
    )
    await update_document_status(conn, doc.id, DocumentStatus.chunking)

    chunks = chunk_sections(sections)
    await save_chunks(conn, doc.tenant_id, doc.id, chunks)

    await jobs.append_step(
        conn, job_id, {"step": "chunking", "status": "done", "chunks": len(chunks)}
    )
    await update_document_status(conn, doc.id, DocumentStatus.ready)
    await jobs.finish_job(conn, job_id, status=jobs.JobStatus.success)
