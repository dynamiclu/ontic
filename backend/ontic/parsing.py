"""文档解析：把原始字节解析成「结构块」（文本 + 页/标题路径），或「表格」（ETL 用）。

各格式的解析库按需懒加载：缺哪个库只在真正解析该格式时抛清晰错误，不影响应用启动。
- PDF → PyMuPDF（文本层，按页抽取；扫描件 OCR 后续可选）。
- Word → python-docx（标题层级 + 段落）。
- Markdown → 手工按 `#` 标题切分，提取 heading_path。
- Excel/CSV → openpyxl / csv（表格数据，供 ETL）。
- TXT/HTML → 直接 / 去标签。
"""

from __future__ import annotations

import csv
import html
import io
import re
from dataclasses import dataclass, field


@dataclass
class Section:
    text: str
    page: int | None = None
    heading_path: list[str] = field(default_factory=list)


class ParseError(ValueError):
    """解析失败（格式不支持 / 文件损坏 / 依赖缺失）。"""


def parse_sections(data: bytes, file_type: str) -> list[Section]:
    ft = file_type.lower()
    if ft == "pdf":
        return _parse_pdf(data)
    if ft in ("docx", "doc"):
        return _parse_docx(data)
    if ft in ("md", "markdown", "txt", "html", "htm"):
        text = data.decode("utf-8", errors="replace")
        if ft in ("html", "htm"):
            text = _strip_html(text)
        return _parse_text(text, is_markdown=(ft in ("md", "markdown")))
    raise ParseError(f"不支持的解析格式: {file_type}")


def parse_table(data: bytes, file_type: str, sheet: str | None = None) -> list[list[str]]:
    """解析表格数据（Excel/CSV），返回二维字符串表（第一行通常是表头）。"""
    ft = file_type.lower()
    if ft in ("xlsx", "xlsm"):
        return _parse_xlsx(data, sheet)
    if ft == "csv":
        return _parse_csv(data)
    raise ParseError(f"不支持的表格格式: {file_type}")


# --- PDF ---


def _parse_pdf(data: bytes) -> list[Section]:
    try:
        import fitz  # PyMuPDF
    except ImportError as exc:  # pragma: no cover
        raise ParseError("解析 PDF 需要安装 pymupdf") from exc
    sections: list[Section] = []
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ParseError(f"PDF 解析失败: {exc}") from exc
    for page_idx, page in enumerate(doc, start=1):
        text = page.get_text("text").strip()
        if text:
            sections.append(Section(text=text, page=page_idx))
    doc.close()
    return sections


# --- Word ---


def _parse_docx(data: bytes) -> list[Section]:
    try:
        from docx import Document
    except ImportError as exc:  # pragma: no cover
        raise ParseError("解析 Word 需要安装 python-docx") from exc
    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:
        raise ParseError(f"Word 解析失败: {exc}") from exc

    sections: list[Section] = []
    heading_stack: list[tuple[int, str]] = []  # (level, text)
    current_lines: list[str] = []

    def flush() -> None:
        if current_lines:
            sections.append(Section(text="\n".join(current_lines).strip(),
                                    heading_path=[h[1] for h in heading_stack]))
            current_lines.clear()

    for para in doc.paragraphs:
        text = para.text.strip()
        if not text:
            continue
        style = (para.style.name or "").lower()
        if style.startswith("heading") or style.startswith("标题"):
            flush()
            level = _heading_level(style)
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, text))
        else:
            current_lines.append(text)
    flush()
    return sections


def _heading_level(style: str) -> int:
    m = re.search(r"(\d+)", style)
    return int(m.group(1)) if m else 1


# --- Markdown / 纯文本 ---


def _parse_text(text: str, is_markdown: bool) -> list[Section]:
    if not is_markdown:
        cleaned = text.strip()
        return [Section(text=cleaned)] if cleaned else []

    lines = text.splitlines()
    sections: list[Section] = []
    heading_stack: list[tuple[int, str]] = []
    buf: list[str] = []

    def flush() -> None:
        body = "\n".join(buf).strip()
        if body:
            sections.append(Section(text=body, heading_path=[h[1] for h in heading_stack]))
        buf.clear()

    for line in lines:
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            flush()
            level = len(m.group(1))
            title = m.group(2).strip()
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, title))
        else:
            buf.append(line)
    flush()
    return sections


# --- Excel / CSV ---


def _parse_xlsx(data: bytes, sheet: str | None) -> list[list[str]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover
        raise ParseError("解析 Excel 需要安装 openpyxl") from exc
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    except Exception as exc:
        raise ParseError(f"Excel 解析失败: {exc}") from exc
    target = sheet or wb.sheetnames[0]
    if target not in wb.sheetnames:
        raise ParseError(f"sheet {target!r} 不存在（可选：{', '.join(wb.sheetnames)}）")
    ws = wb[target]
    rows = [[_cell_str(c) for c in row] for row in ws.iter_rows(values_only=True)]
    wb.close()
    return rows


def _parse_csv(data: bytes) -> list[list[str]]:
    text = data.decode("utf-8-sig", errors="replace")
    reader = csv.reader(io.StringIO(text))
    return [row for row in reader]


def _cell_str(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _strip_html(raw: str) -> str:
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    return html.unescape(text)
