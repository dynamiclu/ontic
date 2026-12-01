"""应用对话：确定性直答 + SSE 事件流 + 运行日志。"""

from __future__ import annotations

import pytest


async def _setup(client):
    await client.post("/api/ontology/term-types", json={"value": "Person"})
    await client.post("/api/ontology/confirm")
    await client.post(
        "/api/terms", json={"standard_name": "Alice", "term_type": "Person"}
    )


@pytest.mark.asyncio
async def test_chat_deterministic_entity_lookup(client):
    await _setup(client)
    app = await client.post("/api/apps", json={"name": "助手"})
    app_id = app.json()["app"]["id"]

    r = await client.post(
        f"/api/apps/{app_id}/chat", json={"message": "Alice"}
    )
    assert r.status_code == 200
    assert "event: intent" in r.text
    assert "event: answer_done" in r.text
    assert "Alice" in r.text

    # 会话与消息已落库。
    sessions = await client.get(f"/api/apps/{app_id}/sessions")
    assert len(sessions.json()["sessions"]) == 1
    messages = await client.get(
        f"/api/sessions/{sessions.json()['sessions'][0]['id']}/messages"
    )
    roles = [m["role"] for m in messages.json()["messages"]]
    assert "user" in roles and "assistant" in roles


@pytest.mark.asyncio
async def test_chat_unknown_entity_degrades_without_llm(client, monkeypatch):
    import ontic.llm as llm_mod

    await _setup(client)
    await client.post(
        "/api/documents",
        files={"file": ("note.md", "# 笔记\n\n这是一段笔记内容\n".encode(), "text/markdown")},
    )
    app = await client.post("/api/apps", json={"name": "助手"})
    app_id = app.json()["app"]["id"]

    async def unavailable(conn, messages, **kwargs):
        raise RuntimeError("LLM 未配置")

    async def unavailable_stream(conn, messages, **kwargs):
        raise RuntimeError("LLM 未配置")
        yield  # 使其成为 async generator

    monkeypatch.setattr(llm_mod, "chat_completion", unavailable)
    monkeypatch.setattr(llm_mod, "chat_completion_stream", unavailable_stream)

    # 未命中实体、LLM 不可用 → 明确降级错误，不编造。
    r = await client.post(
        f"/api/apps/{app_id}/chat", json={"message": "这个文档讲了什么"}
    )
    assert r.status_code == 200
    assert "event: error" in r.text


@pytest.mark.asyncio
async def test_chat_entity_question_grounds_even_without_llm(client, monkeypatch):
    """LLM 宕机但问题命中已知实体：仍应走本体图谱检索，而不是被误分类为闲聊。"""
    import ontic.llm as llm_mod

    await _setup_graph(client)
    app = await client.post("/api/apps", json={"name": "助手"})
    app_id = app.json()["app"]["id"]

    async def unavailable(conn, messages, **kwargs):
        raise RuntimeError("LLM 未配置")

    async def unavailable_stream(conn, messages, **kwargs):
        raise RuntimeError("LLM 未配置")
        yield

    monkeypatch.setattr(llm_mod, "chat_completion", unavailable)
    monkeypatch.setattr(llm_mod, "chat_completion_stream", unavailable_stream)

    r = await client.post(
        f"/api/apps/{app_id}/chat", json={"message": "Alice 认识谁"}
    )
    assert r.status_code == 200
    # 关键：命中实体 → 走 ontology 检索，并且 LLM 不可用时用确定性模板兜底（不再只报错）。
    assert '"source": "ontology"' in r.text
    assert '"grounded": true' in r.text
    assert '"degraded": true' in r.text
    assert "Alice" in r.text
    assert "event: error" not in r.text


@pytest.mark.asyncio
async def test_chat_calls_llm_for_non_entity(client, monkeypatch):
    import ontic.llm as llm_mod

    await _setup(client)
    await client.post(
        "/api/documents",
        files={"file": ("note.md", "# 笔记\n\n这是一段笔记内容\n".encode(), "text/markdown")},
    )
    app = await client.post("/api/apps", json={"name": "助手"})
    app_id = app.json()["app"]["id"]

    calls: list[str] = []

    async def fake_classify(conn, messages, **kwargs):
        calls.append("classify")
        return "chitchat"

    async def fake_stream(conn, messages, **kwargs):
        calls.append("stream")
        yield "这是模拟"
        yield "大模型的回答"

    monkeypatch.setattr(llm_mod, "chat_completion", fake_classify)
    monkeypatch.setattr(llm_mod, "chat_completion_stream", fake_stream)

    r = await client.post(
        f"/api/apps/{app_id}/chat", json={"message": "这个文档讲了什么"}
    )
    assert r.status_code == 200
    assert "event: intent" in r.text
    assert "event: answer_delta" in r.text
    assert "这是模拟" in r.text
    assert "大模型的回答" in r.text
    assert "event: answer_done" in r.text
    assert len(calls) >= 2  # 意图分类 + 流式回答都调用了 LLM


async def _setup_graph(client):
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
    await client.post("/api/terms", json={"standard_name": "Alice", "term_type": "Person"})
    await client.post("/api/terms", json={"standard_name": "Bob", "term_type": "Person"})
    await client.post(
        "/api/facts", json={"subject": "Alice", "predicate": "KNOWS", "object": "Bob"}
    )


@pytest.mark.asyncio
async def test_chat_grounded_in_ontology(client, monkeypatch):
    import ontic.llm as llm_mod

    await _setup_graph(client)
    app = await client.post("/api/apps", json={"name": "助手"})
    app_id = app.json()["app"]["id"]

    # 拿到事实 id，模拟「带引用的接地回答」，验证引用对齐。
    facts = (await client.get("/api/facts")).json()["facts"]
    fact_id = facts[0]["id"]

    async def fake_classify(conn, messages, **kwargs):
        return "relation_query"

    async def fake_stream(conn, messages, **kwargs):
        yield f"Alice 认识 Bob [{fact_id}]"

    monkeypatch.setattr(llm_mod, "chat_completion", fake_classify)
    monkeypatch.setattr(llm_mod, "chat_completion_stream", fake_stream)

    r = await client.post(
        f"/api/apps/{app_id}/chat", json={"message": "Alice 认识谁"}
    )
    assert r.status_code == 200
    # 命中本体：retrieval 来源为 ontology，且 answer_done 只回传被真正引用的那一条事实。
    assert "ontology" in r.text
    assert fact_id in r.text
    assert '"grounded": true' in r.text
    assert "Alice 认识 Bob" in r.text


@pytest.mark.asyncio
async def test_chat_drops_fabricated_citation(client, monkeypatch):
    """幻觉校验：LLM 自造一个不在检索集内的事实编号 → 应被丢弃，标记为未接地。"""
    import ontic.llm as llm_mod

    await _setup_graph(client)
    app = await client.post("/api/apps", json={"name": "助手"})
    app_id = app.json()["app"]["id"]

    async def fake_classify(conn, messages, **kwargs):
        return "relation_query"

    async def fake_stream(conn, messages, **kwargs):
        yield "Alice 认识 Bob [" + "f" * 32 + "]"

    monkeypatch.setattr(llm_mod, "chat_completion", fake_classify)
    monkeypatch.setattr(llm_mod, "chat_completion_stream", fake_stream)

    r = await client.post(f"/api/apps/{app_id}/chat", json={"message": "Alice 认识谁"})
    assert r.status_code == 200
    assert '"grounded": false' in r.text
    assert '"citations": []' in r.text


@pytest.mark.asyncio
async def test_chat_entity_without_facts(client, monkeypatch):
    import ontic.llm as llm_mod

    await client.post("/api/ontology/term-types", json={"value": "作家"})
    await client.post("/api/ontology/confirm")
    await client.post("/api/terms", json={"standard_name": "莫言", "term_type": "作家"})
    app = await client.post("/api/apps", json={"name": "助手"})
    app_id = app.json()["app"]["id"]

    async def fake_classify(conn, messages, **kwargs):
        return "fact_query"

    async def fake_stream(conn, messages, **kwargs):
        yield "不应走到这里"

    monkeypatch.setattr(llm_mod, "chat_completion", fake_classify)
    monkeypatch.setattr(llm_mod, "chat_completion_stream", fake_stream)

    r = await client.post(
        f"/api/apps/{app_id}/chat", json={"message": "莫言写了什么"}
    )
    assert r.status_code == 200
    # 实体存在但无事实：应确定性列出实体，而不是说「未找到」。
    assert "莫言" in r.text
    assert "找到以下实体" in r.text
    assert "知识库中未找到" not in r.text


@pytest.mark.asyncio
async def test_chat_reuses_session(client):
    await _setup(client)
    app = await client.post("/api/apps", json={"name": "助手"})
    app_id = app.json()["app"]["id"]

    # 第一问：新会话，SSE 里带出 session_id。
    r1 = await client.post(f"/api/apps/{app_id}/chat", json={"message": "Alice"})
    assert "event: session" in r1.text
    sessions = (await client.get(f"/api/apps/{app_id}/sessions")).json()["sessions"]
    assert len(sessions) == 1
    session_id = sessions[0]["id"]

    # 第二问：带上 session_id，应复用同一会话，不再新建。
    r2 = await client.post(
        f"/api/apps/{app_id}/chat",
        json={"message": "Alice", "session_id": session_id},
    )
    assert r2.status_code == 200
    sessions_after = (await client.get(f"/api/apps/{app_id}/sessions")).json()["sessions"]
    assert len(sessions_after) == 1

    msgs = (await client.get(f"/api/sessions/{session_id}/messages")).json()["messages"]
    assert len(msgs) == 4  # 2 轮 = 2 user + 2 assistant
