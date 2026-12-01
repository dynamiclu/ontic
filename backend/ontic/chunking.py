"""结构感知分块：按段落切，保留 heading_path / page / offset；parent-child 父子块供召回上溯。

- 先按 Section（解析层已带标题路径）切；过长的 section 再按字符窗口切子块。
- 每个子块带 `parent_chunk_id` 指向该 section 的父块（父块=完整 section），召回时可上溯上下文。
- `start/end_offset` 是 section 文本内的字符偏移，指向原文位置。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from ontic.parsing import Section

DEFAULT_CHUNK_SIZE = 1000
DEFAULT_CHUNK_OVERLAP = 120


def new_id() -> str:
    return uuid.uuid4().hex


@dataclass
class Chunk:
    id: str
    chunk_index: int
    content: str
    heading_path: list[str] = field(default_factory=list)
    page: int | None = None
    start_offset: int | None = None
    end_offset: int | None = None
    parent_chunk_id: str | None = None


def _split_window(text: str, size: int, overlap: int) -> list[tuple[int, int, str]]:
    """按字符窗口切分，返回 (start, end, content) 列表。"""
    if len(text) <= size:
        return [(0, len(text), text)]
    pieces: list[tuple[int, int, str]] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        pieces.append((start, end, text[start:end]))
        if end >= len(text):
            break
        start = end - overlap
        if start <= 0:
            break
    return pieces


def chunk_sections(
    sections: list[Section],
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[Chunk]:
    """把解析结果切成可召回的 chunk 列表（父块 + 子块）。"""
    chunks: list[Chunk] = []
    index = 0
    for section in sections:
        text = section.text
        if not text:
            continue

        if len(text) <= chunk_size:
            chunks.append(
                Chunk(
                    id=new_id(), chunk_index=index, content=text,
                    heading_path=section.heading_path, page=section.page,
                    start_offset=0, end_offset=len(text),
                )
            )
            index += 1
            continue

        # 大 section：先落父块，再切子块。
        parent = Chunk(
            id=new_id(), chunk_index=index, content=text,
            heading_path=section.heading_path, page=section.page,
            start_offset=0, end_offset=len(text),
        )
        chunks.append(parent)
        index += 1

        for start, end, piece in _split_window(text, chunk_size, chunk_overlap):
            chunks.append(
                Chunk(
                    id=new_id(), chunk_index=index, content=piece,
                    heading_path=section.heading_path, page=section.page,
                    start_offset=start, end_offset=end, parent_chunk_id=parent.id,
                )
            )
            index += 1
    return chunks


def estimate_tokens(text: str) -> int:
    """粗略 token 估算（按字符数 / 4，供 chunk 元数据，不做精确分词）。"""
    return max(1, len(text) // 4)
