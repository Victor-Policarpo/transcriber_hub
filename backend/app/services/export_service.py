import re
from typing import Any

from fpdf import FPDF


def _content(record: dict[str, Any]) -> str:
    return str(record.get("processed_markdown") or record.get("raw_transcript") or "")


def _yaml(value: Any) -> str:
    if value is None:
        return "null"
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def to_markdown(record: dict[str, Any]) -> str:
    fields = ("title", "source_type", "source_url", "preset", "language", "created_at")
    frontmatter = "\n".join(f"{key}: {_yaml(record.get(key))}" for key in fields)
    return f"---\n{frontmatter}\n---\n\n# {record.get('title', 'Transcrição')}\n\n{_content(record)}\n"


def to_txt(record: dict[str, Any]) -> str:
    content = _content(record)
    content = re.sub(r"```[^\n]*\n?|```", "", content)
    content = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", content)
    content = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", content)
    content = re.sub(r"^\s{0,3}#{1,6}\s*", "", content, flags=re.MULTILINE)
    content = re.sub(r"^\s*>\s?", "", content, flags=re.MULTILINE)
    content = re.sub(r"^\s*[-*+]\s+", "• ", content, flags=re.MULTILINE)
    content = re.sub(r"^\s*\d+\.\s+", "", content, flags=re.MULTILINE)
    content = re.sub(r"(?<!\\)[*_`~]", "", content)
    return f"{record.get('title', 'Transcrição')}\n\n{content.strip()}\n"


def to_pdf(record: dict[str, Any]) -> bytes:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    safe_title = str(record.get("title", "Transcrição")).encode("latin-1", "replace").decode("latin-1")
    pdf.multi_cell(0, 10, safe_title)
    pdf.ln(3)
    pdf.set_font("Helvetica", size=11)
    text = to_txt(record).split("\n", 1)[1]
    safe_text = text.encode("latin-1", "replace").decode("latin-1")
    pdf.multi_cell(0, 6, safe_text)
    return bytes(pdf.output())
