from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from xml.etree import ElementTree


def clean_text(text: str) -> str:
    text = text.replace("\u3000", " ")
    text = re.sub(r"[ \t\r]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()


def _xml_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _children(node: ElementTree.Element, name: str) -> list[ElementTree.Element]:
    return [child for child in list(node) if _xml_name(child.tag) == name]


def _node_text(node: ElementTree.Element) -> str:
    parts: list[str] = []
    for child in node.iter():
        name = _xml_name(child.tag)
        if name == "t" and child.text:
            parts.append(child.text)
        elif name == "tab":
            parts.append(" ")
        elif name in {"br", "cr"}:
            parts.append("\n")
    return clean_text("".join(parts))


def _extract_docx_table(table: ElementTree.Element) -> str | None:
    rows: list[str] = []
    for row in _children(table, "tr"):
        cells: list[str] = []
        for cell in _children(row, "tc"):
            cell_text = clean_text("\n".join(_extract_docx_blocks(cell))).replace("\n", " / ")
            cells.append(cell_text)
        line = " | ".join(cell for cell in cells if cell)
        if line:
            rows.append(line)
    return "\n".join(rows) if rows else None


def _extract_docx_blocks(node: ElementTree.Element) -> list[str]:
    blocks: list[str] = []
    for child in list(node):
        name = _xml_name(child.tag)
        if name == "p":
            text = _node_text(child)
            if text:
                blocks.append(text)
        elif name == "tbl":
            text = _extract_docx_table(child)
            if text:
                blocks.append(text)
        elif name in {"body", "hdr", "ftr", "footnote", "endnote", "comment", "sdt", "sdtContent", "customXml"}:
            blocks.extend(_extract_docx_blocks(child))
    return blocks


def _docx_part_blocks(xml: bytes) -> list[str]:
    root = ElementTree.fromstring(xml)
    body = next((child for child in list(root) if _xml_name(child.tag) == "body"), None)
    return _extract_docx_blocks(body or root)


def _docx_part_names(archive: zipfile.ZipFile, pattern: str) -> list[str]:
    regex = re.compile(pattern)
    return sorted(name for name in archive.namelist() if regex.fullmatch(name))


def _append_unique_blocks(target: list[str], blocks: list[str], seen: set[str]) -> None:
    for block in blocks:
        text = clean_text(block)
        if not text or text in seen:
            continue
        seen.add(text)
        target.append(text)


def _chunk_text(text: str, max_chars: int = 12000) -> list[str]:
    text = clean_text(text)
    if not text:
        return []
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    def flush() -> None:
        nonlocal current, current_len
        if current:
            chunks.append(clean_text("\n".join(current)))
            current = []
            current_len = 0

    for paragraph in text.split("\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) > max_chars:
            flush()
            for start in range(0, len(paragraph), max_chars):
                chunks.append(paragraph[start:start + max_chars])
            continue
        next_len = current_len + len(paragraph) + (1 if current else 0)
        if current and next_len > max_chars:
            flush()
        current.append(paragraph)
        current_len += len(paragraph) + (1 if current_len else 0)
    flush()
    return chunks


def parse_docx(path: Path) -> list[str]:
    blocks: list[str] = []
    seen: set[str] = set()
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml")
        _append_unique_blocks(blocks, _docx_part_blocks(xml), seen)
        for part_name in (
            *_docx_part_names(archive, r"word/header\d+\.xml"),
            *_docx_part_names(archive, r"word/footer\d+\.xml"),
            "word/footnotes.xml",
            "word/endnotes.xml",
            "word/comments.xml",
        ):
            if part_name in archive.namelist():
                _append_unique_blocks(blocks, _docx_part_blocks(archive.read(part_name)), seen)
    if not blocks:
        raw = re.sub(r"<[^>]+>", " ", xml.decode("utf-8", errors="ignore"))
        blocks.append(clean_text(raw))
    return _chunk_text("\n".join(blocks))


def parse_pdf(path: Path) -> tuple[list[str], bool, str | None]:
    if not shutil.which("pdftotext"):
        return [], False, "未找到 pdftotext，暂无法解析 PDF 文本"
    try:
        result = subprocess.run(
            ["pdftotext", "-layout", str(path), "-"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        return [], False, "PDF 解析超时"
    if result.returncode != 0:
        return [], False, result.stderr.strip() or "PDF 解析失败"
    text = result.stdout
    pages = [clean_text(page) for page in text.split("\f") if clean_text(page)]
    ocr_required = len(clean_text(text)) < 100
    return pages, ocr_required, None


def parse_document(path: Path, filename: str) -> dict[str, Any]:
    ext = Path(filename).suffix.lower()
    if ext == ".docx":
        pages = parse_docx(path)
        return {
            "pages": pages,
            "ocr_required": False,
            "error": None,
            "text_hash": text_hash("\n".join(pages)),
        }
    if ext == ".pdf":
        pages, ocr_required, error = parse_pdf(path)
        return {
            "pages": pages,
            "ocr_required": ocr_required,
            "error": error,
            "text_hash": text_hash("\n".join(pages)),
        }
    return {
        "pages": [],
        "ocr_required": False,
        "error": f"暂不支持 {ext or '未知'} 文件类型",
        "text_hash": None,
    }


class TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript"}:
            self._skip_depth += 1
        if tag in {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "table"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"} and self._skip_depth:
            self._skip_depth -= 1
        if tag in {"p", "div", "tr", "li", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            value = data.strip()
            if value:
                self.parts.append(value)

    def text(self) -> str:
        return clean_text(" ".join(self.parts))


def decode_html(data: bytes, content_type: str | None = None) -> str:
    charset = None
    if content_type:
        match = re.search(r"charset=([\w-]+)", content_type, re.I)
        if match:
            charset = match.group(1)
    candidates = [charset, "utf-8", "gb18030", "gbk"]
    for item in candidates:
        if not item:
            continue
        try:
            return data.decode(item)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="ignore")


def html_title(html: str) -> str | None:
    match = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    if not match:
        return None
    title = re.sub(r"<[^>]+>", " ", match.group(1))
    return clean_text(title)


def meta_content(html: str, name: str) -> str | None:
    pattern = rf"<meta[^>]+name=['\"]{re.escape(name)}['\"][^>]+content=['\"](.*?)['\"]"
    match = re.search(pattern, html, re.I | re.S)
    if not match:
        return None
    return clean_text(match.group(1))


def fetch_notice(url: str, raw_dir: Path) -> dict[str, Any]:
    req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(req, timeout=20) as response:
        data = response.read()
        content_type = response.headers.get("Content-Type")
    html = decode_html(data, content_type)
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_path = raw_dir / f"{hashlib.sha1(url.encode()).hexdigest()}.html"
    raw_path.write_text(html, encoding="utf-8")
    parser = TextExtractor()
    parser.feed(html)
    host = urlparse(url).netloc
    return {
        "url": url,
        "title": meta_content(html, "ArticleTitle") or html_title(html),
        "publish_date": meta_content(html, "PubDate"),
        "source_site": host,
        "raw_html_path": str(raw_path),
        "raw_text": parser.text(),
    }
