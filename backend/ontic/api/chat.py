"""应用对话 SSE 流式：意图 → 检索 → 确定性直答 / LLM 总结，事件流输出。

协议：intent / retrieval / answer_delta / answer_done / error。
确定性问题（命中实体）直接渲染；LLM 不可用但确定性能答则降级标记 degraded。
"""

from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ontic import agent, llm, rate_limit
from ontic.api.deps import CurrentAccount, DbConn, TenantId
from ontic.domain import apps as app_domain
from ontic.domain.apps import ChatMessage
from ontic.domain.audit import write_audit_log

router = APIRouter(tags=["chat"])


class ChatIn(BaseModel):
    message: str
    session_id: str | None = None


async def _stream_chat(
    conn, *, tenant_id: str, app_id: str, session_id: str,
    account_id: str | None, message: str, run_id: str,
):
    steps: list[dict] = []
    started = time.monotonic()

    # 先回 session_id，前端后续多轮带上它，维持同一会话。
    yield agent.event("session", {"session_id": session_id})

    # ① 意图识别：确定性（实体命中）优先，否则 LLM 兜底分类。
    intent = await agent.classify_intent(conn, tenant_id, message, llm.chat_completion)
    steps.append({"step": "intent", "intent": intent})
    yield agent.event("intent", {"intent": intent, "message": message})

    # ② 确定性直答：entity_lookup 且精确命中实体时，直接渲染，不调 LLM。
    if intent == "entity_lookup":
        answer, info = await agent.deterministic_answer(conn, tenant_id, message)
        if answer is not None:
            steps.append({"step": "deterministic_answer", "status": "done"})
            yield agent.event(
                "retrieval", {"entity": info.get("entity"), "citations": info.get("citations")}
            )
            yield agent.event("answer_delta", {"text": answer})
            yield agent.event(
                "answer_done", {"run_id": run_id, "citations": info.get("citations", [])}
            )
            await _record(
                conn, session_id, run_id, tenant_id, app_id, answer, steps, started,
                status="success",
            )
            return

    # ③ 按意图路由：闲聊/元问题直接 LLM；知识类先查本体图谱，再兜底文档。
    citations: list[dict] = []
    graph_context: dict | None = None
    if intent in ("chitchat", "meta_question"):
        messages = agent.direct_answer_messages(message)
        step_name = "llm_direct"
    else:
        graph = await agent.retrieve_graph_context(conn, tenant_id, message)
        if graph["facts"]:
            # 本体命中：基于实体/事实接地，带溯源引用。
            messages = agent.grounded_graph_messages(message, graph)
            citations = graph["citations"]
            graph_context = graph
            step_name = "llm_graph"
            steps.append({
                "step": "graph_retrieval", "status": "done",
                "entity_count": len(graph["entities"]), "fact_count": len(graph["facts"]),
            })
            yield agent.event("retrieval", {
                "source": "ontology",
                "entity_count": len(graph["entities"]),
                "fact_count": len(graph["facts"]),
            })
        else:
            # 无事实但解析到实体：实体本身也是知识，确定性回答，不说「未找到」。
            if graph["entities"]:
                answer = agent.format_entities_answer(graph)
                steps.append({
                    "step": "graph_entities", "status": "done",
                    "entity_count": len(graph["entities"]),
                })
                yield agent.event("retrieval", {
                    "source": "ontology",
                    "entity_count": len(graph["entities"]),
                    "fact_count": 0,
                })
                yield agent.event("answer_delta", {"text": answer})
                yield agent.event("answer_done", {"run_id": run_id, "citations": []})
                await _record(
                    conn, session_id, run_id, tenant_id, app_id, answer, steps, started,
                    status="success",
                )
                return

            # 实体与事实都未命中：退回文档分块 RAG。
            messages = await agent.grounded_summary_messages(conn, tenant_id, message)
            if messages is None:
                answer = "知识库中未找到相关内容。"
                steps.append({"step": "retrieval_empty", "status": "done"})
                yield agent.event("answer_delta", {"text": answer})
                yield agent.event("answer_done", {"run_id": run_id, "citations": []})
                await _record(
                    conn, session_id, run_id, tenant_id, app_id, answer, steps, started,
                    status="success",
                )
                return
            step_name = "llm_summary"
            yield agent.event("retrieval", {"source": "document_chunks"})

    # ④ 流式调用 LLM，逐段发 answer_delta。
    parts: list[str] = []
    try:
        async for delta in llm.chat_completion_stream(conn, messages):
            parts.append(delta)
            yield agent.event("answer_delta", {"text": delta})
    except RuntimeError as exc:
        # LLM 不可用：本体命中时用确定性模板兜底，不「仅报错」；其余仍降级报错。
        if step_name == "llm_graph" and graph_context is not None and graph_context["facts"]:
            answer, cited = agent.deterministic_graph_answer(graph_context)
            cited_set = set(cited)
            grounded_citations = [c for c in citations if c["fact_id"] in cited_set]
            steps.append({"step": "deterministic_fallback", "status": "done"})
            yield agent.event("answer_delta", {"text": answer})
            yield agent.event("answer_done", {
                "run_id": run_id,
                "citations": grounded_citations,
                "cited_count": len(cited),
                "grounded": True,
                "degraded": True,
            })
            await _record(
                conn, session_id, run_id, tenant_id, app_id, answer, steps, started,
                status="degraded", error=str(exc),
            )
            return
        steps.append({"step": step_name, "status": "error", "error": str(exc)})
        yield agent.event("error", {"code": "llm_unavailable", "message": str(exc)})
        yield agent.event("answer_done", {"run_id": run_id, "citations": []})
        await _record(
            conn, session_id, run_id, tenant_id, app_id, None, steps, started,
            status="degraded", error=str(exc),
        )
        return

    answer = "".join(parts)
    steps.append({"step": step_name, "status": "done"})

    # 引用对齐 + 第一层幻觉校验：只保留答案里真正标注、且确实在检索集内的来源事实。
    grounded_citations = citations
    grounded = True
    cited_ids: list[str] = []
    if step_name == "llm_graph" and graph_context is not None:
        cited_ids = agent.extract_cited_fact_ids(answer, graph_context["facts"])
        cited_set = set(cited_ids)
        grounded_citations = [c for c in citations if c["fact_id"] in cited_set]
        grounded = bool(cited_ids)

    yield agent.event("answer_done", {
        "run_id": run_id,
        "citations": grounded_citations,
        "cited_count": len(cited_ids),
        "grounded": grounded,
    })
    await _record(
        conn, session_id, run_id, tenant_id, app_id, answer, steps, started, status="success"
    )


async def _record(
    conn, session_id, run_id, tenant_id, app_id, answer, steps, started, *, status, error=None
):
    latency_ms = int((time.monotonic() - started) * 1000)
    await app_domain.finish_run(
        conn, run_id, output=answer, steps=steps, status=status, latency_ms=latency_ms, error=error
    )
    if answer:
        await app_domain.add_message(conn, ChatMessage(
            session_id=session_id, run_id=run_id, app_id=app_id, tenant_id=tenant_id,
            role="assistant", content=answer,
        ))


async def _prepare(
    conn, tenant_id, app_id, account_id, body: ChatIn
) -> tuple[str, str]:
    session_id = body.session_id
    if session_id is None:
        session = await app_domain.create_session(
            conn, app_id=app_id, tenant_id=tenant_id, account_id=account_id,
            title=body.message[:50] or None,
        )
        session_id = session.id
    await app_domain.add_message(conn, ChatMessage(
        session_id=session_id, app_id=app_id, tenant_id=tenant_id, role="user",
        content=body.message,
    ))
    run_id = await app_domain.create_run(
        conn, app_id=app_id, session_id=session_id, tenant_id=tenant_id,
        account_id=account_id, input={"message": body.message}, status="running",
    )
    return session_id, run_id


@router.post("/apps/{app_id}/chat")
async def chat(
    app_id: str, body: ChatIn, conn: DbConn, tenant_id: TenantId, account: CurrentAccount
):
    rate_limit.enforce(f"chat:{account.id}", limit=60, window_seconds=60, scope="对话")
    app = await app_domain.get_app(conn, tenant_id, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="应用不存在")
    session_id, run_id = await _prepare(conn, tenant_id, app_id, account.id, body)
    return StreamingResponse(
        _stream_chat(conn, tenant_id=tenant_id, app_id=app_id, session_id=session_id,
                     account_id=account.id, message=body.message, run_id=run_id),
        media_type="text/event-stream",
    )


@router.post("/s/{slug}/chat")
async def chat_share(slug: str, body: ChatIn, conn: DbConn):
    rate_limit.enforce(f"share:{slug}", limit=30, window_seconds=60, scope="分享对话")
    app = await app_domain.get_app_by_slug(conn, slug)
    if app is None:
        raise HTTPException(status_code=404, detail="分享链接不存在或已关闭")
    await write_audit_log(
        conn, action="share.chat", tenant_id=app.tenant_id,
        detail={"slug": slug, "message": body.message[:100]},
    )
    session_id, run_id = await _prepare(conn, app.tenant_id, app.id, None, body)
    return StreamingResponse(
        _stream_chat(conn, tenant_id=app.tenant_id, app_id=app.id, session_id=session_id,
                     account_id=None, message=body.message, run_id=run_id),
        media_type="text/event-stream",
    )
