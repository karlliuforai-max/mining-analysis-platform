"""核心纯函数单元测试。

这些逻辑（资源量分类、坐标判别、JSON 解析、规则抽取等）复杂且是业务核心，
但不依赖网络或 LLM，非常适合用单元测试守住回归。运行：

    python -m unittest discover -s tests
"""

import unittest

from . import _path  # noqa: F401 - 注入 app 到 sys.path

import analysis
import coordinates
import llm
import parsers
import rules_fallback
import schema


class ResourceCategoryTests(unittest.TestCase):
    def test_gbt_old_codes_map_to_new_levels(self):
        # GB/T 17766-1999 旧编码 → 2020 探明/控制/推断
        self.assertEqual(analysis._normalize_resource_category(None, "331"), "measured")
        self.assertEqual(analysis._normalize_resource_category(None, "121b"), "measured")
        self.assertEqual(analysis._normalize_resource_category(None, "332"), "controlled")
        self.assertEqual(analysis._normalize_resource_category(None, "122b"), "controlled")
        self.assertEqual(analysis._normalize_resource_category(None, "333"), "inferred")

    def test_chinese_labels_map(self):
        self.assertEqual(analysis._normalize_resource_category("探明"), "measured")
        self.assertEqual(analysis._normalize_resource_category("控制资源量"), "controlled")
        self.assertEqual(analysis._normalize_resource_category("推断"), "inferred")
        self.assertEqual(analysis._normalize_resource_category("合计"), "total")

    def test_unknown_falls_back(self):
        self.assertEqual(analysis._normalize_resource_category(None, None), "unknown")
        self.assertEqual(analysis._normalize_resource_category("某个奇怪类别"), "某个奇怪类别")


class RiskLevelTests(unittest.TestCase):
    def test_counts(self):
        self.assertEqual(analysis.risk_level_from_count(1, 0), "高")
        self.assertEqual(analysis.risk_level_from_count(0, 2), "中")
        self.assertEqual(analysis.risk_level_from_count(0, 1), "低")
        self.assertEqual(analysis.risk_level_from_count(0, 0), "未评估")

    def test_from_risk_items(self):
        risks = [{"level": "高"}, {"level": "中"}, {"level": "低"}]
        self.assertEqual(analysis._risk_level_from_risks(risks), "高")
        self.assertEqual(analysis._risk_level_from_risks([{"level": "中"}, {"level": "中"}]), "中")


class TextHelperTests(unittest.TestCase):
    def test_normalize_space(self):
        self.assertEqual(analysis.normalize_space("a　 b\n c"), "a b c")

    def test_first_match_returns_first(self):
        self.assertEqual(analysis.first_match("面积：12.5 km2", [r"面积[：:]\s*([0-9.]+)"]), "12.5")
        self.assertIsNone(analysis.first_match("无关文本", [r"面积[：:]\s*([0-9.]+)"]))

    def test_snippet(self):
        self.assertIsNone(analysis.snippet("abc", "xyz"))
        self.assertIn("关键词", analysis.snippet("前面 关键词 后面", "关键词"))


class RulesFallbackTests(unittest.TestCase):
    def test_extract_resources_levels_and_dedupe(self):
        text = "探明资源量 12.5 万吨 控制资源量 8 万吨 探明资源量 12.5 万吨"
        rows = rules_fallback.extract_resources(text)
        cats = sorted(r["resource_category"] for r in rows)
        self.assertEqual(cats, ["controlled", "measured"])  # 重复的探明被去重

    def test_extract_risks_keywords(self):
        risks = rules_fallback.extract_risks("有效期至2025年 林地范围 水文地质条件")
        types = {r["risk_type"] for r in risks}
        self.assertIn("权证风险", types)
        self.assertIn("土地林地风险", types)

    def test_field_defs_patterns_compile(self):
        import re
        for *_, patterns in rules_fallback.FIELD_DEFS:
            for pattern in patterns:
                re.compile(pattern)


class CoordinateTests(unittest.TestCase):
    def test_as_float(self):
        self.assertEqual(coordinates.as_float("1,234.5"), 1234.5)
        self.assertEqual(coordinates.as_float("X=103.25"), 103.25)
        self.assertIsNone(coordinates.as_float("无数字"))
        self.assertIsNone(coordinates.as_float(None))

    def test_lon_lat_predicate(self):
        self.assertTrue(coordinates.is_likely_lon_lat(103.5, 29.3))
        self.assertFalse(coordinates.is_likely_lon_lat(200, 29))
        self.assertFalse(coordinates.is_likely_lon_lat(103, 90))

    def test_projected_xy_predicate(self):
        self.assertTrue(coordinates.is_likely_projected_xy(3_200_000, 35_400_000))
        self.assertFalse(coordinates.is_likely_projected_xy(103, 29))

    def test_dms_to_decimal(self):
        self.assertAlmostEqual(coordinates.decimal_from_dms(30, 30, 0), 30.5)


class LLMJsonTests(unittest.TestCase):
    def test_plain_json(self):
        self.assertEqual(llm._extract_json('{"a": 1}'), {"a": 1})

    def test_code_fenced_json(self):
        self.assertEqual(llm._extract_json('```json\n{"a": 1}\n```'), {"a": 1})

    def test_json_embedded_in_prose(self):
        self.assertEqual(llm._extract_json('结果如下 {"a": 1} 完毕'), {"a": 1})

    def test_non_object_raises(self):
        with self.assertRaises(ValueError):
            llm._extract_json("[1, 2, 3]")


class ParserTests(unittest.TestCase):
    def test_clean_text(self):
        self.assertEqual(parsers.clean_text("a　\tb\n\n\n\nc"), "a b\n\nc")

    def test_decode_html_gbk(self):
        raw = "矿业".encode("gb18030")
        self.assertEqual(parsers.decode_html(raw, "text/html; charset=gb18030"), "矿业")

    def test_html_title(self):
        self.assertEqual(parsers.html_title("<html><title>公告 标题</title></html>"), "公告 标题")


class SchemaConsistencyTests(unittest.TestCase):
    def test_result_keys_subset_of_columns(self):
        self.assertTrue(set(schema.NOTICE_RESULT_KEYS).issubset(set(schema.AUCTION_NOTICE_COLUMNS)))

    def test_seed_fields_in_columns(self):
        self.assertTrue(set(schema.NOTICE_SEED_FIELDS).issubset(set(schema.AUCTION_NOTICE_COLUMNS)))

    def test_json_keys_are_ai_fields(self):
        self.assertTrue(schema.NOTICE_JSON_KEYS.issubset(set(schema.NOTICE_AI_FIELDS)))


if __name__ == "__main__":
    unittest.main()
