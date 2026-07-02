from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse
from urllib.request import Request, urlopen
from xml.etree import ElementTree

try:
    from . import ocr
except ImportError:
    import ocr


# 单页 pdftotext 文本少于该阈值即视为「稀疏页」，交给 OCR 补识别。
SPARSE_PAGE_CHARS = 50
# 支持 OCR 的图片扩展名。
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}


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


def parse_pdf(path: Path) -> tuple[list[str], list[float | None], bool, str | None, str | None]:
    """解析 PDF 文本；扫描页（pdftotext 文本稀疏）在 OCR 可用时逐页补识别。

    返回 (pages, confidences, ocr_required, error, note)。confidences 与 pages 一一
    对应，非 OCR 页为 None。error 只表示硬失败（无 pdftotext / 超时 / 非零退出），
    note 是不影响成功状态的提示（如页数上限、缺 pdftoppm 已回退）。ocr_required 仅在
    存在稀疏页且 OCR 未执行时为 True。
    """
    if not shutil.which("pdftotext"):
        return [], [], False, "未找到 pdftotext，暂无法解析 PDF 文本", None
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
        return [], [], False, "PDF 解析超时", None
    if result.returncode != 0:
        return [], [], False, result.stderr.strip() or "PDF 解析失败", None

    # 保留空页占位，使列表下标与物理页号（1-based）严格对应，OCR 才能按页号回填。
    raw_pages = [clean_text(page) for page in result.stdout.split("\f")]
    if raw_pages and raw_pages[-1] == "":
        # pdftotext 末尾常有一个由结尾换页符产生的空段，去掉以免虚增页数。
        raw_pages.pop()

    confidences: list[float | None] = [None] * len(raw_pages)
    sparse = [i for i, page in enumerate(raw_pages) if len(page) < SPARSE_PAGE_CHARS]

    ocr_required = False
    note: str | None = None
    if sparse and ocr.is_available():
        target = sparse[:ocr.MAX_OCR_PAGES]
        try:
            ocr_map = ocr.ocr_pdf_pages(path, [i + 1 for i in target])
            for idx in target:
                text, conf = ocr_map.get(idx + 1, ("", None))
                if text:
                    raw_pages[idx] = clean_text(text)
                    confidences[idx] = conf
            if len(sparse) > ocr.MAX_OCR_PAGES:
                note = f"扫描页较多，仅对前 {ocr.MAX_OCR_PAGES} 页执行了 OCR"
        except ocr.OcrUnavailableError as exc:
            # 已回退到 pdftotext 文本，按旧规则决定是否标记需 OCR，非硬失败。
            ocr_required = len(clean_text(result.stdout)) < 100
            note = str(exc)
    elif sparse:
        # OCR 不可用：沿用旧规则，全文过短即标记需 OCR。
        ocr_required = len(clean_text(result.stdout)) < 100

    # 丢弃 OCR 后仍为空的页，(文本, 置信度) 成对过滤。
    pages: list[str] = []
    kept_conf: list[float | None] = []
    for text, conf in zip(raw_pages, confidences):
        if text:
            pages.append(text)
            kept_conf.append(conf)
    return pages, kept_conf, ocr_required, None, note


def parse_document(path: Path, filename: str) -> dict[str, Any]:
    ext = Path(filename).suffix.lower()
    if ext == ".docx":
        pages = parse_docx(path)
        return {
            "pages": pages,
            "confidences": [None] * len(pages),
            "ocr_required": False,
            "error": None,
            "note": None,
            "text_hash": text_hash("\n".join(pages)),
        }
    if ext == ".pdf":
        pages, confidences, ocr_required, error, note = parse_pdf(path)
        return {
            "pages": pages,
            "confidences": confidences,
            "ocr_required": ocr_required,
            "error": error,
            "note": note,
            "text_hash": text_hash("\n".join(pages)),
        }
    if ext in IMAGE_EXTS:
        if not ocr.is_available():
            # OCR 未安装：标记需 OCR 而非解析失败，等安装后重新解析即可。
            return {
                "pages": [],
                "confidences": [],
                "ocr_required": True,
                "error": None,
                "note": None,
                "text_hash": None,
            }
        text, confidence = ocr.ocr_image(path)
        pages = _chunk_text(text)
        if not pages:
            return {
                "pages": [],
                "confidences": [],
                "ocr_required": False,
                "error": "图片中未识别到文字",
                "note": None,
                "text_hash": None,
            }
        return {
            "pages": pages,
            "confidences": [confidence] * len(pages),
            "ocr_required": False,
            "error": None,
            "note": None,
            "text_hash": text_hash("\n".join(pages)),
        }
    return {
        "pages": [],
        "confidences": [],
        "ocr_required": False,
        "error": f"暂不支持 {ext or '未知'} 文件类型",
        "note": None,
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


def _fetch_html(url: str) -> tuple[str, str | None]:
    req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(req, timeout=20) as response:
        data = response.read()
        content_type = response.headers.get("Content-Type")
    return decode_html(data, content_type), content_type


def _html_text(html: str) -> str:
    parser = TextExtractor()
    parser.feed(html)
    return parser.text()


_NOTICE_CONTENT_KEYWORDS = (
    "采矿权", "探矿权", "矿业权", "出让", "挂牌", "拍卖", "协议", "竞买", "保证金", "矿种"
)


def is_notice_text_too_sparse(text: str | None) -> bool:
    compact = clean_text(text or "")
    if len(compact) >= 300:
        return False
    return not any(keyword in compact for keyword in _NOTICE_CONTENT_KEYWORDS)


def _html_fragment_text(fragment: str | None) -> str | None:
    if not fragment:
        return None
    text = _html_text(fragment)
    return text or clean_text(re.sub(r"<[^>]+>", " ", fragment))


def _resolve_qh_project_detail(url: str, html: str) -> dict[str, str] | None:
    """补抓青海公共资源交易动态详情页的真实公告正文。

    这类页面首屏 HTML 只有 projectDetail.html 壳，正文由 projectDetail.js 根据
    infoid 请求 /qhztbjson/getDetails/{infoid}.json 后再 load visiturl 填入。
    """

    parsed = urlparse(url)
    if not parsed.path.endswith("/projectDetail.html"):
        return None
    query = parse_qs(parsed.query)
    infoid = (query.get("infoid") or [""])[0].strip()
    if not infoid:
        return None
    categorynum = (query.get("categorynum") or [""])[0].strip()
    json_url = urljoin(url, f"/qhztbjson/getDetails/{infoid}.json")
    try:
        detail_json, _ = _fetch_html(json_url)
        payload = json.loads(detail_json)
    except Exception:  # noqa: BLE001 - 动态补抓失败时回退原始 HTML
        return None
    items = payload.get("infoList") if isinstance(payload, dict) else None
    if not isinstance(items, list) or not items:
        return None

    selected = None
    for item in items:
        if not isinstance(item, dict):
            continue
        same_info = item.get("infoid") == infoid
        same_category = not categorynum or item.get("categorynum") == categorynum
        if same_info and same_category:
            selected = item
            break
    if selected is None:
        selected = next((item for item in items if isinstance(item, dict) and item.get("infoid") == infoid), None)
    if selected is None and isinstance(items[0], dict):
        selected = items[0]
    if not isinstance(selected, dict) or not selected.get("visiturl"):
        return None

    visit_url = str(selected["visiturl"])
    if visit_url.startswith("/"):
        page_prefix = parsed.path.rsplit("/", 1)[0]
        if page_prefix and not visit_url.startswith(f"{page_prefix}/"):
            detail_url = urljoin(f"{parsed.scheme}://{parsed.netloc}", f"{page_prefix}{visit_url}")
        else:
            detail_url = urljoin(url, visit_url)
    else:
        detail_url = urljoin(url, visit_url)
    try:
        detail_html, _ = _fetch_html(detail_url)
    except Exception:  # noqa: BLE001 - 动态补抓失败时回退原始 HTML
        return None

    title = _html_fragment_text(str(selected.get("customtitle") or selected.get("title") or "")) or html_title(detail_html)
    publish_date = str(selected.get("infodate") or "").strip()
    return {
        "resolved_url": detail_url,
        "html": detail_html,
        "title": title or "",
        "publish_date": publish_date,
    }


def fetch_notice(url: str, raw_dir: Path) -> dict[str, Any]:
    html, _ = _fetch_html(url)
    resolved = _resolve_qh_project_detail(url, html)
    if resolved:
        html = resolved["html"]
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_path = raw_dir / f"{hashlib.sha1(url.encode()).hexdigest()}.html"
    raw_path.write_text(html, encoding="utf-8")
    host = urlparse(url).netloc
    return {
        "url": url,
        "title": (resolved or {}).get("title") or meta_content(html, "ArticleTitle") or html_title(html),
        "publish_date": (resolved or {}).get("publish_date") or meta_content(html, "PubDate"),
        "source_site": host,
        "raw_html_path": str(raw_path),
        "raw_text": _html_text(html),
    }
