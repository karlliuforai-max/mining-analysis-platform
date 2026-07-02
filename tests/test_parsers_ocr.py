"""OCR 集成的解析逻辑测试（不需要真的安装 rapidocr，用 monkeypatch 打桩）。

覆盖：图片分支在 OCR 未安装时降级为「需OCR」、图片识别成功落库、扫描页按物理页号
回填且页号对齐、confidences 与 pages 对应，以及 document_pages 表含 ocr_confidence 列。
"""

import importlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from . import _path  # noqa: F401 - 注入 app 到 sys.path

import ocr
import parsers


class ImageBranchTests(unittest.TestCase):
    def test_image_without_ocr_marks_ocr_required(self):
        with mock.patch.object(ocr, "is_available", return_value=False):
            result = parsers.parse_document(Path("/nonexistent/scan.png"), "scan.png")
        self.assertTrue(result["ocr_required"])
        self.assertIsNone(result["error"])
        self.assertEqual(result["pages"], [])
        self.assertEqual(result["confidences"], [])

    def test_image_with_ocr_returns_pages_and_confidence(self):
        with mock.patch.object(ocr, "is_available", return_value=True), \
             mock.patch.object(ocr, "ocr_image", return_value=("采矿权 试验样张", 0.93)):
            result = parsers.parse_document(Path("/nonexistent/scan.png"), "scan.png")
        self.assertFalse(result["ocr_required"])
        self.assertIsNone(result["error"])
        self.assertEqual(result["pages"], ["采矿权 试验样张"])
        self.assertEqual(result["confidences"], [0.93])

    def test_image_with_empty_ocr_reports_error(self):
        with mock.patch.object(ocr, "is_available", return_value=True), \
             mock.patch.object(ocr, "ocr_image", return_value=("", None)):
            result = parsers.parse_document(Path("/nonexistent/scan.png"), "scan.png")
        self.assertEqual(result["pages"], [])
        self.assertEqual(result["error"], "图片中未识别到文字")

    def test_unsupported_extension_still_reports(self):
        result = parsers.parse_document(Path("/nonexistent/x.zip"), "x.zip")
        self.assertIn("暂不支持", result["error"])
        self.assertEqual(result["confidences"], [])


class PdfOcrPageAlignmentTests(unittest.TestCase):
    """构造含空中间页的 3 页 pdftotext 输出，验证 OCR 按物理页号回填、页号不错位。"""

    def _fake_pdftotext(self, page_texts):
        joined = "\f".join(page_texts)

        def runner(cmd, *args, **kwargs):
            return mock.Mock(returncode=0, stdout=joined, stderr="")

        return runner

    def test_sparse_middle_page_ocr_backfilled(self):
        # 第 1、3 页有文本层，第 2 页为扫描空页（稀疏），应触发对第 2 页的 OCR。
        pages_in = ["第一页正文内容足够长以超过稀疏阈值" * 6, "  ", "第三页正文内容足够长以超过稀疏阈值" * 6]
        captured = {}

        def fake_ocr_pdf_pages(path, page_numbers, dpi=200):
            captured["page_numbers"] = page_numbers
            return {2: ("第二页OCR识别文本", 0.88)}

        with mock.patch.object(parsers.shutil, "which", return_value="/usr/bin/pdftotext"), \
             mock.patch.object(parsers.subprocess, "run", side_effect=self._fake_pdftotext(pages_in)), \
             mock.patch.object(ocr, "is_available", return_value=True), \
             mock.patch.object(ocr, "ocr_pdf_pages", side_effect=fake_ocr_pdf_pages):
            pages, confidences, ocr_required, error, note = parsers.parse_pdf(Path("/nonexistent/x.pdf"))

        # OCR 应只针对稀疏的第 2 页（物理页号，1-based）。
        self.assertEqual(captured["page_numbers"], [2])
        self.assertFalse(ocr_required)
        self.assertIsNone(error)
        self.assertEqual(len(pages), 3)
        self.assertEqual(pages[1], "第二页OCR识别文本")
        # 置信度与 pages 对应：只有第 2 页来自 OCR。
        self.assertEqual(confidences[0], None)
        self.assertEqual(confidences[1], 0.88)
        self.assertEqual(confidences[2], None)

    def test_sparse_pages_without_ocr_flags_required(self):
        pages_in = ["  ", "  "]  # 全是稀疏页，OCR 不可用
        with mock.patch.object(parsers.shutil, "which", return_value="/usr/bin/pdftotext"), \
             mock.patch.object(parsers.subprocess, "run", side_effect=self._fake_pdftotext(pages_in)), \
             mock.patch.object(ocr, "is_available", return_value=False):
            pages, confidences, ocr_required, error, note = parsers.parse_pdf(Path("/nonexistent/x.pdf"))
        self.assertTrue(ocr_required)
        self.assertEqual(pages, [])  # 空页被过滤

    def test_pdftoppm_missing_falls_back_with_note(self):
        pages_in = ["  ", "  "]
        with mock.patch.object(parsers.shutil, "which", return_value="/usr/bin/pdftotext"), \
             mock.patch.object(parsers.subprocess, "run", side_effect=self._fake_pdftotext(pages_in)), \
             mock.patch.object(ocr, "is_available", return_value=True), \
             mock.patch.object(ocr, "ocr_pdf_pages", side_effect=ocr.OcrUnavailableError("未找到 pdftoppm")):
            pages, confidences, ocr_required, error, note = parsers.parse_pdf(Path("/nonexistent/x.pdf"))
        self.assertIsNone(error)          # 缺 pdftoppm 是软提示，不是硬失败
        self.assertIn("pdftoppm", note)
        self.assertTrue(ocr_required)


class DocumentPagesSchemaTests(unittest.TestCase):
    def test_ocr_confidence_column_exists(self):
        import db
        db = importlib.reload(db)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db.DATA_DIR = base
            db.UPLOAD_DIR = base / "uploads"
            db.REPORT_DIR = base / "reports"
            db.DB_PATH = base / "test.sqlite3"
            db.init_db()
            with db.connect() as conn:
                cols = {r["name"] for r in conn.execute("PRAGMA table_info(document_pages)")}
        self.assertIn("ocr_confidence", cols)


if __name__ == "__main__":
    unittest.main()
