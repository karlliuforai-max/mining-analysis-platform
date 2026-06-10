from __future__ import annotations

import base64
import binascii
import html
import json
import re
from collections import defaultdict
from pathlib import Path
from sqlite3 import Row
from typing import Iterable

try:
    from .db import REPORT_DIR, connect, new_id, now
except ImportError:
    from db import REPORT_DIR, connect, new_id, now


def esc(value: object) -> str:
    return html.escape("" if value is None else str(value))


VALUE_LABELS = {
    "measured": "探明资源量",
    "controlled": "控制资源量",
    "inferred": "推断资源量",
    "total": "合计",
    "unknown": "未分类",
    "right": "矿权信息",
    "resource": "资源量",
    "development": "开发条件",
    "geology": "地质条件",
    "risk": "风险",
    "notice": "公告",
    "analysis": "分析",
    "system": "系统",
    "user": "人工修订",
    "default": "系统生成",
    "draft": "草稿",
    "pending": "待处理",
    "processing": "处理中",
    "parsed": "已解析",
    "done": "已完成",
    "failed": "失败",
    "open": "待处理",
    "closed": "已关闭",
    "converted_to_wgs84": "已转换为 WGS84",
    "already_wgs84": "原始经纬度",
    "unconverted": "未转换",
}

TOKEN_LABELS = {
    "controlled": "控制资源量",
    "development": "开发条件",
}

CORE_EXPLORATION_PATTERN = re.compile(
    r"测绘|测量|地质填图|地形|剖面|钻探|钻孔|坑探|槽探|探槽|刻槽|浅井|探井|硐探|平硐",
    re.I,
)

# 与前端 app.core.js 的 FIELD_GROUPS / ANALYSIS_FIELD_HIDDEN 保持一致：报告“关键字段”板块
# 按相同的板块归类与隐藏规则呈现，使报告结构与平台“分析”页一致。
FIELD_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("矿权相关", ("mine_name", "right_type", "right_no", "valid_until")),
    ("位置/范围", ("location", "area", "mining_elevation")),
    ("矿山条件", ("exploration_level", "mining_method", "production_scale", "service_life", "recoverable_reserve")),
    ("矿石品质", ("average_grade", "hardness", "main_elements")),
    ("选矿工艺", ("processing_method",)),
    ("水工环条件", ("hydrogeology", "engineering_geology", "environmental_geology")),
    ("编制相关", ("report_name", "compiler", "client", "report_date")),
)

ANALYSIS_FIELD_HIDDEN = {"coordinates", "coordinate_system", "mineral_type", "resource_summary"}

# key -> (组序, 组内序, 组标题)
FIELD_GROUP_BY_KEY: dict[str, tuple[int, int, str]] = {}
for _gi, (_title, _keys) in enumerate(FIELD_GROUPS):
    for _ki, _key in enumerate(_keys):
        FIELD_GROUP_BY_KEY.setdefault(_key, (_gi, _ki, _title))
_OTHER_GROUP = (len(FIELD_GROUPS), 999, "其他")


def localize_text(text: str) -> str:
    for source, target in TOKEN_LABELS.items():
        text = re.sub(rf"\b{re.escape(source)}\b", target, text, flags=re.I)
    return text


def compact(value: object, fallback: str = "未提取") -> str:
    text = "" if value is None else str(value).strip()
    lower = text.lower()
    if not text or lower in {"none", "null", "nan"} or text in {"未填写", "未提取", "未知"}:
        return fallback
    return VALUE_LABELS.get(lower, localize_text(text))


def raw_value(row: Row, key: str) -> str:
    if key not in row.keys() or row[key] is None:
        return ""
    return str(row[key])


def row_get(row: Row, key: str, fallback: str = "") -> str:
    if key not in row.keys():
        return fallback
    return compact(row[key], fallback)


def valid_report_image(data_url: object) -> str:
    value = str(data_url or "")
    prefixes = ("data:image/png;base64,", "data:image/jpeg;base64,")
    if not value.startswith(prefixes):
        return ""
    header, payload = value.split(",", 1)
    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        return ""
    if not raw or len(raw) > 8 * 1024 * 1024:
        return ""
    return f"{header},{payload}"


def risk_class(level: object) -> str:
    text = compact(level, "未评估")
    if "高" in text:
        return "risk-high"
    if "中" in text:
        return "risk-mid"
    if "低" in text:
        return "risk-low"
    return "risk-unknown"


def section(title: str, body: str, kicker: str = "") -> str:
    kicker_html = f'<div class="section-kicker">{esc(kicker)}</div>' if kicker else ""
    return f"""
    <section class="section">
      <div class="section-title">
        <h2>{esc(title)}</h2>
        {kicker_html}
      </div>
      {body}
    </section>
    """


def metric_card(label: str, value: object, note: object = "", class_name: str = "") -> str:
    note_html = f"<span>{esc(note)}</span>" if compact(note, "") else ""
    return f"""
      <article class="metric {esc(class_name)}">
        <span>{esc(label)}</span>
        <strong>{esc(compact(value))}</strong>
        {note_html}
      </article>
    """


def empty_state(message: str) -> str:
    return f'<div class="empty">{esc(message)}</div>'


def table(headers: Iterable[str], rows: Iterable[Iterable[object]], empty: str) -> str:
    body_rows = list(rows)
    if not body_rows:
        return empty_state(empty)
    header_html = "".join(f"<th>{esc(header)}</th>" for header in headers)
    rows_html = "".join(
        "<tr>" + "".join(f"<td>{esc(compact(cell, ''))}</td>" for cell in row) + "</tr>"
        for row in body_rows
    )
    return f'<div class="table-wrap"><table><thead><tr>{header_html}</tr></thead><tbody>{rows_html}</tbody></table></div>'


def field_value(fields: list[Row], key: str) -> str:
    for row in fields:
        if row_get(row, "field_key") == key:
            return row_get(row, "final_value") or row_get(row, "ai_value")
    return ""


def confidence_label(row: Row) -> str:
    if "confidence" not in row.keys() or row["confidence"] is None:
        return "-"
    try:
        return f"{round(float(row['confidence']) * 100)}%"
    except (TypeError, ValueError):
        return "-"


def highest_risk_level(risks: list[Row], project_level: object) -> str:
    order = {"高": 3, "中": 2, "低": 1}
    levels = [compact(project_level, "未评估"), *[row_get(row, "level", "未评估") for row in risks]]
    return max(levels, key=lambda item: order.get(item[:1], 0), default="未评估")


# 资源量口径推断与排序：与前端 app.core.js 中 baseResourceScope / resourceScopeRank /
# sortedResources / overviewResources 保持一致，保证报告与平台展示同序、同口径。
def resource_quote_text(row: Row) -> str:
    refs = raw_value(row, "source_refs")
    if not refs:
        return ""
    try:
        parsed = json.loads(refs)
    except (json.JSONDecodeError, TypeError):
        return refs
    if isinstance(parsed, list):
        return " ".join(str(ref.get("quote") or ref.get("text") or "") for ref in parsed if isinstance(ref, dict))
    return refs


def base_resource_scope(row: Row) -> str:
    explicit = raw_value(row, "resource_scope").strip()
    if explicit:
        return explicit
    text = resource_quote_text(row)
    if re.search(r"采矿权范围内|采矿权内|采矿许可证范围内|矿权范围内", text):
        return "采矿权范围内"
    if re.search(r"全矿区范围内|全矿区", text):
        return "全矿区范围内"
    if re.search(r"矿区范围内|矿区内", text):
        return "矿区范围内"
    if re.search(r"资源量估算范围|估算范围", text):
        return "资源量估算范围"
    if re.search(r"保有", raw_value(row, "data_scope") + text):
        return "保有资源量"
    return "未标明"


def resource_scope_rank(scope: str) -> int:
    if re.search(r"采矿权范围|采矿权内|矿权范围", scope):
        return 1
    if re.search(r"矿区范围|矿区内", scope) and not re.search(r"全矿区", scope):
        return 2
    if re.search(r"全矿区", scope):
        return 3
    if re.search(r"估算范围", scope):
        return 4
    return 9


def sorted_resources(resources: list[Row]) -> list[Row]:
    category_order = {"measured": 1, "controlled": 2, "inferred": 3, "total": 4}

    def key(row: Row) -> tuple:
        scope = base_resource_scope(row)
        return (
            resource_scope_rank(scope),
            scope,
            category_order.get(raw_value(row, "resource_category"), 99),
            raw_value(row, "resource_code"),
        )

    return sorted(resources, key=key)


def overview_resources(resources: list[Row]) -> list[Row]:
    ordered = sorted_resources(resources)
    if not ordered:
        return []
    best = min(resource_scope_rank(base_resource_scope(row)) for row in ordered)
    return [row for row in ordered if resource_scope_rank(base_resource_scope(row)) == best]


def resource_amount(row: Row) -> str:
    return row_get(row, "ore_amount") or row_get(row, "mineral_amount") or row_get(row, "metal_amount")


def resource_metal_or_mineral(row: Row) -> str:
    return row_get(row, "metal_amount") or row_get(row, "mineral_amount")


def render_overview(
    project: Row, fields: list[Row], risks: list[Row], resources: list[Row], notices: list[Row], files: list[Row]
) -> str:
    """总览：对应平台“总览”页——项目基础信息 + 最新保有资源量。"""
    risk_level = highest_risk_level(risks, project["risk_level"])
    coordinate_system = field_value(fields, "coordinate_system")
    cards = [
        metric_card("矿山/矿权", project["mine_name"] or project["name"]),
        metric_card("矿种", project["mineral_type"]),
        metric_card("矿权类型", project["right_type"]),
        metric_card("位置", project["location"]),
        metric_card("矿区面积", project["area"]),
        metric_card("矿权有效期", row_get(project, "valid_until")),
        metric_card("采高范围", row_get(project, "mining_elevation")),
        metric_card("勘查程度", row_get(project, "exploration_level")),
        metric_card("开采方式", row_get(project, "mining_method")),
        metric_card("生产规模", row_get(project, "production_scale")),
        metric_card("坐标系统", coordinate_system or "未识别"),
        metric_card("风险等级", risk_level, f"{len(risks)} 项风险", risk_class(risk_level)),
    ]
    stage = row_get(project, "development_stage", "未填写") or "未填写"
    caption = f'<p class="overview-caption">共 {len(files)} 份资料 · {len(notices)} 条公告 · 开发阶段：{esc(stage)}</p>'
    summary = project["resource_summary"] or field_value(fields, "resource_summary")
    summary_html = f"""
      <div class="summary-callout">
        <span>资源量摘要</span>
        <p>{esc(compact(summary, '暂无资源量摘要'))}</p>
      </div>
    """
    overview_rows = (
        [
            base_resource_scope(row),
            row_get(row, "resource_category"),
            row_get(row, "resource_code"),
            resource_amount(row),
            row_get(row, "grade"),
            resource_metal_or_mineral(row),
            row_get(row, "data_scope"),
        ]
        for row in overview_resources(resources)
    )
    overview_table = table(
        ["范围/来源口径", "分类", "原编码", "资源量/矿石量", "品位", "金属量/矿物量", "口径"],
        overview_rows,
        "暂无保有资源量数据。",
    )
    body = (
        f'<div class="metric-grid">{"".join(cards)}</div>'
        f"{caption}"
        f"{summary_html}"
        f'<div class="subsection"><h3>最新保有资源量</h3>{overview_table}</div>'
    )
    return section("总览", body, "项目基础信息与保有资源量")


def render_map_section(project: Row, map_snapshot: dict[str, object] | None) -> str:
    image = valid_report_image((map_snapshot or {}).get("data_url"))
    if not image:
        return section("空间核验", empty_state("本次生成报告时未捕获地图快照。"))
    meta = [
        ("图层", (map_snapshot or {}).get("layer")),
        ("中心点", (map_snapshot or {}).get("center")),
        ("位置", project["location"]),
    ]
    meta_html = "".join(f"<div><span>{esc(label)}</span><strong>{esc(compact(value))}</strong></div>" for label, value in meta)
    return section("空间核验", f"""
      <figure class="map-shot">
        <img src="{esc(image)}" alt="矿区地图快照">
        <figcaption>{esc((map_snapshot or {}).get("attribution"))}</figcaption>
      </figure>
      <div class="map-meta">{meta_html}</div>
    """)


def render_fields(fields: list[Row]) -> str:
    """关键字段：对应平台“分析”页的关键字段分组，隐藏坐标/矿种/资源量摘要等专用字段。"""
    visible = [row for row in fields if row_get(row, "field_key") not in ANALYSIS_FIELD_HIDDEN]
    if not visible:
        return section("关键字段", empty_state("暂无结构化字段。"), "按板块归类的关键提取字段")
    groups: dict[str, list[tuple[int, Row]]] = defaultdict(list)
    group_index: dict[str, int] = {}
    for row in visible:
        group_idx, key_idx, title = FIELD_GROUP_BY_KEY.get(row_get(row, "field_key"), _OTHER_GROUP)
        groups[title].append((key_idx, row))
        group_index.setdefault(title, group_idx)
    blocks = []
    for title in sorted(groups, key=lambda name: group_index[name]):
        ordered = sorted(groups[title], key=lambda pair: (pair[0], row_get(pair[1], "field_label")))
        field_rows = (
            [row_get(row, "field_label"), row_get(row, "final_value") or row_get(row, "ai_value"), confidence_label(row)]
            for _, row in ordered
        )
        blocks.append(
            f'<div class="field-group"><h3>{esc(title)}</h3>'
            f'{table(["字段", "采用值", "置信度"], field_rows, "暂无字段")}</div>'
        )
    return section("关键字段", "".join(blocks), "按板块归类的关键提取字段")


def render_risks(risks: list[Row]) -> str:
    if not risks:
        return section("风险预警", empty_state("暂无系统风险预警。"))
    items = "".join(f"""
      <article class="risk-card {risk_class(row['level'])}">
        <div>
          <span>{esc(row_get(row, 'risk_type'))}</span>
          <strong>{esc(row_get(row, 'title'))}</strong>
        </div>
        <b>{esc(row_get(row, 'level'))}</b>
        <p>{esc(row_get(row, 'description') or row_get(row, 'evidence'))}</p>
        <em>{esc(row_get(row, 'suggestion'))}</em>
      </article>
    """ for row in risks)
    return section("风险预警", f'<div class="risk-list">{items}</div>', "按风险等级排序")


def render_coordinates(fields: list[Row]) -> str:
    """矿区坐标：对应平台“分析”页的矿区坐标块（坐标系统 + 拐点坐标）。"""
    system = field_value(fields, "coordinate_system")
    coordinates = field_value(fields, "coordinates")
    if not str(system).strip() and not str(coordinates).strip():
        return section("矿区坐标", empty_state("暂无坐标数据。"), "拐点坐标与坐标系统")
    head = f'<div class="coord-head"><span>坐标系统</span><strong>{esc(compact(system, "未识别"))}</strong></div>'
    body = f'<pre class="coord-text">{esc(coordinates)}</pre>' if str(coordinates).strip() else empty_state("暂无拐点坐标。")
    return section("矿区坐标", head + body, "拐点坐标与坐标系统")


def is_core_exploration_work(row: Row) -> bool:
    text = " ".join(row_get(row, key, "") for key in ("work_type", "item_name", "workload", "distribution", "note"))
    return bool(CORE_EXPLORATION_PATTERN.search(text))


def dash(value: object) -> str:
    return compact(value, "-") or "-"


def render_work_and_veins(exploration_works: list[Row], ore_veins: list[Row]) -> str:
    core_works = [row for row in exploration_works if is_core_exploration_work(row)]
    works = table(
        ["工程类型", "工程名称/编号", "工作量/进尺", "孔数/数量", "分布/网度", "备注"],
        ([dash(row_get(row, "work_type")), dash(row_get(row, "item_name")), dash(row_get(row, "workload")), dash(row_get(row, "hole_count")), dash(row_get(row, "distribution")), dash(row_get(row, "note"))] for row in core_works),
        "暂无核心探矿工程数据。",
    )
    veins = table(
        ["矿脉/矿体", "走向", "倾向/倾角", "分布/产状", "长度", "厚度", "资源量", "质量/品位"],
        ([row_get(row, "vein_name"), row_get(row, "strike"), row_get(row, "dip"), row_get(row, "distribution"), row_get(row, "length"), row_get(row, "thickness"), row_get(row, "resource_amount"), row_get(row, "quality")] for row in ore_veins),
        "暂无矿脉/矿体分布数据。",
    )
    return section(
        "探矿工作与矿体",
        f'<div class="split"><div class="field-group"><h3>探矿工作</h3>{works}</div>'
        f'<div class="field-group"><h3>矿脉/矿体分布</h3>{veins}</div></div>',
    )


def render_resources(resources: list[Row]) -> str:
    rows = (
        [
            row_get(row, "mineral_name"),
            base_resource_scope(row),
            row_get(row, "resource_category"),
            row_get(row, "resource_code"),
            resource_amount(row),
            resource_metal_or_mineral(row),
            row_get(row, "grade"),
            row_get(row, "data_scope"),
        ]
        for row in sorted_resources(resources)
    )
    return section(
        "资源量与品位",
        table(["矿种", "范围/口径", "类别", "编码", "矿石量", "金属/矿物量", "品位", "口径"], rows, "暂无资源量明细。"),
        "全部口径资源量、品位与分类",
    )


def render_notices(notices: list[Row]) -> str:
    if not notices:
        return section("公告与交易条件", empty_state("暂无公告信息。"))
    cards = "".join(f"""
      <article class="notice-card">
        <h3>{esc(row_get(row, 'title'))}</h3>
        <div class="notice-grid">
          <div><span>标的</span><strong>{esc(row_get(row, 'mine_name') or row_get(row, 'mining_right_name'))}</strong></div>
          <div><span>公告编号</span><strong>{esc(row_get(row, 'notice_no'))}</strong></div>
          <div><span>交易方式</span><strong>{esc(row_get(row, 'notice_type'))}</strong></div>
          <div><span>起始价</span><strong>{esc(row_get(row, 'starting_price'))}</strong></div>
          <div><span>保证金</span><strong>{esc(row_get(row, 'deposit_amount'))}</strong></div>
          <div><span>报名时间</span><strong>{esc(row_get(row, 'registration_time'))}</strong></div>
          <div><span>竞价时间</span><strong>{esc(row_get(row, 'auction_start_time'))} - {esc(row_get(row, 'auction_end_time'))}</strong></div>
          <div><span>净矿出让</span><strong>{esc(row_get(row, 'is_clean_transfer'))}</strong></div>
        </div>
        <p><b>资格要求：</b>{esc(row_get(row, 'qualification_requirements'))}</p>
        <p><b>责任/风险：</b>{esc(row_get(row, 'responsibility_summary') or row_get(row, 'risk_summary'))}</p>
      </article>
    """ for row in notices)
    return section("公告与交易条件", f'<div class="notice-list">{cards}</div>')


def render_files(files: list[Row]) -> str:
    rows = (
        [row_get(row, "file_name"), row_get(row, "document_type"), row_get(row, "parse_status"), row_get(row, "page_count")]
        for row in files
    )
    return section("资料清单", table(["文件名", "类型", "解析状态", "页数"], rows, "暂无资料文件。"), "附录")


def report_css() -> str:
    return """
    :root {
      --bg: #f0eee6;
      --panel: #faf9f5;
      --panel-2: #ffffff;
      --ink: #1f1e1d;
      --muted: #75726b;
      --line: #e3e0d5;
      --soft: #f5f3eb;
      --accent: #d97757;
      --accent-strong: #bd5d3a;
      --dark: #262624;
      --green: #5a6b42;
      --amber: #95642b;
      --red: #bf4d43;
      --serif: "Tiempos Text", Georgia, "Songti SC", "STSong", serif;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--bg);
      color: var(--ink);
      font-family: -apple-system, "PingFang SC", "Segoe UI", "Microsoft YaHei", Arial, sans-serif;
      line-height: 1.6;
    }
    h1, h2, h3 { font-family: var(--serif); font-weight: 600; letter-spacing: 0.01em; }
    .page {
      width: min(1180px, calc(100% - 48px));
      margin: 24px auto 48px;
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 16px;
      overflow: hidden;
      box-shadow: 0 18px 48px rgba(38, 38, 36, 0.10);
    }
    .hero {
      padding: 30px 34px;
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto;
      gap: 24px;
      background: linear-gradient(135deg, #262624 0%, #3a2c25 55%, #d97757 135%);
      color: #faf9f5;
    }
    .hero h1 { margin: 0 0 8px; font-size: 28px; line-height: 1.2; }
    .hero p { margin: 0; color: rgba(250, 249, 245, 0.74); }
    .badge {
      align-self: start;
      min-width: 104px;
      padding: 8px 14px;
      border-radius: 10px;
      background: rgba(250, 249, 245, 0.16);
      text-align: center;
      font-weight: 700;
    }
    .badge.risk-high { background: rgba(191, 77, 67, 0.9); }
    .badge.risk-mid { background: rgba(149, 100, 43, 0.9); }
    .badge.risk-low { background: rgba(90, 107, 66, 0.9); }
    .content { padding: 26px 34px 38px; }
    .section { margin-top: 30px; break-inside: avoid; }
    .section:first-child { margin-top: 0; }
    .section-title {
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      gap: 18px;
      margin-bottom: 14px;
      border-bottom: 2px solid var(--accent);
      padding-bottom: 8px;
    }
    h2 { margin: 0; font-size: 20px; }
    h3 { margin: 0 0 10px; font-size: 15px; }
    .section-kicker { color: var(--muted); font-size: 12px; }
    .metric-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
    .metric, .summary-callout, .notice-card, .risk-card, .empty {
      border: 1px solid var(--line);
      border-radius: 10px;
      background: var(--panel-2);
    }
    .metric { min-height: 84px; padding: 12px 14px; display: grid; align-content: start; gap: 6px; }
    .metric span, .notice-grid span, .map-meta span { color: var(--muted); font-size: 12px; font-weight: 600; }
    .metric strong { font-size: 15px; overflow-wrap: anywhere; }
    .metric.risk-high { border-color: rgba(191, 77, 67, 0.45); background: #fbeae6; }
    .metric.risk-mid { border-color: rgba(149, 100, 43, 0.4); background: #f7efde; }
    .metric.risk-low { border-color: rgba(90, 107, 66, 0.4); background: #eef0e3; }
    .overview-caption { margin: 12px 0 0; color: var(--muted); font-size: 13px; }
    .summary-callout { margin-top: 14px; padding: 14px 16px; background: var(--soft); }
    .summary-callout span { color: var(--muted); font-size: 12px; font-weight: 700; }
    .summary-callout p { margin: 6px 0 0; font-size: 15px; }
    .subsection, .field-group { margin-top: 18px; }
    .notice-grid, .map-meta { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
    .notice-grid div, .map-meta div {
      padding: 10px 12px;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: var(--soft);
    }
    .notice-grid strong, .map-meta strong { display: block; margin-top: 4px; overflow-wrap: anywhere; }
    .map-shot { margin: 0 0 12px; }
    .map-shot img { width: 100%; max-height: 620px; object-fit: contain; border: 1px solid var(--line); border-radius: 10px; }
    .map-shot figcaption { margin-top: 6px; color: var(--muted); font-size: 12px; }
    .coord-head {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 14px;
      padding: 10px 14px;
      margin-bottom: 10px;
      border: 1px solid var(--line);
      border-radius: 10px;
      background: var(--soft);
    }
    .coord-head span { color: var(--muted); font-size: 12px; font-weight: 600; }
    .coord-text {
      margin: 0;
      padding: 12px 14px;
      border: 1px solid var(--line);
      border-radius: 10px;
      background: var(--soft);
      font-family: "SFMono-Regular", Consolas, Menlo, monospace;
      font-size: 12px;
      line-height: 1.5;
      white-space: pre-wrap;
      word-break: break-all;
      max-height: 360px;
      overflow: auto;
    }
    .table-wrap { overflow-x: auto; border: 1px solid var(--line); border-radius: 10px; }
    table { width: 100%; border-collapse: collapse; font-size: 12px; background: var(--panel-2); }
    th, td { border-bottom: 1px solid var(--line); padding: 8px 10px; vertical-align: top; text-align: left; }
    th { background: var(--soft); color: #57544d; white-space: nowrap; }
    td { overflow-wrap: anywhere; }
    .split { display: grid; gap: 16px; }
    .risk-list, .notice-list { display: grid; gap: 10px; }
    .risk-card { padding: 12px 14px; display: grid; grid-template-columns: 1fr auto; gap: 8px 14px; }
    .risk-card div span { display: block; color: var(--muted); font-size: 12px; }
    .risk-card b { align-self: start; padding: 3px 10px; border-radius: 999px; background: var(--soft); font-size: 12px; }
    .risk-card p, .risk-card em { grid-column: 1 / -1; margin: 0; }
    .risk-card em { color: var(--muted); font-style: normal; }
    .risk-card.risk-high b { background: #f6e0dd; color: var(--red); }
    .risk-card.risk-mid b { background: #f4e7cd; color: var(--amber); }
    .risk-card.risk-low b { background: #e8ebdc; color: var(--green); }
    .notice-card { padding: 14px 16px; }
    .notice-card p { margin: 10px 0 0; color: #40403e; }
    .empty { padding: 16px; color: var(--muted); background: var(--soft); }
    @media (max-width: 820px) {
      .page { width: 100%; margin: 0; border-radius: 0; }
      .hero, .content { padding-left: 18px; padding-right: 18px; }
      .hero, .metric-grid, .notice-grid, .map-meta { grid-template-columns: 1fr; }
    }
    @media print {
      body { background: #fff; }
      .page { width: 100%; margin: 0; border: 0; border-radius: 0; box-shadow: none; }
      .hero { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
      .section { page-break-inside: avoid; }
    }
    """


def generate_summary_report(project_id: str, map_snapshot: dict[str, object] | None = None) -> dict[str, str]:
    with connect() as conn:
        project = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if not project:
            raise ValueError("项目不存在")
        files = conn.execute("SELECT * FROM project_files WHERE project_id = ? ORDER BY created_at", (project_id,)).fetchall()
        fields = conn.execute("SELECT * FROM extracted_fields WHERE project_id = ? ORDER BY module, field_label", (project_id,)).fetchall()
        resources = conn.execute("SELECT * FROM resource_items WHERE project_id = ? ORDER BY mineral_name, resource_category", (project_id,)).fetchall()
        exploration_works = conn.execute("SELECT * FROM exploration_works WHERE project_id = ? ORDER BY created_at", (project_id,)).fetchall()
        ore_veins = conn.execute("SELECT * FROM ore_veins WHERE project_id = ? ORDER BY created_at", (project_id,)).fetchall()
        risks = conn.execute("SELECT * FROM risks WHERE project_id = ? ORDER BY CASE level WHEN '高' THEN 1 WHEN '中' THEN 2 WHEN '低' THEN 3 ELSE 4 END", (project_id,)).fetchall()
        notices = conn.execute("SELECT * FROM auction_notices WHERE project_id = ? ORDER BY created_at DESC", (project_id,)).fetchall()

    project_dir = REPORT_DIR / project_id
    project_dir.mkdir(parents=True, exist_ok=True)
    report_id = new_id("report")
    path = project_dir / f"{report_id}.html"
    generated_at = now()
    risk_level = highest_risk_level(risks, project["risk_level"])
    # 板块顺序对齐平台“总览 → 分析”流程：
    # 总览 → 空间核验 → 关键字段 → 风险预警 → 矿区坐标 → 探矿工作与矿体 → 资源量 → 公告 → 资料清单。
    body = "\n".join([
        render_overview(project, fields, risks, resources, notices, files),
        render_map_section(project, map_snapshot),
        render_fields(fields),
        render_risks(risks),
        render_coordinates(fields),
        render_work_and_veins(exploration_works, ore_veins),
        render_resources(resources),
        render_notices(notices),
        render_files(files),
    ])
    html_text = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(project['name'])} - 系统分析摘要</title>
  <style>{report_css()}</style>
</head>
<body>
  <main class="page">
    <header class="hero">
      <div>
        <h1>{esc(project['name'])}</h1>
        <p>系统分析摘要 · 生成时间：{esc(generated_at)}</p>
      </div>
      <div class="badge {risk_class(risk_level)}">风险：{esc(risk_level)}</div>
    </header>
    <div class="content">
      {body}
    </div>
  </main>
</body>
</html>"""
    path.write_text(html_text, encoding="utf-8")
    with connect() as conn:
        conn.execute(
            "INSERT INTO reports (id, project_id, report_type, title, file_path, generated_at, created_by) VALUES (?, ?, 'summary_html', ?, ?, ?, 'default')",
            (report_id, project_id, f"{project['name']} - 系统分析摘要", str(path), generated_at),
        )
    return {"id": report_id, "title": f"{project['name']} - 系统分析摘要", "file_path": str(path), "generated_at": generated_at}
