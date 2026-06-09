"""数据库初始化、迁移与辅助函数测试（使用临时目录，不触碰真实数据）。"""

import importlib
import tempfile
import unittest
from pathlib import Path

from . import _path  # noqa: F401


class DbTests(unittest.TestCase):
    def setUp(self):
        import db
        self.db = importlib.reload(db)
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        # 把所有路径指向临时目录，避免污染 data/
        self.db.DATA_DIR = base
        self.db.UPLOAD_DIR = base / "uploads"
        self.db.REPORT_DIR = base / "reports"
        self.db.DB_PATH = base / "test.sqlite3"

    def tearDown(self):
        self._tmp.cleanup()

    def test_init_sets_version_wal_and_indexes(self):
        self.db.init_db()
        with self.db.connect() as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], self.db.SCHEMA_VERSION)
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal")
            indexes = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND name LIKE 'idx_%'")]
            self.assertEqual(len(indexes), len(self.db._INDEXES))

    def test_init_is_idempotent(self):
        self.db.init_db()
        self.db.init_db()  # 第二次不应抛错
        with self.db.connect() as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for expected in ("projects", "auction_notices", "jobs", "map_geometries"):
            self.assertIn(expected, tables)

    def test_update_project_fields_coalesce(self):
        self.db.init_db()
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO projects (id,name,mine_name,risk_level,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                ("p1", "项目", "旧矿名", "未评估", "draft", self.db.now(), self.db.now()),
            )
            # None 不覆盖，新值覆盖
            self.db.update_project_fields(conn, "p1", {"mine_name": None, "location": "四川"})
            row = conn.execute("SELECT mine_name, location FROM projects WHERE id='p1'").fetchone()
        self.assertEqual(row["mine_name"], "旧矿名")
        self.assertEqual(row["location"], "四川")

    def test_cleanup_jobs_keeps_recent(self):
        import jobs
        self.db.init_db()
        with self.db.connect() as conn:
            for i in range(10):
                conn.execute(
                    "INSERT INTO jobs (id, project_id, job_type, status, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                    (f"job_{i:03d}", "p", "t", "done", f"2026-06-09T00:00:{i:02d}", "x"),
                )
        deleted = jobs.cleanup_jobs(keep=3)
        with self.db.connect() as conn:
            remaining = [r[0] for r in conn.execute("SELECT id FROM jobs ORDER BY created_at DESC")]
        self.assertEqual(deleted, 7)
        self.assertEqual(remaining, ["job_009", "job_008", "job_007"])

    def test_update_project_fields_extra_assignments(self):
        self.db.init_db()
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO projects (id,name,risk_level,status,created_at,updated_at) VALUES (?,?,?,?,?,?)",
                ("p2", "项目", "未评估", "draft", self.db.now(), self.db.now()),
            )
            self.db.update_project_fields(
                conn, "p2", {"location": "云南"},
                extra_assignments=["risk_level = ?", "status = 'analyzed'"],
                extra_params=("高",),
            )
            row = conn.execute("SELECT risk_level, status FROM projects WHERE id='p2'").fetchone()
        self.assertEqual(row["risk_level"], "高")
        self.assertEqual(row["status"], "analyzed")


if __name__ == "__main__":
    unittest.main()
