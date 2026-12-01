"""语音转文本（STT，阿里云百炼 DashScope 的 Qwen-ASR）。

走 DashScope 的 OpenAI 兼容 `/chat/completions` 接口，用 `input_audio` 消息类型传
音频（支持 base64 data URL），模型默认 `qwen3-asr-flash`。配置优先读 system_configs
的 `stt.*`，缺省回落到 `llm.*`（同一 DashScope 端点 + key）。

未配置时明确报错，不静默降级；音频只是「输入方式」，转写后走同一 Agent loop。
"""

from __future__ import annotations

import base64

import aiosqlite
import httpx

from ontic.config import get_settings
from ontic.domain import system_config as cfg


def _guess_mime(filename: str) -> str:
    name = (filename or "").lower()
    if name.endswith(".mp3"):
        return "audio/mpeg"
    if name.endswith(".webm"):
        return "audio/webm"
    if name.endswith(".ogg") or name.endswith(".oga"):
        return "audio/ogg"
    if name.endswith(".m4a"):
        return "audio/mp4"
    if name.endswith(".flac"):
        return "audio/flac"
    return "audio/wav"


async def get_stt_config(conn: aiosqlite.Connection) -> dict:
    settings = get_settings()
    return {
        "base_url": await cfg.get_config_raw(conn, "stt.base_url") or settings.llm_base_url,
        "api_key": await cfg.get_config_raw(conn, "stt.api_key") or settings.llm_api_key,
        "model": await cfg.get_config_raw(conn, "stt.model") or "qwen3-asr-flash",
    }


async def transcribe(conn: aiosqlite.Connection, audio: bytes, filename: str) -> str:
    """上传音频 → 阿里云 Qwen-ASR → 文本。未配置抛 RuntimeError。"""
    config = await get_stt_config(conn)
    if not config["base_url"]:
        raise RuntimeError("STT 未配置：请先设置 stt.base_url 或 llm.base_url")
    if not config["api_key"]:
        raise RuntimeError("STT 未配置：缺少 api_key")

    data_url = f"data:{_guess_mime(filename)};base64,{base64.b64encode(audio).decode()}"
    payload = {
        "model": config["model"],
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "input_audio", "input_audio": {"data": data_url}}
                ],
            }
        ],
        "asr_options": {"language": "zh", "enable_itn": True},
    }
    headers = {"Content-Type": "application/json"}
    if config["api_key"]:
        headers["Authorization"] = f"Bearer {config['api_key']}"
    url = config["base_url"].rstrip("/") + "/chat/completions"

    try:
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        raise RuntimeError(f"ASR 网络错误: {exc}") from exc

    if resp.status_code >= 400:
        raise RuntimeError(f"ASR 调用失败: HTTP {resp.status_code} {resp.text[:200]}")

    try:
        data = resp.json()
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise RuntimeError(f"ASR 响应格式异常: {exc}") from exc
