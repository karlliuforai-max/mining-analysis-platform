from __future__ import annotations

import os
import json
import re
from typing import Any

try:
    from .coordinates import coordinate_sources_to_geometries, normalize_coordinate_geometries, select_preferred_geometries
    from .db import connect, new_id, now, replace_project_map_geometries, replace_project_resources, upsert_field
    from .llm import call_deepseek_json
except ImportError:
    from coordinates import coordinate_sources_to_geometries, normalize_coordinate_geometries, select_preferred_geometries
    from db import connect, new_id, now, replace_project_map_geometries, replace_project_resources, upsert_field
    from llm import call_deepseek_json


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u3000", " ")).strip()


def first_match(text: str, patterns: list[str]) -> str | None:
    for pattern in patterns:
        match = re.search(pattern, text, re.I | re.S)
        if match:
            value = normalize_space(match.group(1))
            return value[:500] if value else None
    return None


def snippet(text: str, keyword: str, size: int = 180) -> str | None:
    idx = text.find(keyword)
    if idx < 0:
        return None
    start = max(0, idx - size)
    end = min(len(text), idx + size)
    return normalize_space(text[start:end])


FIELD_DEFS = [
    (
        "report",
        "report_name",
        "报告名称",
        [
            r"([\u4e00-\u9fa5A-Za-z0-9（）()《》\-—·\s]{4,80}(?:资源量核实报告|储量核实报告|开发利用方案|勘探报告|详查报告|普查报告))",
        ],
    ),
    ("report", "compiler", "编制单位", [r"报告编制单位\s*[：:]\s*([^\n\r。；;]{2,80})", r"编制单位\s*[：:]\s*([^\n\r。；;]{2,80})"]),
    ("report", "client", "委托单位", [r"委托\s*([^\n\r，。；;]{2,80})\s*(?:对|开展|编制)", r"报告提交单位\s*[：:]\s*([^\n\r。；;]{2,80})"]),
    ("report", "report_date", "编制日期", [r"((?:二[〇零]二[一二三四五六七八九十]|20\d{2})\s*年\s*[一二三四五六七八九十\d]{1,2}\s*月)"]),
    ("right", "mine_name", "矿权名称", [r"矿山名称\s*[：:]\s*([^\n\r。；;]{2,80})", r"矿权名称\s*[：:]\s*([^\n\r。；;]{2,80})", r"([\u4e00-\u9fa5A-Za-z0-9（）()·\-]{2,60}矿)"]),
    ("right", "location", "矿权位置", [r"矿山位于\s*([^\n\r。；;]{2,140})", r"地理位置\s*[：:]\s*([^\n\r。；;]{2,100})"]),
    ("right", "exploration_level", "勘查程度", [r"(?:勘查程度|勘查阶段|工作程度|地质工作程度)\s*[：: ]*\s*(预查|普查|详查|勘探)", r"(预查|普查|详查|勘探)(?:阶段|工作区|工作程度)?"]),
    ("right", "right_type", "矿权类型", [r"(探矿权|采矿权)"]),
    ("right", "right_no", "矿权编号", [r"(?:采矿许可证|许可证|矿权编号|证号)\s*[，,:： ]+\s*([A-Z0-9]{8,})"]),
    ("right", "valid_until", "矿权有效期", [r"有效期限?\s*[：: ]*\s*([^。；;\n\r]{6,80})", r"有效期至\s*([0-9]{4}\s*年\s*[0-9]{1,2}\s*月\s*[0-9]{1,2}\s*日)"]),
    ("right", "area", "矿区面积", [r"矿区面积\s*[：: ]+\s*([0-9.]+\s*(?:km2|平方千米|平方公里))", r"面积\s*[：:]\s*([0-9.]+\s*(?:km2|平方千米|平方公里))"]),
    ("right", "mining_elevation", "采高范围", [r"(?:开采标高|采高范围|开采深度|标高范围)\s*[：: ]*\s*([^。；;\n\r]{2,100})"]),
    ("right", "coordinates", "矿区拐点坐标", [r"((?:拐点|矿区范围|范围坐标|坐标表)[^。；;]{20,1200})"]),
    ("right", "coordinate_system", "坐标系统", [r"((?:2000国家大地坐标系|西安80坐标系|北京54坐标系|CGCS\s*2000|WGS\s*84|经纬度坐标)[^。；;]{0,80})"]),
    ("resource", "mineral_type", "矿种", [r"开采主矿种\s*([^\n\r。；;]{1,40})", r"开采矿种\s*[：:]\s*([^\n\r。；;]{1,40})", r"矿种\s*[：:]\s*([^\n\r。；;]{1,40})"]),
    ("resource", "resource_summary", "保有资源量摘要", [r"((?:保有|查明|探明|控制|推断|合计)[^。；;]{10,260}(?:万吨|千吨|万m3|万立方米))"]),
    ("ore_quality", "average_grade", "平均品位", [r"(?:平均品位|品位)\s*[：: ]*\s*([^。；;\n\r]{2,80})"]),
    ("development", "mining_method", "开采方式", [r"开采方式\s*[：: ]+\s*(露天\+地下|露天开采|地下开采|露天|地下)", r"(露天开采|地下开采)"]),
    ("development", "production_scale", "生产规模", [r"生产规模\s*[：: ]+\s*([0-9.]+\s*万?[吨立方米m3]+/?年)", r"拟建设生产规模[^0-9]{0,20}([0-9.]+\s*万?[吨立方米m3]+/?年)"]),
    ("development", "service_life", "服务年限", [r"服务年限\s*[：: ]*\s*([0-9.]+\s*年)"]),
    ("development", "recoverable_reserve", "可采储量", [r"可采储量\s*[：: ]*\s*([0-9.]+\s*(?:万吨|千吨|万m3|万立方米))"]),
    ("processing", "processing_method", "选矿工艺", [r"(?:选矿工艺|选矿方法|加工技术性能)\s*[：: ]*\s*([^。；;\n\r]{4,160})"]),
    ("hydrogeo", "hydrogeology", "水文地质条件", [r"水文地质条件\s*[：: ]*\s*([^。；;\n\r]{4,180})"]),
    ("hydrogeo", "engineering_geology", "工程地质条件", [r"工程地质条件\s*[：: ]*\s*([^。；;\n\r]{4,180})"]),
    ("hydrogeo", "environmental_geology", "环境地质条件", [r"环境地质条件\s*[：: ]*\s*([^。；;\n\r]{4,180})"]),
]


def collect_project_text(project_id: str) -> str:
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT p.text
            FROM document_pages p
            JOIN project_files f ON f.id = p.file_id
            WHERE f.project_id = ?
            ORDER BY f.created_at, p.page_number
            """,
            (project_id,),
        ).fetchall()
    return "\n".join(row["text"] for row in rows)


def _coordinate_system(text: str) -> str | None:
    match = re.search(
        r"(2000\s*国家大地坐标系|CGCS\s*2000|1980\s*西安坐标系|西安\s*80\s*坐标系|1954\s*北京坐标系|北京\s*54\s*坐标系|WGS\s*84|经纬度坐标)",
        text,
        re.I,
    )
    return normalize_space(match.group(1)) if match else None


def _coordinate_score(text: str) -> int:
    score = len(re.findall(r"-?\d+(?:\.\d+)?", text))
    if re.search(r"2000\s*国家大地坐标系|CGCS\s*2000", text, re.I):
        score += 160
    if re.search(r"采矿权坐标|采矿权拐点|采矿权范围|采矿权.*坐标|矿区范围由\s*\d+\s*个拐点", text):
        score += 260
    if re.search(r"现持有|当前|最新|新采矿许可证|换发采矿|采矿许可证|有效期限|本次为采矿证延续", text):
        score += 120
    if re.search(r"矿区范围由\s*\d+\s*个拐点|矿区范围拐点坐标", text):
        score += 60
    years = [int(value) for value in re.findall(r"(?:19|20)\d{2}", text)]
    if years:
        score += min(max(years) - 1900, 140)
    if re.search(r"资源量估算范围|保有资源量估算范围|储量估算|中心点坐标|地理极值", text):
        score -= 420
    if re.search(r"探矿权|勘查区|详查|延伸详查", text):
        score -= 220
    if re.search(r"原矿区|原采矿权|历史|1954\s*北京|北京\s*54|1980\s*西安|西安\s*80", text):
        score -= 260
    if re.search(r"1954\s*北京|北京\s*54|1980\s*西安|西安\s*80", text):
        score -= 20
    if "拐点" in text:
        score += 20
    return score


def _clean_coordinate_text(text: str) -> str:
    lines = [normalize_space(line) for line in text.splitlines() if normalize_space(line)]
    first_table_line = -1
    for index, line in enumerate(lines):
        if re.search(r"拐点号|序号\s*[| ]+X|X\s*[（(]?m[）)]?\s*[| ]+Y|坐标表", line, re.I):
            first_table_line = index
            break
    if first_table_line > 0:
        previous_line = lines[first_table_line - 1]
        title_line = first_table_line - 1 if "坐标" in previous_line or (re.search(r"表\s*\d", previous_line) and len(previous_line) <= 80) else first_table_line
        lines = lines[title_line:]
    trimmed: list[str] = []
    numeric_values_seen = 0
    for line in lines:
        nums = re.findall(r"-?\d+(?:\.\d+)?", line)
        is_header = bool(re.search(r"坐标|拐点|编号|经度|纬度|X\s*[（(]?m|Y\s*[（(]?m|国家大地|CGCS|西安|北京", line, re.I))
        is_mostly_numeric = bool(nums) and len(re.sub(r"[-\d.\s|,，°′'’″\"()（）mXYxy]+", "", line)) <= 8
        if numeric_values_seen >= 6 and not is_header and not is_mostly_numeric:
            break
        trimmed.append(line)
        numeric_values_seen += len(nums)
    if trimmed:
        lines = trimmed
    last_coord_line = -1
    for index, line in enumerate(lines):
        nums = [float(item) for item in re.findall(r"-?\d+(?:\.\d+)?", line)]
        for left, right in zip(nums, nums[1:]):
            if 1500000 <= left <= 6000000 and 10000000 <= right <= 50000000:
                last_coord_line = index
                break
    if last_coord_line >= 0:
        lines = lines[: last_coord_line + 1]
    return "\n".join(lines)[:1800]


def _coordinate_sources_from_rows(rows: list[Any], limit: int = 6) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        text = str(row["text"] or "")
        if not re.search(r"坐标|拐点|矿区范围", text):
            continue
        marker = r"拐点坐标|范围坐标|坐标表|坐标一览表|矿山直角坐标|中心点坐标|采矿权坐标|采矿权.*坐标|探矿权.*坐标"
        for match in re.finditer(rf"(?:表\s*\d[-\d]*\s*)?[\s\S]{{0,160}}(?:{marker})[\s\S]{{0,1800}}", text):
            raw = _clean_coordinate_text(match.group(0))
            if len(re.findall(r"-?\d+(?:\.\d+)?", raw)) < 4:
                continue
            key = re.sub(r"\s+", "", raw[:500])
            if key in seen:
                continue
            seen.add(key)
            candidates.append(
                {
                    "file_name": row["file_name"],
                    "page_number": row["page_number"],
                    "title": first_match(raw, [r"(表\s*\d[-\d]*\s*[^\n]{0,80}(?:坐标|范围)[^\n]{0,80})", r"((?:采矿权|探矿权|矿区范围)[^\n]{0,40}坐标[^\n]{0,40})"]) or "资料坐标",
                    "coordinate_system": _coordinate_system(raw),
                    "raw_coordinates": raw,
                    "score": _coordinate_score(raw),
                }
            )
    candidates.sort(key=lambda item: item["score"], reverse=True)
    for index, item in enumerate(candidates[:limit], start=1):
        item["id"] = f"doccoord_{index}"
        item.pop("score", None)
    return candidates[:limit]


def extract_project_coordinate_sources(project_id: str, conn: Any | None = None, limit: int = 6) -> list[dict[str, Any]]:
    sql = """
        SELECT f.file_name, p.page_number, p.text
        FROM document_pages p
        JOIN project_files f ON f.id = p.file_id
        WHERE f.project_id = ?
          AND (p.text LIKE '%坐标%' OR p.text LIKE '%拐点%' OR p.text LIKE '%矿区范围%')
        ORDER BY f.created_at, p.page_number
    """
    if conn is not None:
        return _coordinate_sources_from_rows(conn.execute(sql, (project_id,)).fetchall(), limit)
    with connect() as active_conn:
        return _coordinate_sources_from_rows(active_conn.execute(sql, (project_id,)).fetchall(), limit)


def upsert_project_coordinate_fields(
    conn: Any,
    project_id: str,
    *,
    update_coordinates: bool = True,
    update_coordinate_system: bool = True,
) -> int:
    sources = extract_project_coordinate_sources(project_id, conn, limit=1)
    if not sources:
        return 0
    source = sources[0]
    refs = [{"file": source.get("file_name"), "page": source.get("page_number"), "quote": source.get("raw_coordinates")}]
    if update_coordinates:
        upsert_field(conn, project_id, "right", "coordinates", "矿区拐点坐标", source.get("raw_coordinates"), 0.72, refs)
    if update_coordinate_system and source.get("coordinate_system"):
        upsert_field(conn, project_id, "right", "coordinate_system", "坐标系统", source.get("coordinate_system"), 0.72, refs)
    return 1


def save_project_map_geometries(
    conn: Any,
    project_id: str,
    ai_coordinate_geometries: Any = None,
    document_sources: list[dict[str, Any]] | None = None,
) -> int:
    geometries = normalize_coordinate_geometries(ai_coordinate_geometries)
    geometries = select_preferred_geometries(geometries)
    has_drawable_geometry = any(
        (item.get("normalized_coordinates") or {}).get("points")
        for item in geometries
    )
    if not has_drawable_geometry:
        if document_sources is None:
            document_sources = extract_project_coordinate_sources(project_id, conn, limit=12)
        geometries = coordinate_sources_to_geometries(document_sources)
    replace_project_map_geometries(conn, project_id, geometries)
    return len(geometries)


def extract_resources(text: str) -> list[dict[str, Any]]:
    compact = normalize_space(text)
    mineral = first_match(compact, [r"开采主矿种\s*([^\s，。；;]{1,20})", r"开采矿种\s*[：:]\s*([^\s，。；;]{1,20})", r"矿种\s*[：:]\s*([^\s，。；;]{1,20})"])
    resources: list[dict[str, Any]] = []
    patterns = [
        ("measured", "探明资源量", r"探明资源量\s*([0-9.]+)\s*(万吨|千吨|万m3|万立方米)?"),
        ("controlled", "控制资源量", r"控制资源量\s*([0-9.]+)\s*(万吨|千吨|万m3|万立方米)?"),
        ("inferred", "推断资源量", r"推断资源量\s*([0-9.]+)\s*(万吨|千吨|万m3|万立方米)?"),
        ("total", "合计资源量", r"合计(?:资源量)?\s*([0-9.]+)\s*(万吨|千吨|万m3|万立方米)?"),
        ("measured", "331", r"331[）)]?\s*([0-9.]+)\s*(万吨|千吨|万m3|万立方米)?"),
        ("controlled", "332", r"332[）)]?\s*([0-9.]+)\s*(万吨|千吨|万m3|万立方米)?"),
        ("controlled", "122b", r"122b[）)]?\s*([0-9.]+)\s*(万吨|千吨|万m3|万立方米)?"),
        ("inferred", "333", r"333[）)]?\s*([0-9.]+)\s*(万吨|千吨|万m3|万立方米)?"),
    ]
    seen: set[tuple[str, str, str]] = set()
    for category, code, pattern in patterns:
        for match in re.finditer(pattern, compact):
            amount = match.group(1)
            unit = match.group(2) or ""
            key = (category, code, amount)
            if key in seen:
                continue
            seen.add(key)
            resources.append(
                {
                    "mineral_name": mineral,
                    "resource_category": category,
                    "resource_code": code,
                    "ore_amount": f"{amount}{unit}".strip(),
                    "unit": unit,
                    "data_scope": "保有" if "保有" in compact[max(0, match.start() - 80): match.start() + 80] else None,
                    "source_refs": [{"quote": normalize_space(compact[max(0, match.start() - 120): match.end() + 120])}],
                }
            )
    return resources[:20]


def risk_level_from_count(high: int, medium: int) -> str:
    if high > 0:
        return "高"
    if medium >= 2:
        return "中"
    if medium == 1:
        return "低"
    return "未评估"


def extract_risks(text: str) -> list[dict[str, str]]:
    compact = normalize_space(text)
    rules = [
        ("权证风险", "矿权有效期可能已临近或过期", "高", "有效期至", "核查采矿许可证/探矿权证最新有效期及延续办理状态。"),
        ("地灾风险", "资料出现滑塌、边坡或地质灾害相关描述", "高", "滑塌", "核查边坡治理、地灾评估和安全生产条件。"),
        ("工程风险", "资料出现边坡稳定性相关描述", "中", "边坡", "复核露天开采台阶参数、最终边坡角和治理工程量。"),
        ("土地林地风险", "资料出现林地或土地相关约束", "中", "林地", "核查林地审批、土地使用、补偿和复垦义务。"),
        ("环保风险", "资料出现生态或复垦要求", "中", "复垦", "核查矿山地质环境保护与土地复垦方案及基金缴存要求。"),
        ("水文风险", "资料出现水文地质相关内容", "低", "水文地质", "关注矿坑排水、地下水影响和汛期排水条件。"),
        ("资料风险", "资料可能包含扫描版或关键表格，需人工复核", "中", "资源量估算", "重点复核资源量估算表、品位、单位和资源量口径。"),
    ]
    risks: list[dict[str, str]] = []
    for risk_type, title, level, keyword, suggestion in rules:
        evidence = snippet(compact, keyword)
        if evidence:
            risks.append(
                {
                    "risk_type": risk_type,
                    "title": title,
                    "level": level,
                    "description": evidence,
                    "evidence": evidence,
                    "suggestion": suggestion,
                }
            )
    return risks


def ai_context(text: str, max_chars: int = 90000) -> str:
    compact = normalize_space(text)
    if len(compact) <= max_chars:
        return compact
    keywords = [
        "报告名称", "编制单位", "矿权", "采矿许可证", "探矿权", "矿种", "资源量",
        "勘查程度", "勘查阶段", "预查", "普查", "详查", "勘探", "有效期", "有效期限",
        "拐点", "坐标", "矿区范围", "范围坐标", "2000国家大地坐标系", "CGCS2000",
        "探明资源量", "控制资源量", "推断资源量", "保有资源量", "矿体", "品位",
        "开采方式", "开采标高", "采高范围", "生产规模", "服务年限", "水文地质", "工程地质", "环境地质",
        "选矿", "加工技术性能",
        "风险", "结论", "建议",
    ]
    parts = [compact[:18000]]
    used: list[tuple[int, int]] = [(0, 18000)]
    for keyword in keywords:
        for match in re.finditer(re.escape(keyword), compact):
            start = max(0, match.start() - 1800)
            end = min(len(compact), match.end() + 3200)
            if any(abs(start - old_start) < 1200 for old_start, _ in used):
                continue
            parts.append(compact[start:end])
            used.append((start, end))
            if sum(len(item) for item in parts) >= max_chars:
                return "\n\n--- 资料片段 ---\n\n".join(parts)[:max_chars]
    return "\n\n--- 资料片段 ---\n\n".join(parts)[:max_chars]


EXPECTED_FIELDS = [
    ("report", "report_name", "报告名称"),
    ("report", "compiler", "编制单位"),
    ("report", "client", "委托单位"),
    ("report", "report_date", "编制日期"),
    ("right", "mine_name", "矿权名称"),
    ("right", "location", "矿权位置"),
    ("right", "exploration_level", "勘查程度"),
    ("right", "right_type", "矿权类型"),
    ("right", "right_no", "矿权编号"),
    ("right", "valid_until", "矿权有效期"),
    ("right", "area", "矿区面积"),
    ("right", "mining_elevation", "采高范围"),
    ("right", "coordinates", "矿区拐点坐标"),
    ("right", "coordinate_system", "坐标系统"),
    ("resource", "mineral_type", "矿种"),
    ("resource", "resource_summary", "保有资源量摘要"),
    ("ore_quality", "average_grade", "平均品位"),
    ("development", "mining_method", "开采方式"),
    ("development", "production_scale", "生产规模"),
    ("development", "service_life", "服务年限"),
    ("development", "recoverable_reserve", "可采储量"),
    ("processing", "processing_method", "选矿工艺"),
    ("hydrogeo", "hydrogeology", "水文地质条件"),
    ("hydrogeo", "engineering_geology", "工程地质条件"),
    ("hydrogeo", "environmental_geology", "环境地质条件"),
]


def geology_prompt(text: str) -> tuple[str, str]:
    system = (
        "你是严谨的矿业资料分析专家。你必须只根据用户提供的资料抽取信息，"
        "不知道就填 null，绝不编造。输出必须是合法 JSON，不要 Markdown。"
    )
    fields = [
        {"module": module, "field_key": key, "field_label": label}
        for module, key, label in EXPECTED_FIELDS
    ]
    user = f"""
请从以下矿业资料中抽取结构化信息。必须返回 JSON 对象，格式如下：

{{
  "fields": [
    {{
      "module": "report|right|resource|development",
      "field_key": "字段英文键",
      "field_label": "字段中文名",
      "value": "抽取值或 null",
      "confidence": 0.0,
      "source_quote": "支持该字段的原文短句；没有则为空字符串"
    }}
  ],
  "resources": [
    {{
      "mineral_name": "完整矿种名，例如 长石、金矿、铜矿；没有则 null",
      "resource_category": "measured|controlled|inferred|total，对应最新 GB/T 17766-2020 的探明/控制/推断/合计",
      "resource_code": "原文编码，例如 331/332/333/111/121/122b/探明资源量等；没有则 null",
      "ore_amount": "最新保有资源量或矿石量，带单位；没有则 null",
      "metal_amount": "金属量，带单位；没有则 null",
      "mineral_amount": "矿物量，带单位；没有则 null",
      "grade": "品位，带单位；没有则 null",
      "unit": "资源量主单位；没有则 null",
      "resource_scope": "资源量统计范围，例如 采矿权范围内/矿区范围内/全矿区范围内/估算范围；没有则 null",
      "data_scope": "必须优先填 保有；仅在原文没有保有口径时填 累计查明/动用/设计利用/可采/其他",
      "source_quote": "支持该资源量的原文短句"
    }}
  ],
  "coordinate_geometries": [
    {{
      "name": "坐标组名称，例如 采矿权范围/矿区范围/勘查区块/中心点；没有则填 资料坐标",
      "geometry_type": "polygon|point|polyline|raw_coordinate_table",
      "coordinate_system": "WGS84|CGCS2000|2000国家大地坐标系|西安80|北京54|其他；无法判断则 null",
      "coordinate_format": "lonlat_decimal|lonlat_dms|projected_xy|mixed|unknown",
      "axis_order": "lon,lat|lat,lon|x,y|y,x；无法判断则 null",
      "raw_coordinates": "坐标表原文或压缩后的逐行坐标，必须保留点号和原始数值",
      "points": [
        {{
          "id": "点号，例如 1、2、J1",
          "lon": "经度；仅经纬度资料有此项，否则 null",
          "lat": "纬度；仅经纬度资料有此项，否则 null",
          "x": "平面坐标 X/纵坐标/北坐标；仅 2000/西安80/北京54 等投影坐标有此项，否则 null",
          "y": "平面坐标 Y/横坐标/东坐标；若带 3 度或 6 度带号也要完整保留，例如 35412345.67",
          "source_quote": "该点所在原文行"
        }}
      ],
      "source_quote": "支持该坐标组的原文片段"
    }}
  ],
  "risks": [
    {{
      "risk_type": "权证风险|资源量风险|技术风险|环保风险|土地林地风险|社会风险|经济风险|资料风险|其他",
      "title": "风险标题",
      "level": "高|中|低",
      "description": "风险说明",
      "evidence": "原文依据",
      "suggestion": "建议核查事项"
    }}
  ]
}}

字段清单必须尽量覆盖以下字段；未找到也要返回 value 为 null：
{fields}

资源量分类规则：
- 只抽取最新一次报告或最新矿权口径下的“保有资源量”；历史消耗、累计查明、设计利用、可采储量只在没有保有口径时补充。
- 资源量必须按探明、控制、推断、合计拆分为多条 resources；每一级资源量都要尽量提取资源量/矿石量、品位、金属量或矿物量。
- 每条 resources 必须填写 resource_scope，用来区分“采矿权范围内”“矿区范围内”“全矿区范围内”“资源量估算范围”等不同统计范围；如果同时出现全矿区和采矿权范围，总览优先采用采矿权范围内的最新保有资源量。
- 出现旧 GB/T 17766-1999 编码时，按地质可靠程度对照到 GB/T 17766-2020：331/111/111b/121/121b 计入 measured（探明资源量），332/122/122b 计入 controlled（控制资源量），333 计入 inferred（推断资源量），合计或总计计入 total。
- 不要把 334? 预测资源量计入保有资源量合计，除非原文明确把它纳入最新保有总量。

勘查程度抽取规则：
- 必须查找“预查、普查、详查、勘探”及“勘查程度、勘查阶段、工作程度、地质工作程度”等表述。
- 如果报告名称或章节标题包含“详查报告、勘探报告、普查报告、预查报告”，也可作为勘查程度依据，但 source_quote 要保留原文。

坐标抽取规则：
- 如果资料中有矿区范围、拐点坐标、勘查区块坐标、开采范围坐标表，必须抽取到“矿区拐点坐标”。
- 坐标值必须保留原文顺序、点号、经纬度/XY 数值和单位，不要改写或省略。
- 如果资料明示坐标系统，例如 2000 国家大地坐标系、CGCS2000、WGS84、西安80、北京54，也必须抽取到“坐标系统”。
- 若坐标是经纬度，优先保留为“点号,经度,纬度”的紧凑格式；若是平面坐标，保留原文表格摘要。
- 同时必须填写 coordinate_geometries。经纬度坐标填 lon/lat；2000 国家大地坐标、CGCS2000、西安80、北京54 等平面坐标填 x/y，并保留完整带号 Y 值。
- 如果表头写的是“X Y”，按 x/y 填；如果表头写的是“Y X”，必须在 axis_order 中写 y,x，避免横纵坐标颠倒。
- 如果只有坐标表但暂时无法判断坐标系，也要返回 raw_coordinates 和 points 原始 x/y，coordinate_system 填 null，不要臆造经纬度。

资料内容：
{ai_context(text)}
"""
    return system, user


def _float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _source_refs(item: dict[str, Any]) -> list[dict[str, Any]]:
    refs = item.get("source_refs")
    if isinstance(refs, list):
        return refs
    quote = item.get("source_quote") or item.get("evidence")
    return [{"quote": str(quote)}] if quote else []


def _normalize_resource_category(value: Any, code: Any = None) -> str:
    text = str(value or "").strip().lower()
    code_text = str(code or "").strip().lower().replace("（", "(").replace("）", ")")
    code_token = re.sub(r"[^0-9a-z?]+", "", code_text)
    code_mapping = {
        "331": "measured",
        "111": "measured",
        "111b": "measured",
        "121": "measured",
        "121b": "measured",
        "332": "controlled",
        "122": "controlled",
        "122b": "controlled",
        "333": "inferred",
    }
    if code_token in code_mapping:
        return code_mapping[code_token]
    mapping = {
        "推断": "inferred",
        "推断资源量": "inferred",
        "333": "inferred",
        "inferred": "inferred",
        "控制": "controlled",
        "控制资源量": "controlled",
        "332": "controlled",
        "122": "controlled",
        "122b": "controlled",
        "controlled": "controlled",
        "探明": "measured",
        "探明资源量": "measured",
        "331": "measured",
        "111": "measured",
        "111b": "measured",
        "121": "measured",
        "121b": "measured",
        "measured": "measured",
        "总计": "total",
        "合计": "total",
        "合计资源量": "total",
        "total": "total",
    }
    return mapping.get(text, text or "unknown")


def _risk_level_from_risks(risks: list[dict[str, Any]]) -> str:
    high = sum(1 for item in risks if item.get("level") == "高")
    medium = sum(1 for item in risks if item.get("level") == "中")
    return risk_level_from_count(high, medium)


def _save_geology_ai_result(project_id: str, result: dict[str, Any]) -> dict[str, int]:
    fields = result.get("fields")
    resources = result.get("resources")
    risks = result.get("risks")
    coordinate_geometries = result.get("coordinate_geometries")
    if not isinstance(fields, list):
        fields = []
    if not isinstance(resources, list):
        resources = []
    if not isinstance(risks, list):
        risks = []
    if not isinstance(coordinate_geometries, list):
        coordinate_geometries = []

    expected_by_key = {key: (module, label) for module, key, label in EXPECTED_FIELDS}
    seen_keys: set[str] = set()
    non_empty_keys: set[str] = set()
    normalized_resources: list[dict[str, Any]] = []
    stamp = now()

    with connect() as conn:
        for item in fields:
            if not isinstance(item, dict):
                continue
            key = str(item.get("field_key") or "").strip()
            if not key:
                continue
            module, label = expected_by_key.get(
                key,
                (str(item.get("module") or "ai"), str(item.get("field_label") or key)),
            )
            value = item.get("value")
            if value == "":
                value = None
            seen_keys.add(key)
            if value is not None:
                non_empty_keys.add(key)
            upsert_field(
                conn,
                project_id,
                module,
                key,
                label,
                None if value is None else str(value),
                max(0.0, min(1.0, _float(item.get("confidence"), 0.75))),
                _source_refs(item),
            )

        for module, key, label in EXPECTED_FIELDS:
            if key not in seen_keys:
                upsert_field(conn, project_id, module, key, label, None, 0.0, [])
        document_coordinate_sources = extract_project_coordinate_sources(project_id, conn, limit=12)
        if "coordinates" not in non_empty_keys or "coordinate_system" not in non_empty_keys:
            upsert_project_coordinate_fields(
                conn,
                project_id,
                update_coordinates="coordinates" not in non_empty_keys,
                update_coordinate_system="coordinate_system" not in non_empty_keys,
            )
        geometry_count = save_project_map_geometries(conn, project_id, coordinate_geometries, document_coordinate_sources)

        for item in resources:
            if not isinstance(item, dict):
                continue
            normalized_resources.append(
                {
                    "mineral_name": item.get("mineral_name"),
                    "resource_category": _normalize_resource_category(item.get("resource_category"), item.get("resource_code")),
                    "resource_code": item.get("resource_code"),
                    "ore_amount": item.get("ore_amount"),
                    "metal_amount": item.get("metal_amount"),
                    "mineral_amount": item.get("mineral_amount"),
                    "grade": item.get("grade"),
                    "unit": item.get("unit"),
                    "resource_scope": item.get("resource_scope"),
                    "data_scope": item.get("data_scope"),
                    "source_refs": _source_refs(item),
                }
            )
        replace_project_resources(conn, project_id, normalized_resources)

        conn.execute("DELETE FROM risks WHERE project_id = ? AND status = 'open'", (project_id,))
        saved_risks: list[dict[str, Any]] = []
        for item in risks:
            if not isinstance(item, dict):
                continue
            level = str(item.get("level") or "中").strip()
            if level not in {"高", "中", "低"}:
                level = "中"
            saved_risks.append({**item, "level": level})
            conn.execute(
                """
                INSERT INTO risks (
                    id, project_id, risk_type, title, level, description, evidence,
                    suggestion, status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)
                """,
                (
                    new_id("risk"),
                    project_id,
                    str(item.get("risk_type") or "其他"),
                    str(item.get("title") or "待复核风险"),
                    level,
                    str(item.get("description") or ""),
                    str(item.get("evidence") or item.get("source_quote") or ""),
                    str(item.get("suggestion") or ""),
                    stamp,
                    stamp,
                ),
            )

        field_rows = conn.execute(
            "SELECT field_key, final_value FROM extracted_fields WHERE project_id = ?",
            (project_id,),
        ).fetchall()
        values = {row["field_key"]: row["final_value"] for row in field_rows}
        conn.execute(
            """
            UPDATE projects
            SET mine_name = COALESCE(?, mine_name),
                mineral_type = COALESCE(?, mineral_type),
                right_type = COALESCE(?, right_type),
                location = COALESCE(?, location),
                area = COALESCE(?, area),
                valid_until = COALESCE(?, valid_until),
                mining_elevation = COALESCE(?, mining_elevation),
                exploration_level = COALESCE(?, exploration_level),
                mining_method = COALESCE(?, mining_method),
                production_scale = COALESCE(?, production_scale),
                resource_summary = COALESCE(?, resource_summary),
                risk_level = ?,
                status = 'analyzed',
                updated_at = ?
            WHERE id = ?
            """,
            (
                values.get("mine_name"),
                values.get("mineral_type"),
                values.get("right_type"),
                values.get("location"),
                values.get("area"),
                values.get("valid_until"),
                values.get("mining_elevation"),
                values.get("exploration_level"),
                values.get("mining_method"),
                values.get("production_scale"),
                values.get("resource_summary"),
                _risk_level_from_risks(saved_risks),
                now(),
                project_id,
            ),
        )
    return {"fields": len(fields), "resources": len(normalized_resources), "risks": len(saved_risks), "geometries": geometry_count}


def analyze_geology(project_id: str) -> dict[str, Any]:
    text = collect_project_text(project_id)
    if not text.strip():
        raise ValueError("项目下暂无已解析文本，请先解析文件")
    system, user = geology_prompt(text)
    try:
        result = call_deepseek_json(system, user)
    except Exception:
        if os.environ.get("ALLOW_RULE_FALLBACK") == "1":
            return _analyze_geology_rules(project_id)
        raise
    stats = _save_geology_ai_result(project_id, result)
    return {"provider": "deepseek", **stats}


def _analyze_geology_rules(project_id: str) -> dict[str, Any]:
    text = collect_project_text(project_id)
    if not text.strip():
        raise ValueError("项目下暂无已解析文本，请先解析文件")
    compact = normalize_space(text)
    with connect() as conn:
        for module, key, label, patterns in FIELD_DEFS:
            value = first_match(compact, patterns)
            refs = [{"quote": snippet(compact, value[:12])}] if value else []
            upsert_field(conn, project_id, module, key, label, value, 0.55 if value else 0.1, refs)
        upsert_project_coordinate_fields(conn, project_id)
        geometry_count = save_project_map_geometries(conn, project_id)

        resources = extract_resources(compact)
        replace_project_resources(conn, project_id, resources)

        conn.execute("DELETE FROM risks WHERE project_id = ? AND status = 'open'", (project_id,))
        risks = extract_risks(compact)
        stamp = now()
        for risk in risks:
            conn.execute(
                """
                INSERT INTO risks (
                    id, project_id, risk_type, title, level, description, evidence,
                    suggestion, status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)
                """,
                (
                    new_id("risk"),
                    project_id,
                    risk["risk_type"],
                    risk["title"],
                    risk["level"],
                    risk["description"],
                    risk["evidence"],
                    risk["suggestion"],
                    stamp,
                    stamp,
                ),
            )

        field_rows = conn.execute(
            "SELECT field_key, final_value FROM extracted_fields WHERE project_id = ?",
            (project_id,),
        ).fetchall()
        values = {row["field_key"]: row["final_value"] for row in field_rows}
        high = sum(1 for item in risks if item["level"] == "高")
        medium = sum(1 for item in risks if item["level"] == "中")
        conn.execute(
            """
            UPDATE projects
            SET mine_name = COALESCE(?, mine_name),
                mineral_type = COALESCE(?, mineral_type),
                right_type = COALESCE(?, right_type),
                location = COALESCE(?, location),
                area = COALESCE(?, area),
                valid_until = COALESCE(?, valid_until),
                mining_elevation = COALESCE(?, mining_elevation),
                exploration_level = COALESCE(?, exploration_level),
                mining_method = COALESCE(?, mining_method),
                production_scale = COALESCE(?, production_scale),
                resource_summary = COALESCE(?, resource_summary),
                risk_level = ?,
                status = 'analyzed',
                updated_at = ?
            WHERE id = ?
            """,
            (
                values.get("mine_name"),
                values.get("mineral_type"),
                values.get("right_type"),
                values.get("location"),
                values.get("area"),
                values.get("valid_until"),
                values.get("mining_elevation"),
                values.get("exploration_level"),
                values.get("mining_method"),
                values.get("production_scale"),
                values.get("resource_summary"),
                risk_level_from_count(high, medium),
                now(),
                project_id,
            ),
        )
    return {"fields": len(FIELD_DEFS), "resources": len(resources), "risks": len(risks), "geometries": geometry_count}


NOTICE_RESULT_KEYS = (
    "title", "notice_no", "publish_date", "transferor", "trading_platform",
    "notice_type", "right_type", "mine_name", "mining_right_name", "mining_right_no",
    "mineral_type", "location", "area", "coordinates", "elevation", "transfer_years",
    "reserve_summary", "mining_method", "production_scale", "starting_price",
    "bid_increment", "has_reserve_price", "deposit_amount", "deposit_method",
    "registration_time", "deposit_deadline", "auction_start_time", "auction_end_time",
    "qualification_requirements", "application_materials", "payment_requirements",
    "bank_account", "contact_info", "responsibility_summary", "risk_summary",
    "risk_items", "is_clean_transfer", "source_quotes",
)

NOTICE_JSON_KEYS = {"risk_items", "source_quotes"}


def notice_prompt(text: str, seed: dict[str, Any]) -> tuple[str, str]:
    system = (
        "你是严谨的矿业权出让公告分析专家。你必须只根据用户提供的公告正文抽取信息，"
        "不知道就填 null，绝不编造。输出必须是合法 JSON，不要 Markdown。"
    )
    user = f"""
请从以下矿业权出让公告中按开发文档要求抽取结构化信息。
要求：
- 必须逐字段抽取；公告没有明示的字段填 null，不要根据常识补全。
- 金额、面积、年限、时间必须保留原文单位和口径。
- 时间节点要区分报名/申请时间、保证金截止时间、拍卖/挂牌开始时间、拍卖/挂牌截止时间。
- 风险要拆成 risk_items 数组，覆盖时间、保证金、非净矿、土地/林地/生态红线、搬迁补偿、水电路、资格门槛、政策规划环保安全等。
- source_quotes 用公告原文短句支撑关键结论，每个短句不超过 120 字。

必须返回 JSON 对象，格式如下：

{{
  "title": "公告标题或 null",
  "notice_no": "公告文号或 null",
  "publish_date": "发布时间或 null",
  "transferor": "出让人或 null",
  "trading_platform": "交易机构/交易平台或 null",
  "notice_type": "拍卖|挂牌|协议|招标|未知",
  "right_type": "采矿权|探矿权|其他|未知",
  "mine_name": "矿山名称或 null",
  "mining_right_name": "矿业权名称或项目名称或 null",
  "mining_right_no": "矿业权编号或 null",
  "mineral_type": "完整矿种名或 null",
  "location": "地理位置或 null",
  "area": "面积，带单位或 null",
  "coordinates": "拐点坐标摘要或坐标表原文压缩；没有则 null",
  "elevation": "开采标高或勘查标高，带单位或 null",
  "transfer_years": "出让年限或 null",
  "reserve_summary": "资源储量摘要或 null",
  "mining_method": "开采方式或 null",
  "production_scale": "生产规模或 null",
  "starting_price": "起始价/起拍价，带单位或 null",
  "bid_increment": "加价/增价幅度或 null",
  "has_reserve_price": "有底价|无底价|未说明",
  "deposit_amount": "保证金金额，带单位或 null",
  "deposit_method": "保证金缴纳方式或 null",
  "registration_time": "报名/申请时间或 null",
  "deposit_deadline": "保证金截止时间或 null",
  "auction_start_time": "拍卖/挂牌开始时间或 null",
  "auction_end_time": "拍卖/挂牌截止时间或 null",
  "qualification_requirements": "竞买资格要求摘要或 null",
  "application_materials": "申请材料/报名材料摘要或 null",
  "payment_requirements": "成交确认、价款缴纳、服务费等付款要求摘要或 null",
  "bank_account": "收款账户/开户行/账号摘要或 null",
  "contact_info": "联系人、联系电话、联系地址或 null",
  "responsibility_summary": "土地、林地、生态红线、搬迁补偿、水、电、路、地表附着物、安全环保等责任说明；没有则 null",
  "risk_summary": "风险提示摘要，特别关注净矿、土地、林地、生态红线、农户沟通与赔偿、交通、水、电、安全环保责任等；没有则 null",
  "risk_items": [
    {{
      "risk_type": "时间节点|保证金|非净矿|土地林地|生态红线|搬迁补偿|水电路|资格门槛|政策规划|环保安全|资源价款|其他",
      "level": "高|中|低",
      "title": "风险标题",
      "description": "风险说明",
      "evidence": "公告原文依据",
      "suggestion": "建议核查事项"
    }}
  ],
  "is_clean_transfer": "净矿|非净矿|未说明",
  "source_quotes": {{
    "target": "矿业权标的原文短句",
    "risk_summary": "风险提示原文短句",
    "time_nodes": "时间节点原文短句",
    "price": "价格保证金原文短句",
    "qualification": "资格要求原文短句",
    "responsibility": "责任说明原文短句"
  }}
}}

已从网页元数据得到：
{seed}

公告正文：
{ai_context(text, max_chars=70000)}
"""
    return system, user


def analyze_notice_text(text: str, seed: dict[str, Any]) -> dict[str, Any]:
    system, user = notice_prompt(text, seed)
    try:
        result = call_deepseek_json(system, user)
    except Exception:
        if os.environ.get("ALLOW_RULE_FALLBACK") == "1":
            return _analyze_notice_text_rules(text, seed)
        raise
    if not isinstance(result, dict):
        raise ValueError("DeepSeek 公告分析结果不是 JSON 对象")
    data = {**seed}
    for key in NOTICE_RESULT_KEYS:
        value = result.get(key)
        if value not in ("", None):
            if key in NOTICE_JSON_KEYS and isinstance(value, (list, dict)):
                data[key] = json.dumps(value, ensure_ascii=False)
            else:
                data[key] = str(value)
        elif key not in data:
            data[key] = None
    data["analysis_provider"] = "deepseek"
    return data


def _analyze_notice_text_rules(text: str, seed: dict[str, Any]) -> dict[str, Any]:
    compact = normalize_space(text)
    title = seed.get("title") or first_match(compact, [r"([\u4e00-\u9fa5A-Za-z0-9（）()《》\-—·\s]{6,120}(?:公告|公示))"])
    notice_type = "拍卖" if "拍卖" in compact[:1000] else "挂牌" if "挂牌" in compact[:1000] else "协议" if "协议" in compact[:1000] else "未知"
    risk_text = first_match(compact, [r"风险提示\s*(.*?)(?:[一二三四五六七八九十]、|失信|其他需要说明|银行账号|$)"])
    is_clean = "非净矿" if "非净矿" in compact else "净矿" if "净矿出让" in compact else "未说明"
    responsibility = first_match(compact, [r"((?:土地|林地|生态红线|搬迁|补偿|水|电|路|道路|地表附着物|安全|环保)[^。；;]{20,360})"])
    risk_items = []
    for risk_type, keyword, level, suggestion in (
        ("时间节点", "报名", "中", "核对报名、保证金、竞价截止时间并设置提醒。"),
        ("保证金", "保证金", "中", "复核保证金金额、账户、到账截止时间和退款规则。"),
        ("非净矿", "非净矿", "高", "重点核查土地、林地、搬迁补偿和地方协调责任。"),
        ("土地林地", "林地", "高", "核查林地审批、土地使用和补偿义务。"),
        ("环保安全", "环保", "中", "核查环保、安全生产、生态修复和政策规划约束。"),
    ):
        evidence = snippet(compact, keyword, 120)
        if evidence:
            risk_items.append(
                {
                    "risk_type": risk_type,
                    "level": level,
                    "title": f"{risk_type}事项需复核",
                    "description": evidence,
                    "evidence": evidence,
                    "suggestion": suggestion,
                }
            )
    return {
        **seed,
        "title": title,
        "notice_no": first_match(compact, [r"公告文号\s*[：:]\s*([^\s）)]+)", r"([^\s]{2,20}〔20\d{2}〕\d+号)"]),
        "publish_date": seed.get("publish_date") or first_match(compact, [r"发布时间[：: ]+([0-9]{4}[-年][0-9]{1,2}[-月][0-9]{1,2}(?:\s+[0-9:]+)?)", r"发布日期[：: ]+([0-9]{4}[-年][0-9]{1,2}[-月][0-9]{1,2}(?:\s+[0-9:]+)?)"]),
        "notice_type": notice_type,
        "right_type": first_match(compact, [r"(采矿权|探矿权)"]),
        "transferor": first_match(compact, [r"出让人\s*名称\s*[：:]\s*([^\s。；;]{2,80})", r"出让人[：:]\s*([^\s。；;]{2,80})"]),
        "trading_platform": first_match(compact, [r"(?:交易平台|交易机构)\s*名称\s*[：:]\s*([^\s。；;]{2,100})", r"交易机构[：:]\s*([^\s。；;]{2,100})"]),
        "mine_name": first_match(compact, [r"矿山名称\s*[：:]\s*([^\s。；;]{2,100})"]),
        "mining_right_name": first_match(compact, [r"矿业权名称\s*[：:]\s*([^\s。；;]{2,120})", r"项目名称\s*[：:]\s*([^\s。；;]{2,120})"]),
        "mining_right_no": first_match(compact, [r"矿业权编号\s*[：:]\s*([A-Z0-9]+)"]),
        "mineral_type": first_match(compact, [r"(?:开采矿种|矿种)\s*[：:]\s*([^\s。；;]{1,40})"]),
        "location": first_match(compact, [r"地理位置\s*[：:]\s*([^\s。；;]{2,120})"]),
        "area": first_match(compact, [r"面积(?:（[^）]+）)?\s*[：:]\s*([0-9.]+\s*(?:平方千米|平方公里|km2)?)"]),
        "coordinates": first_match(compact, [r"(拐点(?:坐标|编号)?[^。；;]{20,500})"]),
        "elevation": first_match(compact, [r"(?:开采标高|勘查标高)\s*[：:]\s*([^。；;]{2,80})"]),
        "transfer_years": first_match(compact, [r"出让年限(?:（年）)?\s*[：:]\s*([0-9.]+\s*年?)", r"拟出让年限(?:（年）)?\s*[：:]\s*([0-9.]+\s*年?)"]),
        "reserve_summary": first_match(compact, [r"资源储量\s*[：:]\s*([^。；;]{5,260})"]),
        "mining_method": first_match(compact, [r"开采方式\s*[：:]\s*([^。；;]{2,40})"]),
        "production_scale": first_match(compact, [r"生产规模\s*[：:]\s*([^。；;]{2,80})"]),
        "starting_price": first_match(compact, [r"(?:起始价|起拍价)(?:（万元）)?\s*[：:]\s*([0-9.]+\s*万元?)"]),
        "bid_increment": first_match(compact, [r"(?:增价幅度|加价幅度)(?:（万元/次）)?\s*[：:]\s*([0-9.]+\s*万元?/?.*?)\s"]),
        "has_reserve_price": "无底价" if "无底价" in compact else "有底价" if "有底价" in compact or "保留底价" in compact else "未说明",
        "deposit_amount": first_match(compact, [r"保证金金额(?:（万元）)?\s*[：:]\s*([0-9.]+\s*万元?)", r"竞买保证金\s*([0-9.]+\s*万元?)"]),
        "deposit_method": first_match(compact, [r"保证金[^。；;]{0,20}(缴纳|交纳)[^。；;]{0,180}"]),
        "registration_time": first_match(compact, [r"(?:申请人|竞买申请人).*?(20\d{2}[-年]\d{1,2}[-月]\d{1,2}.*?至.*?(?:止|前|00))"]),
        "deposit_deadline": first_match(compact, [r"保证金[^。；;]{0,60}(20\d{2}[-年]\d{1,2}[-月]\d{1,2}[^。；;]{0,40})"]),
        "auction_start_time": first_match(compact, [r"(?:挂牌期限|挂牌时间|拍卖时间)[：:]\s*(20\d{2}[-年]\d{1,2}[-月]\d{1,2}[^。；;]{0,80})"]),
        "auction_end_time": first_match(compact, [r"(?:挂牌截止|拍卖截止)[：:]\s*(20\d{2}[-年]\d{1,2}[-月]\d{1,2}[^。；;]{0,80})"]),
        "qualification_requirements": first_match(compact, [r"竞买人资格要求\s*(.*?)(?:[一二三四五六七八九十]、|申请|挂牌|拍卖|$)"]),
        "application_materials": first_match(compact, [r"(?:申请材料|报名材料|提交材料)\s*[：:：]?\s*(.*?)(?:[一二三四五六七八九十]、|资格|保证金|挂牌|拍卖|$)"]),
        "payment_requirements": first_match(compact, [r"(?:成交确认|价款缴纳|出让收益|服务费|交易服务费)[^。；;]{20,360}"]),
        "bank_account": first_match(compact, [r"(?:开户行|开户银行|账户名称|账号)[^。；;]{10,260}"]),
        "contact_info": first_match(compact, [r"(?:联系人|联系电话|联系方式)[^。；;]{4,220}"]),
        "responsibility_summary": responsibility,
        "risk_summary": risk_text,
        "risk_items": json.dumps(risk_items, ensure_ascii=False),
        "is_clean_transfer": is_clean,
        "source_quotes": json.dumps(
            {
                "risk_summary": risk_text,
                "time_nodes": first_match(compact, [r"(?:报名|申请|保证金|挂牌|拍卖)[^。；;]{20,220}"]),
                "price": first_match(compact, [r"(?:起始价|起拍价|保证金|增价幅度)[^。；;]{10,220}"]),
                "qualification": first_match(compact, [r"竞买人资格要求[^。；;]{10,220}"]),
                "responsibility": responsibility,
            },
            ensure_ascii=False,
        ),
    }
