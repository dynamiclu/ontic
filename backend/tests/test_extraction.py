"""LLM 抽取 + 审核：候选生成（fake extractor）→ 通过写图带溯源。"""

from __future__ import annotations

import pytest

from ontic.domain import extraction as ext


async def _fake_extractor(chunks, ontology_context):
    return [
        {"kind": "entity", "subject_name": "Alice", "term_type": "Person", "source_text": "Alice"},
        {"kind": "entity", "subject_name": "Bob", "term_type": "Person", "source_text": "Bob"},
        {
            "kind": "relation", "subject_name": "Alice", "term_type": "Person",
            "relation_type": "KNOWS", "object_name": "Bob", "source_text": "Alice 认识 Bob",
        },
    ]


async def _setup(client):
    await client.post("/api/ontology/term-types", json={"value": "Person"})
    await client.post("/api/ontology/relation-types", json={"relation_type": "KNOWS"})
    await client.post(
        "/api/ontology/constraints",
        json={
            "subject_term_type": "Person",
            "relation_type": "KNOWS",
            "object_term_type": "Person",
        },
    )
    await client.post("/api/ontology/confirm")


@pytest.mark.asyncio
async def test_extract_and_approve(client, conn):
    await _setup(client)
    upload = await client.post(
        "/api/documents",
        files={"file": ("people.md", "# 人物\n\nAlice 认识 Bob\n".encode(), "text/markdown")},
    )
    doc_id = upload.json()["document"]["id"]

    batch_id, count = await ext.run_extraction(conn, "tenant-a", doc_id, _fake_extractor)
    assert count == 3

    candidates = await ext.list_candidates(conn, "tenant-a")
    assert len(candidates) == 3
    assert all(c.evidence_tier == "located" for c in candidates)  # tier 由确定性代码算

    # 先通过两个实体候选，再通过关系候选。
    for c in candidates:
        if c.kind.value == "entity":
            await ext.approve(conn, "tenant-a", c.id, "reviewer-1")

    relation = [
        c for c in await ext.list_candidates(conn, "tenant-a") if c.kind.value == "relation"
    ]
    await ext.approve(conn, "tenant-a", relation[0].id, "reviewer-1")

    facts = await client.get("/api/facts")
    predicates = [f["predicate"] for f in facts.json()["facts"]]
    assert "KNOWS" in predicates

    prov = await client.get("/api/provenance")
    kinds = [p["kind"] for p in prov.json()["provenance"]]
    assert "extraction" in kinds


@pytest.mark.asyncio
async def test_relation_approve_requires_existing_object(client, conn):
    await _setup(client)
    upload = await client.post(
        "/api/documents",
        files={"file": ("people.md", "# 人物\n\nAlice 认识 Bob\n".encode(), "text/markdown")},
    )
    doc_id = upload.json()["document"]["id"]
    await ext.run_extraction(conn, "tenant-a", doc_id, _fake_extractor)

    relation = [
        c for c in await ext.list_candidates(conn, "tenant-a") if c.kind.value == "relation"
    ]
    with pytest.raises(ValueError):
        # 客体 Bob 尚未创建，关系审核应失败，不静默。
        await ext.approve(conn, "tenant-a", relation[0].id, "reviewer-1")
