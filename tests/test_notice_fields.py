"""公告字段回填项目总览与分析字段的优先级测试。"""

import importlib
import tempfile
import unittest
from pathlib import Path

from . import _path  # noqa: F401


class NoticeFieldBackfillTests(unittest.TestCase):
    def setUp(self):
        import db
        import server

        self.db = importlib.reload(db)
        self.server = importlib.reload(server)
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.db.DATA_DIR = base
        self.db.UPLOAD_DIR = base / "uploads"
        self.db.REPORT_DIR = base / "reports"
        self.db.DB_PATH = base / "test.sqlite3"
        self.db.init_db()
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO projects (id,name,risk_level,status,created_at,updated_at) VALUES (?,?,?,?,?,?)",
                ("p1", "项目", "未评估", "draft", self.db.now(), self.db.now()),
            )

    def tearDown(self):
        self._tmp.cleanup()

    def test_notice_backfills_project_and_analysis_fields_when_empty(self):
        data = {
            "id": "n1",
            "url": "https://example.test/notice",
            "title": "公告标题",
            "mine_name": "公告矿山",
            "mineral_type": "建筑用砂",
            "right_type": "采矿权",
            "location": "四川省某地",
            "area": "0.12平方千米",
            "elevation": "+1000米至+900米",
            "reserve_summary": "资源量100万吨",
            "mining_method": "露天开采",
            "production_scale": "20万吨/年",
            "coordinates": "2000国家大地坐标。1:3468991.95,36450796.30;2:3469029.06,36450830.07;3:3469067.31,36450858.68",
        }
        with self.db.connect() as conn:
            self.server.update_project_from_notice(conn, "p1", data, self.db.now())
            project = conn.execute(
                "SELECT mine_name, mineral_type, right_type, location, area, resource_summary, mining_elevation FROM projects WHERE id='p1'"
            ).fetchone()
            fields = {
                row["field_key"]: row
                for row in conn.execute("SELECT field_key, final_value, updated_by, source_refs FROM extracted_fields WHERE project_id='p1'")
            }
            geom = conn.execute("SELECT source_type, normalized_coordinates FROM map_geometries WHERE project_id='p1'").fetchone()

        self.assertEqual(project["mine_name"], "公告矿山")
        self.assertEqual(project["mineral_type"], "建筑用砂")
        self.assertEqual(project["mining_elevation"], "+1000米至+900米")
        self.assertEqual(fields["mine_name"]["final_value"], "公告矿山")
        self.assertEqual(fields["resource_summary"]["final_value"], "资源量100万吨")
        self.assertEqual(fields["coordinate_system"]["final_value"], "CGCS2000")
        self.assertEqual(fields["mining_method"]["updated_by"], "notice")
        self.assertIn('"source_type": "notice"', fields["mine_name"]["source_refs"])
        self.assertEqual(geom["source_type"], "公告")
        self.assertIn('"points"', geom["normalized_coordinates"])

    def test_notice_does_not_override_document_or_user_fields(self):
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE projects SET mine_name = ?, mineral_type = ? WHERE id = ?",
                ("资料矿山", "资料矿种", "p1"),
            )
            conn.execute(
                """
                INSERT INTO extracted_fields (
                    id, project_id, module, field_key, field_label, ai_value, final_value,
                    confidence, source_refs, updated_by, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "field_doc",
                    "p1",
                    "right",
                    "mine_name",
                    "矿权名称",
                    "资料矿山",
                    "资料矿山",
                    0.9,
                    '[{"source_type": "document"}]',
                    "ai",
                    self.db.now(),
                ),
            )
            conn.execute(
                """
                INSERT INTO extracted_fields (
                    id, project_id, module, field_key, field_label, ai_value, user_value, final_value,
                    confidence, source_refs, updated_by, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "field_user",
                    "p1",
                    "right",
                    "location",
                    "矿权位置",
                    "资料位置",
                    "用户位置",
                    "用户位置",
                    0.9,
                    '[{"source_type": "document"}]',
                    "user",
                    self.db.now(),
                ),
            )

            self.server.update_project_from_notice(
                conn,
                "p1",
                {"mine_name": "公告矿山", "mineral_type": "公告矿种", "location": "公告位置"},
                self.db.now(),
            )
            project = conn.execute("SELECT mine_name, mineral_type FROM projects WHERE id='p1'").fetchone()
            rows = {
                row["field_key"]: row["final_value"]
                for row in conn.execute("SELECT field_key, final_value FROM extracted_fields WHERE project_id='p1'")
            }

        self.assertEqual(project["mine_name"], "资料矿山")
        self.assertEqual(project["mineral_type"], "资料矿种")
        self.assertEqual(rows["mine_name"], "资料矿山")
        self.assertEqual(rows["location"], "用户位置")


if __name__ == "__main__":
    unittest.main()
