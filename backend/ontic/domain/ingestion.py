"""摄入任务（IngestionJob）：记录解析/分块/抽取每步进度。

后台执行（R1 内置 asyncio），进度写 `steps` JSON；失败可重试，错误写入 job。
"""

from __future__ import annotations

import enum
import json
import uuid
from datetime import UTC, datetime

import aiosqlite
from pydantic import BaseModel, Field


def new_id() -> str:
    return uuid.uuid4().hex


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


class JobStatus(enum.StrEnum):
    pending = "pending"
    running = "running"
    success = "success"
    error = "error"


class IngestionJob(BaseModel):
    id: str = Field(default_factory=new_id)
    tenant_id: str
    document_id: str
    type: str  # etl / extraction
    steps: list[dict] = Field(default_factory=list)
    status: JobStatus = JobStatus.pending
    error: str | None = None
    started_at: str | None = None
    finished_at: str | None = None


async def create_job(
    conn: aiosqlite.Connection, *, tenant_id: str, document_id: str, type: str
) -> IngestionJob:
    job = IngestionJob(tenant_id=tenant_id, document_id=document_id, type=type)
    await conn.execute(
        """
        INSERT INTO ingestion_jobs (id, tenant_id, document_id, type, steps, status,
                                    error, started_at, finished_at)
        VALUES (?, ?, ?, ?, '[]', 'pending', NULL, NULL, NULL)
        """,
        (job.id, job.tenant_id, job.document_id, job.type),
    )
    await conn.commit()
    return job


async def start_job(conn: aiosqlite.Connection, job_id: str) -> None:
    await conn.execute(
        "UPDATE ingestion_jobs SET status = 'running', started_at = ? WHERE id = ?",
        (now_iso(), job_id),
    )
    await conn.commit()


async def append_step(conn: aiosqlite.Connection, job_id: str, step: dict) -> None:
    job = await get_job(conn, job_id)
    if job is None:
        return
    steps = job.steps + [step]
    await conn.execute(
        "UPDATE ingestion_jobs SET steps = ? WHERE id = ?",
        (json.dumps(steps, ensure_ascii=False), job_id),
    )
    await conn.commit()


async def finish_job(
    conn: aiosqlite.Connection, job_id: str, *, status: JobStatus, error: str | None = None
) -> None:
    await conn.execute(
        "UPDATE ingestion_jobs SET status = ?, error = ?, finished_at = ? WHERE id = ?",
        (status.value, error, now_iso(), job_id),
    )
    await conn.commit()


async def get_job(conn: aiosqlite.Connection, job_id: str) -> IngestionJob | None:
    cursor = await conn.execute("SELECT * FROM ingestion_jobs WHERE id = ?", (job_id,))
    r = await cursor.fetchone()
    return _row_to_job(r) if r is not None else None


async def list_jobs(
    conn: aiosqlite.Connection, tenant_id: str, document_id: str | None = None
) -> list[IngestionJob]:
    if document_id:
        rows = await conn.execute_fetchall(
            "SELECT * FROM ingestion_jobs WHERE tenant_id = ? AND document_id = ? "
            "ORDER BY started_at DESC",
            (tenant_id, document_id),
        )
    else:
        rows = await conn.execute_fetchall(
            "SELECT * FROM ingestion_jobs WHERE tenant_id = ? ORDER BY started_at DESC",
            (tenant_id,),
        )
    return [_row_to_job(r) for r in rows]


def _row_to_job(r: aiosqlite.Row) -> IngestionJob:
    return IngestionJob(
        id=r["id"],
        tenant_id=r["tenant_id"],
        document_id=r["document_id"],
        type=r["type"],
        steps=json.loads(r["steps"] or "[]"),
        status=r["status"],
        error=r["error"],
        started_at=r["started_at"],
        finished_at=r["finished_at"],
    )
