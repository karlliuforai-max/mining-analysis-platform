"""坐标抽取、打分、筛选与 AI 坐标重析。

从 analysis.py 拆出，集中处理：从资料文本中识别坐标表、给坐标候选打分排序、把坐标写入
字段/地图几何，以及单独调用 DeepSeek 解析坐标（地图页“AI重析坐标”）。

依赖关系是单向的：本模块依赖 textutil / coordinates / db / llm，不反向依赖 analysis，
analysis 的地质分析流程按需从本模块导入 extract/upsert/save 三个函数。
"""

from __future__ import annotations

import re
from typing import Any

try:
    from .coordinates import coordinate_sources_to_geometries, normalize_coordinate_geometries, select_preferred_geometries
    from .db import connect, replace_project_map_geometries, upsert_field
    from .llm import call_deepseek_json
    from .textutil import ai_context, first_match, normalize_space
except ImportError:
    from coordinates import coordinate_sources_to_geometries, normalize_coordinate_geometries, select_preferred_geometries
    from db import connect, replace_project_map_geometries, upsert_field
    from llm import call_deepseek_json
    from textutil import ai_context, first_match, normalize_space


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
