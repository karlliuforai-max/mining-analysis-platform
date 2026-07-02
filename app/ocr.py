"""本地 OCR（RapidOCR / PP-OCRv4）能力封装。

平台核心零依赖；OCR 是可选扩展。只有安装了 rapidocr_onnxruntime 才会启用，
未安装时 is_available() 返回 False，上层保持原有行为（扫描件标记为「需OCR」）。

本模块在导入期只用标准库，rapidocr 的导入被推迟到 is_available()/首次识别时，
这样即便运行环境没装 OCR 依赖，import ocr 也不会失败。

并发说明：服务用 ThreadingHTTPServer + 2 个后台 job worker，可能并发触发识别。
_ENGINE_LOCK 保护单例引擎的构建；_OCR_LOCK 串行化每一次推理调用，把峰值内存
限制在「同时只处理一页」，也避免 RapidOCR 流水线的线程安全隐患。
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

# OCR 光栅化与限流参数。
OCR_DPI = 200            # pdftoppm 渲染扫描页的分辨率，200 DPI 在识别率与体积间较平衡
PAGE_TIMEOUT = 60        # 单页 pdftoppm 光栅化子进程超时（秒）
MAX_OCR_PAGES = 50       # 单个文档最多 OCR 的页数，防止超大扫描件长时间占用

# 可用性探测结果缓存：None 表示尚未探测。
_available: bool | None = None
_availability_hint: str | None = None

_ENGINE = None
_ENGINE_LOCK = threading.Lock()
_OCR_LOCK = threading.Lock()


class OcrUnavailableError(Exception):
    """OCR 前置条件缺失（如缺 pdftoppm）时抛出，供上层回退处理。"""


def is_available() -> bool:
    """探测 rapidocr 是否可用（结果缓存）。捕获所有异常——损坏的 onnxruntime
    wheel 可能在 import 时就崩溃，而不仅是 ImportError。"""
    global _available, _availability_hint
    if _available is None:
        try:
            from rapidocr_onnxruntime import RapidOCR  # noqa: F401
            _available = True
            _availability_hint = None
        except Exception as exc:  # noqa: BLE001 - 任何导入期异常都视为不可用
            _available = False
            _availability_hint = f"{type(exc).__name__}: {exc}"
    return _available


def availability_hint() -> str | None:
    """返回上次探测失败的原因（用于日志/状态提示）；可用时为 None。"""
    return _availability_hint


def _get_engine():
    """惰性构建单例 RapidOCR 引擎（模型加载耗时数秒）。"""
    global _ENGINE
    if _ENGINE is None:
        with _ENGINE_LOCK:
            if _ENGINE is None:
                from rapidocr_onnxruntime import RapidOCR
                _ENGINE = RapidOCR()
    return _ENGINE


def _run_ocr(image_path: Path) -> tuple[str, float | None]:
    """对单张图片执行识别，返回 (文本, 平均置信度)。空结果返回 ("", None)。"""
    engine = _get_engine()
    with _OCR_LOCK:
        result, _elapsed = engine(str(image_path))
    if not result:
        return "", None
    lines: list[str] = []
    scores: list[float] = []
    for item in result:
        # RapidOCR 每项形如 [box, text, score]
        text = item[1] if len(item) > 1 else ""
        if text:
            lines.append(str(text))
        if len(item) > 2:
            try:
                scores.append(float(item[2]))
            except (TypeError, ValueError):
                pass
    text = "\n".join(lines)
    confidence = sum(scores) / len(scores) if scores else None
    return text, confidence


def ocr_image(path: Path) -> tuple[str, float | None]:
    """识别一张图片文件，返回 (文本, 平均置信度)。"""
    return _run_ocr(path)


def ocr_pdf_pages(
    pdf_path: Path,
    page_numbers: list[int],
    dpi: int = OCR_DPI,
) -> dict[int, tuple[str, float | None]]:
    """对 PDF 指定页（1-based 物理页号）逐页光栅化后 OCR。

    返回 {页号: (文本, 置信度)}。单页光栅化/识别失败记为 ("", None)，不影响其余页。
    缺少 pdftoppm 时抛 OcrUnavailableError，供上层回退到 pdftotext 文本。
    """
    if not shutil.which("pdftoppm"):
        raise OcrUnavailableError("未找到 pdftoppm（poppler），无法将扫描页转图片进行 OCR")

    results: dict[int, tuple[str, float | None]] = {}
    for page_no in page_numbers:
        with tempfile.TemporaryDirectory(prefix="ocr_page_") as tmp:
            out_prefix = Path(tmp) / "page"
            try:
                proc = subprocess.run(
                    [
                        "pdftoppm",
                        "-f", str(page_no),
                        "-l", str(page_no),
                        "-r", str(dpi),
                        "-gray",
                        "-png",
                        str(pdf_path),
                        str(out_prefix),
                    ],
                    check=False,
                    capture_output=True,
                    timeout=PAGE_TIMEOUT,
                )
            except subprocess.TimeoutExpired:
                results[page_no] = ("", None)
                continue
            if proc.returncode != 0:
                results[page_no] = ("", None)
                continue
            images = sorted(Path(tmp).glob("page*.png"))
            if not images:
                results[page_no] = ("", None)
                continue
            try:
                results[page_no] = _run_ocr(images[0])
            except Exception:  # noqa: BLE001 - 单页识别失败不应中断整篇
                results[page_no] = ("", None)
    return results
