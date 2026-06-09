from __future__ import annotations

import os
import json
import re
from typing import Any

try:
    from .coordinates import coordinate_sources_to_geometries, normalize_coordinate_geometries, select_preferred_geometries
    from .db import connect, new_id, now, replace_project_exploration_works, replace_project_map_geometries, replace_project_ore_veins, replace_project_resources, update_project_fields, upsert_field
    from .llm import call_deepseek_json
    from .schema import NOTICE_JSON_KEYS, NOTICE_RESULT_KEYS
except ImportError:
    from coordinates import coordinate_sources_to_geometries, normalize_coordinate_geometries, select_preferred_geometries
    from db import connect, new_id, now, replace_project_exploration_works, replace_project_map_geometries, replace_project_ore_veins, replace_project_resources, update_project_fields, upsert_field
    from llm import call_deepseek_json
    from schema import NOTICE_JSON_KEYS, NOTICE_RESULT_KEYS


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


# 规则兜底（FIELD_DEFS / extract_resources / extract_risks / analyze_*_rules）已移至
# rules_fallback.py，仅在 ALLOW_RULE_FALLBACK=1 且 DeepSeek 调用失败时惰性启用。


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


def _coordinate_text_from_notice(row: Any) -> str:
    parts: list[str] = []
    for key in ("title", "coordinates"):
        value = row[key] if key in row.keys() else None
        if value:
            parts.append(str(value))
    raw_text = str(row["raw_text"] or "") if "raw_text" in row.keys() else ""
    match = re.search(r"(?:拐点坐标|坐标如下|坐标表|范围坐标|拐点范围坐标)[\s\S]{0,1800}", raw_text)
    if match:
        parts.append(match.group(0))
    return "\n".join(part for part in parts if part.strip())


def collect_project_coordinate_context(project_id: str, user_hint: str = "") -> str:
    sections: list[str] = []
    with connect() as conn:
        fields = conn.execute(
            """
            SELECT field_label, field_key, final_value, source_refs
            FROM extracted_fields
            WHERE project_id = ?
              AND (field_key IN ('coordinates', 'coordinate_system')
                   OR field_label LIKE '%坐标%' OR field_label LIKE '%矿区范围%')
            ORDER BY updated_at DESC
            """,
            (project_id,),
        ).fetchall()
        for row in fields:
            if row["final_value"]:
                sections.append(f"【分析字段/{row['field_label']}】\n{row['final_value']}")

        notices = conn.execute(
            "SELECT * FROM auction_notices WHERE project_id = ? ORDER BY updated_at DESC",
            (project_id,),
        ).fetchall()
        for row in notices:
            text = _coordinate_text_from_notice(row)
            if text.strip():
                sections.append(f"【公告/{row['title'] or row['url']}】\n{text}")

        document_sources = extract_project_coordinate_sources(project_id, conn, limit=12)
        for source in document_sources:
            sections.append(
                f"【资料/{source.get('file_name') or source.get('title') or '资料坐标'}】\n"
                f"坐标系：{source.get('coordinate_system') or '未识别'}\n{source.get('raw_coordinates') or ''}"
            )

    if user_hint.strip():
        sections.insert(0, f"【用户提示】\n{user_hint.strip()}")
    return "\n\n---\n\n".join(sections)


def coordinate_analysis_prompt(project_id: str, context: str, user_hint: str = "") -> tuple[str, str]:
    system = (
        "你是严谨的矿业坐标解析专家。你只根据用户提供的坐标文本解析矿区范围，"
        "不要编造坐标。输出必须是合法 JSON，不要 Markdown。"
    )
    user = f"""
请单独解析项目 {project_id} 的矿区坐标，用于地图绘制。

要求：
- 只抽取真正的矿区/采矿权/探矿权/勘查区范围坐标；不要把开采标高、面积、资源量、年份、公告文号当作坐标点。
- 如果用户提示说明坐标系、X/Y 轴顺序或带号，以用户提示优先，但仍要结合原文验证。
- 坐标系如写“2000国家大地坐标系/CGCS2000/国家2000”，coordinate_system 填 "CGCS2000"。
- 平面投影坐标请保留 X/Y 原始数值。X 通常为纵坐标/北坐标，Y 通常为横坐标/东坐标；如果表头为 Y X，axis_order 填 "y,x"。
- 如果 Y 值形如 36450796.30，必须完整保留带号，不要截掉前两位。
- raw_coordinates 必须只保留坐标表相关内容，尽量剔除标高、面积、资源量等非坐标数字。
- 如果无法判断坐标系，不要臆造经纬度，仍返回原始 X/Y 和 raw_coordinates。

必须返回 JSON 对象：
{{
  "coordinate_geometries": [
    {{
      "name": "坐标组名称，例如 采矿权范围/矿区范围",
      "source_type": "AI坐标分析",
      "geometry_type": "polygon|point|polyline|raw_coordinate_table",
      "coordinate_system": "CGCS2000|2000国家大地坐标系|西安80|北京54|WGS84|其他|null",
      "coordinate_format": "projected_xy|lonlat_decimal|lonlat_dms|mixed|unknown",
      "axis_order": "x,y|y,x|lon,lat|lat,lon|unknown",
      "raw_coordinates": "坐标表原文，保留点号和原始数值",
      "points": [
        {{
          "id": "点号",
          "x": "平面坐标 X/纵坐标/北坐标；非投影坐标填 null",
          "y": "平面坐标 Y/横坐标/东坐标；非投影坐标填 null",
          "lon": "经度；没有则 null",
          "lat": "纬度；没有则 null"
        }}
      ],
      "source_quote": "支持该坐标组的原文片段"
    }}
  ],
  "note": "解析说明或需要人工确认的事项"
}}

坐标文本：
{ai_context(context, max_chars=70000)}
"""
    return system, user


def analyze_project_coordinates(project_id: str, user_hint: str = "") -> dict[str, Any]:
    context = collect_project_coordinate_context(project_id, user_hint)
    if not context.strip():
        raise ValueError("项目下暂无可分析的坐标文本，请先上传资料或抓取公告。")
    system, user = coordinate_analysis_prompt(project_id, context, user_hint)
    result = call_deepseek_json(system, user)
    geometries = normalize_coordinate_geometries(result.get("coordinate_geometries"))
    geometries = select_preferred_geometries(geometries)
    if not geometries:
        geometries = coordinate_sources_to_geometries([{"title": "坐标文本", "source_type": "规则解析", "raw_coordinates": context}])
    with connect() as conn:
        replace_project_map_geometries(conn, project_id, geometries)
    return {
        "provider": "deepseek",
        "geometries": len(geometries),
        "points": sum(len((item.get("normalized_coordinates") or {}).get("points") or []) for item in geometries),
        "note": result.get("note"),
    }


def risk_level_from_count(high: int, medium: int) -> str:
    if high > 0:
        return "高"
    if medium >= 2:
        return "中"
    if medium == 1:
        return "低"
    return "未评估"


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
    ("ore_quality", "hardness", "矿石硬度"),
    ("ore_quality", "main_elements", "主要元素成分"),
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
  "exploration_works": [
    {{
      "work_type": "探矿工作类型，例如 钻探/坑探/槽探(刻槽)/浅井/物探/化探/采样等；没有则 null",
      "item_name": "工程名称或编号，例如 ZK001、TC1；没有则 null",
      "workload": "工作量/进尺，带单位，例如 1200 米、35 个；没有则 null",
      "hole_count": "孔数/工程数量，例如 18 个钻孔；没有则 null",
      "distribution": "工程分布/布置说明，例如 沿走向 100m 网度、勘探线分布等；没有则 null",
      "note": "其他补充；没有则 null",
      "source_quote": "支持该探矿工作的原文短句"
    }}
  ],
  "ore_veins": [
    {{
      "vein_name": "矿脉/矿体编号或名称，例如 V1、Ⅰ号矿体；没有则 null",
      "strike": "走向，例如 NE45°；没有则 null",
      "dip": "倾向/倾角，例如 倾向 SE，倾角 60°；没有则 null",
      "distribution": "分布/产状/控制范围说明；没有则 null",
      "length": "长度，带单位；没有则 null",
      "thickness": "厚度，带单位；没有则 null",
      "resource_amount": "该矿脉/矿体资源量，带单位；没有则 null",
      "quality": "质量/品位描述，带单位；没有则 null",
      "note": "其他补充；没有则 null",
      "source_quote": "支持该矿脉的原文短句"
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

矿石品质抽取规则：
- 除平均品位外，尽量抽取矿石硬度（hardness）和主要元素成分/化学成分（main_elements，例如 SiO2、Al2O3、Fe2O3 含量）。
- 数值要保留原文单位和口径，没有就填 null，不要臆造。

探矿工作抽取规则（exploration_works）：
- 重点抽取“以往地质工作、勘查工作量、完成工作量、探矿工程”等章节中的钻探、坑探、槽探(刻槽)、浅井、物探、化探、采样等工程。
- 每类工程尽量给出工作量/进尺（workload，如多少米）、工程数量/孔数（hole_count，如多少个钻孔），以及分布/布置网度（distribution）。
- 同一类工程可合并为一条；不同类型分多条。原文没有探矿工作信息时返回空数组 []。

矿脉/矿体分布抽取规则（ore_veins）：
- 抽取矿区内各条矿脉或主要矿体，给出编号/名称、走向、倾向倾角、分布产状、长度、厚度、对应资源量和质量/品位。
- 每条矿脉/矿体一条记录；原文没有则返回空数组 []。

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


# projects 表中由抽取字段同步的列，AI 路径与规则路径共用。
_PROJECT_SYNC_FIELDS = (
    "mine_name", "mineral_type", "right_type", "location", "area", "valid_until",
    "mining_elevation", "exploration_level", "mining_method", "production_scale",
    "resource_summary",
)


def _project_values_from_fields(values: dict[str, Any]) -> dict[str, Any]:
    return {key: values.get(key) for key in _PROJECT_SYNC_FIELDS}


def _save_geology_ai_result(project_id: str, result: dict[str, Any]) -> dict[str, int]:
    fields = result.get("fields")
    resources = result.get("resources")
    risks = result.get("risks")
    coordinate_geometries = result.get("coordinate_geometries")
    exploration_works = result.get("exploration_works")
    ore_veins = result.get("ore_veins")
    if not isinstance(fields, list):
        fields = []
    if not isinstance(resources, list):
        resources = []
    if not isinstance(risks, list):
        risks = []
    if not isinstance(coordinate_geometries, list):
        coordinate_geometries = []
    if not isinstance(exploration_works, list):
        exploration_works = []
    if not isinstance(ore_veins, list):
        ore_veins = []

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

        normalized_works = [
            {
                "work_type": item.get("work_type"),
                "item_name": item.get("item_name"),
                "workload": item.get("workload"),
                "hole_count": item.get("hole_count"),
                "distribution": item.get("distribution"),
                "note": item.get("note"),
                "source_refs": _source_refs(item),
            }
            for item in exploration_works
            if isinstance(item, dict)
        ]
        replace_project_exploration_works(conn, project_id, normalized_works)

        normalized_veins = [
            {
                "vein_name": item.get("vein_name"),
                "strike": item.get("strike"),
                "dip": item.get("dip"),
                "distribution": item.get("distribution"),
                "length": item.get("length"),
                "thickness": item.get("thickness"),
                "resource_amount": item.get("resource_amount"),
                "quality": item.get("quality"),
                "note": item.get("note"),
                "source_refs": _source_refs(item),
            }
            for item in ore_veins
            if isinstance(item, dict)
        ]
        replace_project_ore_veins(conn, project_id, normalized_veins)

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
        update_project_fields(
            conn,
            project_id,
            _project_values_from_fields(values),
            extra_assignments=["risk_level = ?", "status = 'analyzed'"],
            extra_params=(_risk_level_from_risks(saved_risks),),
        )
    return {
        "fields": len(fields),
        "resources": len(normalized_resources),
        "risks": len(saved_risks),
        "geometries": geometry_count,
        "exploration_works": len(normalized_works),
        "ore_veins": len(normalized_veins),
    }


def analyze_geology(project_id: str) -> dict[str, Any]:
    text = collect_project_text(project_id)
    if not text.strip():
        raise ValueError("项目下暂无已解析文本，请先解析文件")
    system, user = geology_prompt(text)
    try:
        result = call_deepseek_json(system, user)
    except Exception:
        if os.environ.get("ALLOW_RULE_FALLBACK") == "1":
            try:
                from .rules_fallback import analyze_geology_rules
            except ImportError:
                from rules_fallback import analyze_geology_rules
            return analyze_geology_rules(project_id)
        raise
    stats = _save_geology_ai_result(project_id, result)
    return {"provider": "deepseek", **stats}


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
            try:
                from .rules_fallback import analyze_notice_text_rules
            except ImportError:
                from rules_fallback import analyze_notice_text_rules
            return analyze_notice_text_rules(text, seed)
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
