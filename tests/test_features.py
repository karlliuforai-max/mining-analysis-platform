"""探矿工作 / 矿脉分布 / 矿石品质字段的保存路径测试（不联网，直接喂合成 LLM 结果）。"""

import tempfile
import unittest
from pathlib import Path

from . import _path  # noqa: F401

import db
import analysis


class GeologySavePipelineTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        db.DATA_DIR = base
        db.UPLOAD_DIR = base / "uploads"
        db.REPORT_DIR = base / "reports"
        db.DB_PATH = base / "test.sqlite3"
        db.init_db()
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO projects (id,name,risk_level,status,created_at,updated_at) VALUES (?,?,?,?,?,?)",
                ("p1", "测试项目", "未评估", "draft", db.now(), db.now()),
            )

    def tearDown(self):
        self._tmp.cleanup()

    def test_save_exploration_works_veins_and_ore_quality(self):
        result = {
            "fields": [
                {"field_key": "hardness", "value": "莫氏 6 级"},
                {"field_key": "main_elements", "value": "SiO2 65%、Al2O3 18%"},
            ],
            "resources": [],
            "risks": [],
            "coordinate_geometries": [],
            "exploration_works": [
                {"work_type": "钻探", "workload": "1200米", "hole_count": "18个", "distribution": "100m 网度"},
                {"work_type": "槽探", "workload": "350m3"},
            ],
            "ore_veins": [
                {"vein_name": "V1", "strike": "NE45°", "resource_amount": "120万吨", "quality": "K2O 10%"},
            ],
        }
        stats = analysis._save_geology_ai_result("p1", result)
        self.assertEqual(stats["exploration_works"], 2)
        self.assertEqual(stats["ore_veins"], 1)

        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM exploration_works WHERE project_id='p1'").fetchone()[0], 2)
            self.assertEqual(conn.execute("SELECT count(*) FROM ore_veins WHERE project_id='p1'").fetchone()[0], 1)
            hardness = conn.execute("SELECT final_value FROM extracted_fields WHERE project_id='p1' AND field_key='hardness'").fetchone()
            elements = conn.execute("SELECT final_value FROM extracted_fields WHERE project_id='p1' AND field_key='main_elements'").fetchone()
        self.assertEqual(hardness["final_value"], "莫氏 6 级")
        self.assertEqual(elements["final_value"], "SiO2 65%、Al2O3 18%")

    def test_reanalysis_replaces_previous_records(self):
        analysis._save_geology_ai_result("p1", {"exploration_works": [{"work_type": "钻探"}], "ore_veins": []})
        analysis._save_geology_ai_result("p1", {"exploration_works": [], "ore_veins": [{"vein_name": "V2"}]})
        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM exploration_works WHERE project_id='p1'").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT count(*) FROM ore_veins WHERE project_id='p1'").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
