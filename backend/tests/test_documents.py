"""文档库：上传 / 解析 / 分块 / 魔数校验 / 列表。"""

from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_upload_markdown_and_chunks(client):
    content = "# 概述\n\n这是一个段落，用来测试 Markdown 解析与分块。\n"
    r = await client.post(
        "/api/documents",
        files={"file": ("intro.md", content.encode("utf-8"), "text/markdown")},
        data={"title": "介绍"},
    )
    assert r.status_code == 201, r.text
    doc = r.json()["document"]
    assert doc["file_type"] == "md"
    assert doc["status"] == "ready"

    chunks = await client.get(f"/api/documents/{doc['id']}/chunks")
    assert chunks.status_code == 200
    body = chunks.json()["chunks"]
    assert len(body) >= 1
    assert body[0]["heading_path"] == ["概述"]


@pytest.mark.asyncio
async def test_upload_rejects_wrong_magic(client):
    r = await client.post(
        "/api/documents",
        files={"file": ("fake.pdf", b"this is not a pdf", "application/pdf")},
    )
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_upload_rejects_unknown_type(client):
    r = await client.post(
        "/api/documents",
        files={"file": ("virus.exe", b"MZ", "application/octet-stream")},
    )
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_list_documents(client):
    await client.post(
        "/api/documents",
        files={"file": ("a.txt", b"hello world", "text/plain")},
    )
    r = await client.get("/api/documents")
    assert r.status_code == 200
    assert len(r.json()["documents"]) == 1


@pytest.mark.asyncio
async def test_delete_document_cascades(client):
    upload = await client.post(
        "/api/documents",
        files={"file": ("a.txt", b"hello world", "text/plain")},
    )
    doc_id = upload.json()["document"]["id"]
    assert len((await client.get(f"/api/documents/{doc_id}/chunks")).json()["chunks"]) >= 1

    assert (await client.delete(f"/api/documents/{doc_id}")).status_code == 204
    assert (await client.get(f"/api/documents/{doc_id}")).status_code == 404
    # 关联的摄入任务也应被级联清理。
    assert (await client.get(f"/api/documents/{doc_id}/progress")).json()["job"] is None
