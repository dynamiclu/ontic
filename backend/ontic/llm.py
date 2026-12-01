"""LLM 客户端（OpenAI 兼容）：仅抽取/改写/归纳用，可关闭。

配置取自 system_configs 的 `llm.base_url` / `llm.api_key` / `llm.model`（缺省回落 env）。
LLM 只做「可被核验的模糊任务」（抽取），不参与确定性推理/分档。未配置时明确报错，不静默降级。
"""

from __future__ import annotations

import json

import aiosqlite
import httpx

from ontic.config import get_settings
from ontic.domain import system_config as cfg


async def get_llm_config(conn: aiosqlite.Connection) -> dict:
    """读 LLM 配置：system_configs 优先，缺省回落 Settings。"""
    settings = get_settings()
    base_url = await cfg.get_config_raw(conn, "llm.base_url") or settings.llm_base_url
    api_key = await cfg.get_config_raw(conn, "llm.api_key") or settings.llm_api_key
    model = await cfg.get_config_raw(conn, "llm.model") or settings.llm_model
    return {"base_url": base_url, "api_key": api_key, "model": model}


def is_configured(config: dict) -> bool:
    return bool(config["base_url"] and config["model"])


async def chat_completion(
    conn: aiosqlite.Connection,
    messages: list[dict],
    *,
    model_config: dict | None = None,
) -> str:
    """一次 chat completion，返回 assistant 文本。未配置/调用失败统一抛 RuntimeError。"""
    config = await get_llm_config(conn)
    if not config["base_url"] or not config["model"]:
        raise RuntimeError("LLM 未配置：请先设置 llm.base_url / llm.model")
    if not config["api_key"]:
        raise RuntimeError("LLM 未配置：缺少 llm.api_key")
    payload = {
        "model": (model_config or {}).get("model") or config["model"],
        "messages": messages,
    }
    if model_config and "temperature" in model_config:
        payload["temperature"] = model_config["temperature"]
    headers = {"Content-Type": "application/json"}
    if config["api_key"]:
        headers["Authorization"] = f"Bearer {config['api_key']}"
    url = config["base_url"].rstrip("/") + "/chat/completions"
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"]
    except httpx.HTTPError as exc:
        raise RuntimeError(f"LLM 调用失败: {exc}") from exc
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise RuntimeError(f"LLM 响应格式异常: {exc}") from exc


async def chat_completion_stream(
    conn: aiosqlite.Connection,
    messages: list[dict],
    *,
    model_config: dict | None = None,
):
    """流式 chat completion：逐段 yield content 增量（OpenAI 兼容 SSE）。"""
    config = await get_llm_config(conn)
    if not config["base_url"] or not config["model"]:
        raise RuntimeError("LLM 未配置：请先设置 llm.base_url / llm.model")
    if not config["api_key"]:
        raise RuntimeError("LLM 未配置：缺少 llm.api_key")
    payload = {
        "model": (model_config or {}).get("model") or config["model"],
        "messages": messages,
        "stream": True,
    }
    if model_config and "temperature" in model_config:
        payload["temperature"] = model_config["temperature"]
    headers = {"Content-Type": "application/json"}
    if config["api_key"]:
        headers["Authorization"] = f"Bearer {config['api_key']}"
    url = config["base_url"].rstrip("/") + "/chat/completions"
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            async with client.stream("POST", url, json=payload, headers=headers) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    data = line[6:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    delta = (chunk.get("choices") or [{}])[0].get("delta") or {}
                    content = delta.get("content")
                    if content:
                        yield content
    except httpx.HTTPError as exc:
        raise RuntimeError(f"LLM 调用失败: {exc}") from exc


async def extract_candidates(
    conn: aiosqlite.Connection, chunks: list[str], ontology_context: dict
) -> list[dict]:
    """按已确认本体动态拼 prompt，从分块抽取候选实体/关系。返回候选 dict 列表。"""
    prompt = _extraction_prompt(chunks, ontology_context)
    text = await chat_completion(conn, [
        {"role": "system", "content": "你是知识抽取器，只输出 JSON，不编造原文没有的信息。"},
        {"role": "user", "content": prompt},
    ])
    return _parse_json_list(text)


def _extraction_prompt(chunks: list[str], ontology_context: dict) -> str:
    joined = "\n\n".join(f"[chunk {i}]\n{c}" for i, c in enumerate(chunks))
    return (
        "从下列文本抽取实体与关系。只使用已确认的本体类型。\n"
        f"已确认实体类型：{ontology_context.get('term_types')}\n"
        f"已确认关系类型：{ontology_context.get('relation_types')}\n\n"
        "输出 JSON 数组，每项形如：\n"
        '{"kind":"entity","subject_name":"...","term_type":"...","source_text":"原文逐字引用"}\n'
        '{"kind":"relation","subject_name":"...","term_type":"...","relation_type":"...",'
        '"object_name":"...","source_text":"原文逐字引用"}\n'
        "source_text 必须是原文里逐字出现的话。\n\n文本：\n"
        f"{joined}"
    )


def _parse_json_list(text: str) -> list[dict]:
    """从 LLM 输出里稳健地剥出 JSON 数组。失败返回空列表（不抛，交审核层兜底）。"""
    cleaned = text.strip()
    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start == -1 or end == -1 or end <= start:
        return []
    try:
        parsed = json.loads(cleaned[start : end + 1])
        return [item for item in parsed if isinstance(item, dict)]
    except json.JSONDecodeError:
        return []
