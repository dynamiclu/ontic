"""Agent loop：意图识别 → 路由 → 确定性直答 / LLM 总结，产出 SSE 事件流。

确定性优先：命中已知实体/事实直接渲染，不调 LLM；未命中才走 LLM 意图分类 + 总结（带引用）。
每步结果由调用方写 agent_runs.steps；本模块只负责产出事件 + 最终答案。
"""

from __future__ import annotations

import json
import re

import aiosqlite

from ontic.domain import entities as ent

_INTENTS = (
    "entity_lookup", "relation_query", "reasoning_qa", "temporal_query",
    "fact_query", "meta_question", "chitchat", "tool_request",
)

_INTENT_SYSTEM_PROMPT = (
    "你是对话意图分类器。只输出下面其中一个标签，不要解释：\n"
    "entity_lookup（查实体属性/详情）、relation_query（查关系）、reasoning_qa（需要推理）、\n"
    "temporal_query（时间类）、fact_query（单一事实/数值）、meta_question（问系统能做什么）、\n"
    "chitchat（闲聊）、tool_request（要求执行某个动作）。"
)


def event(name: str, data: dict) -> str:
    """把一条 SSE 事件格式化成 `event: <name>\\ndata: <json>\\n\\n`。"""
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def find_term_by_name(conn: aiosqlite.Connection, tenant_id: str, name: str):
    """按 standard_name 精确命中实体；命中即确定性直答，不做模糊。"""
    cursor = await conn.execute(
        "SELECT * FROM terms WHERE tenant_id = ? AND standard_name = ? LIMIT 1",
        (tenant_id, name),
    )
    r = await cursor.fetchone()
    if r is None:
        return None
    return ent.Term(
        tenant_id=r["tenant_id"], node_key=r["node_key"], standard_name=r["standard_name"],
        term_type=r["term_type"], source=r["source"],
        extra_properties=json.loads(r["extra_properties"] or "{}"),
    )


def _parse_intent(raw: str) -> str:
    text = raw.strip().lower()
    for intent in _INTENTS:
        if intent in text:
            return intent
    return "chitchat"


async def classify_intent(
    conn: aiosqlite.Connection, tenant_id: str, message: str, llm_call
) -> str:
    """意图识别：确定性（实体名精确命中）优先，否则 LLM 兜底分类。"""
    if await find_term_by_name(conn, tenant_id, message.strip()) is not None:
        return "entity_lookup"
    try:
        raw = await llm_call(conn, [
            {"role": "system", "content": _INTENT_SYSTEM_PROMPT},
            {"role": "user", "content": message},
        ])
        return _parse_intent(raw)
    except Exception:
        # LLM 不可用/失败：确定性兜底——消息命中已知实体/词汇则按知识类意图走图谱检索，
        # 否则退回闲聊。避免「知识问题在 LLM 宕机时被误当闲聊、得不到知识回答」。
        if await resolve_entities(conn, tenant_id, message):
            return "entity_lookup"
        return "chitchat"


async def deterministic_answer(
    conn: aiosqlite.Connection, tenant_id: str, message: str
) -> tuple[str | None, dict]:
    """确定性直答：消息精确命中某个实体名 → 返回该实体属性/事实。否则 (None, {})。"""
    term = await find_term_by_name(conn, tenant_id, message.strip())
    if term is None:
        return None, {}
    facts = await ent.list_facts(conn, tenant_id, subject=term.node_key)
    citations = [f.id for f in facts if f.provenance_id]
    lines = [f"{term.standard_name}（{term.term_type}）"]
    if term.extra_properties:
        lines.append("属性：" + ", ".join(f"{k}={v}" for k, v in term.extra_properties.items()))
    if facts:
        # 属性已在 extra_properties 快照里展示，这里只列关系/额外事实，避免「快照=70、
        # 历史事实=50」这类自相矛盾的重复。
        extra_facts = [f for f in facts if f.predicate not in term.extra_properties]
        if extra_facts:
            # 关系事实的 object 是 node_key，翻译成标准名，答案才可读。
            obj_keys = {f.object for f in extra_facts if isinstance(f.object, str)}
            obj_names: dict[str, str] = {
                t.node_key: t.standard_name
                for t in await ent.list_terms(conn, tenant_id)
                if t.node_key in obj_keys
            }
            lines.append("事实：")
            for f in extra_facts:
                obj = (
                    obj_names.get(f.object, f.object)
                    if isinstance(f.object, str) else f.object
                )
                lines.append(f"- {f.predicate} = {obj}")
    return "\n".join(lines), {
        "intent": "entity_lookup",
        "entity": term.node_key,
        "citations": citations,
    }


async def resolve_entities(conn: aiosqlite.Connection, tenant_id: str, message: str) -> list[dict]:
    """从问题里解析已知实体：标准名包含匹配 + 词汇表别名匹配。

    规则（减少误匹配）：
    - 单字 CJK 实体噪声太大，跳过；
    - 最长匹配优先——同一段文本里长名称优先于短名称（如「三体问题」优先于「三体」）。
    """
    msg_lower = message.lower()
    candidates: list[dict] = []
    seen: set[str] = set()

    rows = await conn.execute_fetchall(
        "SELECT node_key, standard_name, term_type FROM terms WHERE tenant_id = ?",
        (tenant_id,),
    )
    for r in rows:
        name = r["standard_name"] or ""
        if not name or name.lower() not in msg_lower:
            continue
        if len(name) < 2 and not name.isascii():
            continue  # 单字 CJK（如「书」）匹配面太宽，跳过
        candidates.append({
            "node_key": r["node_key"], "standard_name": name,
            "term_type": r["term_type"], "len": len(name),
        })

    # 词汇表：concept 是标准名，alt_labels 是别名（同一实体）。
    vocab = await conn.execute_fetchall(
        "SELECT concept, alt_labels FROM vocabulary WHERE tenant_id = ?", (tenant_id,)
    )
    for v in vocab:
        for alt in json.loads(v["alt_labels"] or "[]"):
            if alt and alt.lower() in msg_lower:
                candidates.append({
                    "node_key": v["concept"], "standard_name": v["concept"],
                    "term_type": None, "len": len(alt),
                })

    candidates.sort(key=lambda c: -c["len"])
    matched: list[dict] = []
    for c in candidates:
        if c["node_key"] in seen:
            continue
        seen.add(c["node_key"])
        matched.append({
            "node_key": c["node_key"], "standard_name": c["standard_name"],
            "term_type": c["term_type"],
        })
    return matched


async def retrieve_graph_context(
    conn: aiosqlite.Connection, tenant_id: str, message: str
) -> dict:
    """从本体图谱检索与问题相关的实体 + 事实（含溯源引用）。"""
    entities = await resolve_entities(conn, tenant_id, message)
    keys = {e["node_key"] for e in entities}
    if not keys:
        return {
            "entities": entities, "facts": [], "citations": [],
            "related": [], "names": {},
        }

    # 客体列现在有索引化明文 object_text：主体/客体统一按 node_key 精确比对，避免全表扫描。
    ph = ", ".join("?" for _ in keys)
    key_list = list(keys)
    rows = await conn.execute_fetchall(
        f"SELECT id, subject, predicate, object, provenance_id FROM facts "
        f"WHERE tenant_id = ? AND (subject IN ({ph}) OR object_text IN ({ph})) "
        f"ORDER BY recorded_at",
        (tenant_id, *key_list, *key_list),
    )

    facts: list[dict] = []
    citations: list[dict] = []
    related: set[str] = set()
    node_keys = set(keys)
    for r in rows:
        obj = json.loads(r["object"]) if r["object"] is not None else None
        facts.append({
            "id": r["id"], "subject": r["subject"], "predicate": r["predicate"],
            "object": obj,
        })
        citations.append({
            "fact_id": r["id"], "provenance_id": r["provenance_id"],
            "text": f"{r['subject']} {r['predicate']} {obj}",
        })
        node_keys.add(r["subject"])
        if isinstance(obj, str):
            node_keys.add(obj)
        if r["subject"] not in keys:
            related.add(r["subject"])
        if isinstance(obj, str) and obj not in keys:
            related.add(obj)

    # 一次性取标准名，让答案用可读名称（书名/人名）。
    ph2 = ", ".join("?" for _ in node_keys)
    term_rows = await conn.execute_fetchall(
        f"SELECT node_key, standard_name FROM terms WHERE tenant_id = ? AND node_key IN ({ph2})",
        (tenant_id, *node_keys),
    )
    names: dict[str, str] = {r["node_key"]: r["standard_name"] for r in term_rows}

    return {
        "entities": entities,
        "facts": facts,
        "citations": citations,
        "related": sorted(related),
        "names": names,
    }


def format_entities_answer(graph: dict) -> str:
    """实体已解析但无关联事实时的确定性回答（实体本身也是知识）。"""
    lines = ["知识库中找到以下实体："]
    for e in graph["entities"]:
        type_text = f"（类型 {e['term_type']}）" if e.get("term_type") else ""
        lines.append(f"- {e['standard_name']}{type_text}")
    lines.append("但这些实体当前没有关联的事实或关系（属性和边为空）。")
    return "\n".join(lines)


def deterministic_graph_answer(graph: dict) -> tuple[str, list[str]]:
    """LLM 不可用时的确定性兜底：把检索到的事实直接渲染成可读列表，不依赖 LLM。

    返回 (答案文本, 被引用的事实 id 列表)。因为是直接罗列检索事实，所有事实都算「已引用」。
    """
    names: dict[str, str] = graph.get("names", {})
    lines = ["根据知识库中的本体事实："]
    cited: list[str] = []
    for f in graph["facts"]:
        subject = names.get(f["subject"], f["subject"])
        if isinstance(f["object"], str):
            obj = names.get(f["object"], f["object"])
        else:
            obj = f["object"]
        lines.append(f"- {subject} -{f['predicate']}-> {obj}")
        cited.append(f["id"])
    return "\n".join(lines), cited


def grounded_graph_messages(message: str, graph: dict) -> list[dict]:
    """基于本体实体/事实构造接地 prompt，要求 LLM 只依据这些事实回答并标注来源。"""
    names: dict[str, str] = graph.get("names", {})
    lines: list[str] = []
    for e in graph["entities"]:
        lines.append(f"实体：{e['standard_name']}（类型 {e['term_type']}）")
    for f in graph["facts"]:
        subject = names.get(f["subject"], f["subject"])
        if isinstance(f["object"], str):
            obj = names.get(f["object"], f["object"])
        else:
            obj = f["object"]
        lines.append(f"事实[{f['id']}]：{subject} -{f['predicate']}-> {obj}")
    context = "\n".join(lines)
    prompt = (
        "基于以下本体知识（实体与事实）回答问题。只能依据这些事实，不要编造；"
        "如果不足以回答，明确说不知道。\n"
        "每个结论后必须用方括号标注来源事实编号，格式如「三体 -WRITTEN_BY-> 刘慈欣 [<事实编号>]」。"
        "只能引用上面给出的事实编号，严禁自造编号。\n\n"
        f"{context}\n\n问题：{message}"
    )
    return [
        {
            "role": "system",
            "content": "你是知识库问答助手，回答要基于给定的本体事实，简洁并标注事实来源。",
        },
        {"role": "user", "content": prompt},
    ]


def extract_cited_fact_ids(answer: str, facts: list[dict]) -> list[str]:
    """从答案里提取被引用的 fact_id，只保留检索集内真实存在的编号。

    LLM 可能自造编号，这里以「检索到的事实集合」为白名单做对齐，顺带完成第一层幻觉校验。
    """
    valid = {f["id"] for f in facts}
    cited: list[str] = []
    seen: set[str] = set()
    for cid in re.findall(r"\[([0-9a-fA-F]{32})\]", answer):
        if cid in valid and cid not in seen:
            seen.add(cid)
            cited.append(cid)
    return cited


def _tokenize(text: str) -> set[str]:
    """把文本切成一小组「重叠计分用」的 token：连续字母数字 / 单个 CJK 字。"""
    import re

    return set(re.findall(r"[a-z0-9]+|[一-鿿]", text.lower()))


async def retrieve_chunks(
    conn: aiosqlite.Connection, tenant_id: str, query: str, top_k: int = 5
) -> list[str]:
    """确定性召回：按「查询 token 与分块 token 的重叠数」打分取 top_k。

    无重叠时退化为按 chunk_index 取前 top_k（保证非空召回）；这是向量后端落地前的
    确定性占位，不依赖 LLM。
    """
    rows = await conn.execute_fetchall(
        "SELECT content FROM document_chunks WHERE tenant_id = ? ORDER BY chunk_index LIMIT 500",
        (tenant_id,),
    )
    if not rows:
        return []
    q_tokens = _tokenize(query)
    if not q_tokens:
        return [r["content"] for r in rows[:top_k]]

    scored = [(len(q_tokens & _tokenize(r["content"])), r["content"]) for r in rows]
    scored.sort(key=lambda item: (-item[0]))
    return [content for _, content in scored[:top_k]]


def direct_answer_messages(message: str) -> list[dict]:
    """闲聊/元问题：直接让 LLM 自然回答的消息，不带知识库召回约束。"""
    return [
        {
            "role": "system",
            "content": (
                "你是 Ontic 企业知识库平台的智能助手。回答自然、友好、简洁，"
                "像一个正常的对话助手；不要每次都套「知识库」这个帽子。"
            ),
        },
        {"role": "user", "content": message},
    ]


async def grounded_summary_messages(
    conn: aiosqlite.Connection, tenant_id: str, message: str
) -> list[dict] | None:
    """知识类总结的消息：确定性召回接地上下文。无召回内容返回 None（由调用方确定性回答）。"""
    context = "\n\n".join(await retrieve_chunks(conn, tenant_id, message))
    if not context.strip():
        return None
    prompt = (
        "基于以下知识库片段回答问题。只能依据片段内容，不要编造；"
        "如果片段不足以回答，明确说不知道。\n\n"
        f"片段：\n{context}\n\n问题：{message}"
    )
    return [
        {"role": "system", "content": "你是知识库问答助手，回答要基于给定片段并尽量简洁。"},
        {"role": "user", "content": prompt},
    ]
