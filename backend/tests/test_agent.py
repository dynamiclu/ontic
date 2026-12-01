"""Agent 检索/接地/兜底的单元测试。"""

from __future__ import annotations

import pytest

from ontic import agent
from ontic.domain import entities as ent
from ontic.domain import ontology as onto


async def _setup(conn, tenant: str) -> None:
    await onto.create_term_type(conn, onto.TermType(tenant_id=tenant, value="Book"))
    await conn.execute(
        "UPDATE ontology_term_types SET status='confirmed' WHERE tenant_id=? AND value=?",
        (tenant, "Book"),
    )
    await conn.commit()


async def _seed_term(conn, tenant: str, node_key: str, standard_name: str) -> None:
    await ent.upsert_term(conn, ent.Term(
        tenant_id=tenant, node_key=node_key, standard_name=standard_name,
        term_type="Book",
    ))


@pytest.mark.asyncio
async def test_resolve_entities_skips_single_char_cjk(conn):
    tenant = "t-agent"
    await _setup(conn, tenant)
    await _seed_term(conn, tenant, "b1", "三体")
    await _seed_term(conn, tenant, "b2", "书")

    got = await agent.resolve_entities(conn, tenant, "这是一本书")
    names = [e["standard_name"] for e in got]
    # 多字实体「三体」不误命中；单字「书」应被跳过。
    assert "三体" not in names
    assert "书" not in names


@pytest.mark.asyncio
async def test_resolve_entities_matches_multi_char(conn):
    tenant = "t-agent2"
    await _setup(conn, tenant)
    await _seed_term(conn, tenant, "b1", "三体")

    got = await agent.resolve_entities(conn, tenant, "三体是谁写的")
    assert [e["standard_name"] for e in got] == ["三体"]


@pytest.mark.asyncio
async def test_deterministic_graph_answer_is_grounded():
    graph = {
        "names": {"book_000": "三体", "author_00": "刘慈欣"},
        "facts": [
            {
                "id": "a" * 32, "subject": "book_000",
                "predicate": "WRITTEN_BY", "object": "author_00",
            }
        ],
    }
    answer, cited = agent.deterministic_graph_answer(graph)
    assert "三体" in answer
    assert "刘慈欣" in answer
    assert cited == ["a" * 32]
