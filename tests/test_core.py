"""核心纯函数单元测试。

这些逻辑（资源量分类、坐标判别、JSON 解析、规则抽取等）复杂且是业务核心，
但不依赖网络或 LLM，非常适合用单元测试守住回归。运行：

    python -m unittest discover -s tests
"""

import tempfile
import unittest
from pathlib import Path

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

    def test_explicit_colon_projected_pairs_keep_all_points(self):
        text = (
            "2000国家大地坐标，共21个拐点，开采标高+540～+375m。"
            "1:3468991.95,36450796.30;2:3469029.06,36450830.07;"
            "3:3469067.31,36450858.68;4:3469151.46,36450686.88;"
            "5:3468977.13,36450555.64;6:3468813.55,36450658.67;"
            "7:3468749.16,36450631.19;8:3468752.06,36450392.07;"
            "9:3468716.76,36450382.02;10:3468710.65,36450372.30;"
            "11:3468694.59,36450367.75;12:3468684.67,36450372.89;"
            "13:3468627.77,36450356.69;14:3468376.08,36450378.69;"
            "15:3468290.67,36450556.44;16:3468399.48,36450615.71;"
            "17:3468558.93,36450687.39;18:3468718.88,36450763.89;"
            "19:3468773.99,36450675.42;20:3468816.92,36450689.22;"
            "21:3468893.59,36450721.64"
        )
        points = coordinates.parse_coordinate_text(text)
        self.assertEqual(len(points), 21)
        self.assertEqual(points[0]["id"], "1")
        self.assertAlmostEqual(points[0]["lon"], 107.48295054)
        self.assertTrue(points[0]["converted"])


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

    def test_sparse_notice_text_detects_shell_page(self):
        shell = "您现在的位置： 首页 > 交易信息详情页 项目名称： 项目编号： 招标组织形式："
        self.assertTrue(parsers.is_notice_text_too_sparse(shell))
        self.assertFalse(parsers.is_notice_text_too_sparse("采矿权挂牌出让公告，竞买保证金 200 万元。"))

    def test_fetch_notice_resolves_qh_dynamic_detail(self):
        original_url = "https://qhdzzbfw.gov.cn/ggzy/projectDetail.html?infoid=abc&categorynum=001005001"
        shell_html = """
        <html><title id="title"></title><body>
          <h1 id="mytitle"></h1><div id="categoryUl"></div>
          <div class="info-box">项目名称： 项目编号：</div>
        </body></html>
        """
        detail_json = """
        {
          "infoList": [{
            "visiturl": "/jyxx/001005/001005001/20260608/abc.html",
            "categorynum": "001005001",
            "infoid": "abc",
            "customtitle": "<font color='#0066FF'>[海西州·州本级]</font>青海省格尔木市采矿权挂牌出让公告",
            "title": "青海省格尔木市采矿权挂牌出让公告",
            "infodate": "2026-06-08"
          }]
        }
        """
        detail_html = """
        <html><title>交易公告-详情页</title><body>
          <div class="info xiangxiyekuang">
            <p>青海省格尔木市采矿权挂牌出让公告</p>
            <p>采矿权名称：青海省格尔木市格尔木南2号建筑用砂石矿。</p>
            <p>起始价：1540万元，竞买保证金：300万元。</p>
          </div>
        </body></html>
        """

        class FakeResponse:
            def __init__(self, body: str, content_type: str = "text/html; charset=utf-8"):
                self._body = body.encode("utf-8")
                self.headers = {"Content-Type": content_type}

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def read(self):
                return self._body

        def fake_urlopen(request, timeout=20):
            url = request.full_url
            if url == original_url:
                return FakeResponse(shell_html)
            if url == "https://qhdzzbfw.gov.cn/qhztbjson/getDetails/abc.json":
                return FakeResponse(detail_json, "application/json; charset=utf-8")
            if url == "https://qhdzzbfw.gov.cn/ggzy/jyxx/001005/001005001/20260608/abc.html":
                return FakeResponse(detail_html)
            raise AssertionError(f"unexpected URL: {url}")

        original_urlopen = parsers.urlopen
        parsers.urlopen = fake_urlopen
        try:
            with tempfile.TemporaryDirectory() as tmp:
                seed = parsers.fetch_notice(original_url, Path(tmp))
                saved_html = Path(seed["raw_html_path"]).read_text(encoding="utf-8")
        finally:
            parsers.urlopen = original_urlopen

        self.assertEqual(seed["title"], "[海西州·州本级] 青海省格尔木市采矿权挂牌出让公告")
        self.assertEqual(seed["publish_date"], "2026-06-08")
        self.assertIn("采矿权名称", seed["raw_text"])
        self.assertIn("竞买保证金", seed["raw_text"])
        self.assertIn("xiangxiyekuang", saved_html)


class SchemaConsistencyTests(unittest.TestCase):
    def test_result_keys_subset_of_columns(self):
        self.assertTrue(set(schema.NOTICE_RESULT_KEYS).issubset(set(schema.AUCTION_NOTICE_COLUMNS)))

    def test_seed_fields_in_columns(self):
        self.assertTrue(set(schema.NOTICE_SEED_FIELDS).issubset(set(schema.AUCTION_NOTICE_COLUMNS)))

    def test_json_keys_are_ai_fields(self):
        self.assertTrue(schema.NOTICE_JSON_KEYS.issubset(set(schema.NOTICE_AI_FIELDS)))


if __name__ == "__main__":
    unittest.main()
