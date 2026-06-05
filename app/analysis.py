from __future__ import annotations

import re
from typing import Any

try:
    from .db import connect, new_id, now, replace_project_resources, upsert_field
except ImportError:
    from db import connect, new_id, now, replace_project_resources, upsert_field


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
    ("right", "right_type", "矿权类型", [r"(探矿权|采矿权)"]),
    ("right", "right_no", "矿权编号", [r"(?:采矿许可证|许可证|矿权编号|证号)\s*[，,:： ]+\s*([A-Z0-9]{8,})"]),
    ("right", "valid_until", "矿权截止日期", [r"有效期至\s*([0-9]{4}\s*年\s*[0-9]{1,2}\s*月\s*[0-9]{1,2}\s*日)"]),
    ("right", "area", "矿区面积", [r"矿区面积\s*[：: ]+\s*([0-9.]+\s*(?:km2|平方千米|平方公里))", r"面积\s*[：:]\s*([0-9.]+\s*(?:km2|平方千米|平方公里))"]),
    ("resource", "mineral_type", "矿种", [r"开采主矿种\s*([^\n\r。；;]{1,40})", r"开采矿种\s*[：:]\s*([^\n\r。；;]{1,40})", r"矿种\s*[：:]\s*([^\n\r。；;]{1,40})"]),
    ("resource", "resource_summary", "资源量情况", [r"((?:保有|查明|探明|控制|推断|合计)[^。；;]{10,260}(?:万吨|千吨|万m3|万立方米))"]),
    ("development", "mining_method", "开采方式", [r"开采方式\s*[：: ]+\s*(露天\+地下|露天开采|地下开采|露天|地下)", r"(露天开采|地下开采)"]),
    ("development", "production_scale", "生产规模", [r"生产规模\s*[：: ]+\s*([0-9.]+\s*万?[吨立方米m3]+/?年)", r"拟建设生产规模[^0-9]{0,20}([0-9.]+\s*万?[吨立方米m3]+/?年)"]),
    ("development", "service_life", "服务年限", [r"服务年限\s*[：: ]*\s*([0-9.]+\s*年)"]),
    ("development", "recoverable_reserve", "可采储量", [r"可采储量\s*[：: ]*\s*([0-9.]+\s*(?:万吨|千吨|万m3|万立方米))"]),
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


def extract_resources(text: str) -> list[dict[str, Any]]:
    compact = normalize_space(text)
    mineral = first_match(compact, [r"开采主矿种\s*([^\s，。；;]{1,20})", r"开采矿种\s*[：:]\s*([^\s，。；;]{1,20})", r"矿种\s*[：:]\s*([^\s，。；;]{1,20})"])
    resources: list[dict[str, Any]] = []
    patterns = [
        ("measured", "探明资源量", r"探明资源量\s*([0-9.]+)\s*(万吨|千吨|万m3|万立方米)?"),
        ("controlled", "控制资源量", r"控制资源量\s*([0-9.]+)\s*(万吨|千吨|万m3|万立方米)?"),
        ("inferred", "推断资源量", r"推断资源量\s*([0-9.]+)\s*(万吨|千吨|万m3|万立方米)?"),
        ("total", "合计资源量", r"合计(?:资源量)?\s*([0-9.]+)\s*(万吨|千吨|万m3|万立方米)?"),
        ("controlled", "332", r"332[）)]?\s*([0-9.]+)\s*(万吨|千吨|万m3|万立方米)?"),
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


def analyze_geology(project_id: str) -> dict[str, Any]:
    text = collect_project_text(project_id)
    if not text.strip():
        raise ValueError("项目下暂无已解析文本，请先解析文件")
    compact = normalize_space(text)
    with connect() as conn:
        for module, key, label, patterns in FIELD_DEFS:
            value = first_match(compact, patterns)
            refs = [{"quote": snippet(compact, value[:12])}] if value else []
            upsert_field(conn, project_id, module, key, label, value, 0.55 if value else 0.1, refs)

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
                values.get("mining_method"),
                values.get("production_scale"),
                values.get("resource_summary"),
                risk_level_from_count(high, medium),
                now(),
                project_id,
            ),
        )
    return {"fields": len(FIELD_DEFS), "resources": len(resources), "risks": len(risks)}


def analyze_notice_text(text: str, seed: dict[str, Any]) -> dict[str, Any]:
    compact = normalize_space(text)
    title = seed.get("title") or first_match(compact, [r"([\u4e00-\u9fa5A-Za-z0-9（）()《》\-—·\s]{6,120}(?:公告|公示))"])
    notice_type = "拍卖" if "拍卖" in compact[:1000] else "挂牌" if "挂牌" in compact[:1000] else "协议" if "协议" in compact[:1000] else "未知"
    risk_text = first_match(compact, [r"风险提示\s*(.*?)(?:[一二三四五六七八九十]、|失信|其他需要说明|银行账号|$)"])
    is_clean = "非净矿" if "非净矿" in compact else "净矿" if "净矿出让" in compact else "未说明"
    return {
        **seed,
        "title": title,
        "notice_no": first_match(compact, [r"公告文号\s*[：:]\s*([^\s）)]+)", r"([^\s]{2,20}〔20\d{2}〕\d+号)"]),
        "publish_date": seed.get("publish_date") or first_match(compact, [r"发布时间[：: ]+([0-9]{4}[-年][0-9]{1,2}[-月][0-9]{1,2}(?:\s+[0-9:]+)?)", r"发布日期[：: ]+([0-9]{4}[-年][0-9]{1,2}[-月][0-9]{1,2}(?:\s+[0-9:]+)?)"]),
        "notice_type": notice_type,
        "transferor": first_match(compact, [r"出让人\s*名称\s*[：:]\s*([^\s。；;]{2,80})", r"出让人[：:]\s*([^\s。；;]{2,80})"]),
        "trading_platform": first_match(compact, [r"(?:交易平台|交易机构)\s*名称\s*[：:]\s*([^\s。；;]{2,100})", r"交易机构[：:]\s*([^\s。；;]{2,100})"]),
        "mine_name": first_match(compact, [r"矿山名称\s*[：:]\s*([^\s。；;]{2,100})"]),
        "mining_right_name": first_match(compact, [r"矿业权名称\s*[：:]\s*([^\s。；;]{2,120})", r"项目名称\s*[：:]\s*([^\s。；;]{2,120})"]),
        "mining_right_no": first_match(compact, [r"矿业权编号\s*[：:]\s*([A-Z0-9]+)"]),
        "mineral_type": first_match(compact, [r"(?:开采矿种|矿种)\s*[：:]\s*([^\s。；;]{1,40})"]),
        "location": first_match(compact, [r"地理位置\s*[：:]\s*([^\s。；;]{2,120})"]),
        "area": first_match(compact, [r"面积(?:（[^）]+）)?\s*[：:]\s*([0-9.]+\s*(?:平方千米|平方公里|km2)?)"]),
        "transfer_years": first_match(compact, [r"出让年限(?:（年）)?\s*[：:]\s*([0-9.]+\s*年?)", r"拟出让年限(?:（年）)?\s*[：:]\s*([0-9.]+\s*年?)"]),
        "reserve_summary": first_match(compact, [r"资源储量\s*[：:]\s*([^。；;]{5,260})"]),
        "starting_price": first_match(compact, [r"(?:起始价|起拍价)(?:（万元）)?\s*[：:]\s*([0-9.]+\s*万元?)"]),
        "bid_increment": first_match(compact, [r"(?:增价幅度|加价幅度)(?:（万元/次）)?\s*[：:]\s*([0-9.]+\s*万元?/?.*?)\s"]),
        "deposit_amount": first_match(compact, [r"保证金金额(?:（万元）)?\s*[：:]\s*([0-9.]+\s*万元?)", r"竞买保证金\s*([0-9.]+\s*万元?)"]),
        "deposit_method": first_match(compact, [r"保证金[^。；;]{0,20}(缴纳|交纳)[^。；;]{0,180}"]),
        "registration_time": first_match(compact, [r"(?:申请人|竞买申请人).*?(20\d{2}[-年]\d{1,2}[-月]\d{1,2}.*?至.*?(?:止|前|00))"]),
        "deposit_deadline": first_match(compact, [r"保证金[^。；;]{0,60}(20\d{2}[-年]\d{1,2}[-月]\d{1,2}[^。；;]{0,40})"]),
        "auction_start_time": first_match(compact, [r"(?:挂牌期限|挂牌时间|拍卖时间)[：:]\s*(20\d{2}[-年]\d{1,2}[-月]\d{1,2}[^。；;]{0,80})"]),
        "auction_end_time": first_match(compact, [r"(?:挂牌截止|拍卖截止)[：:]\s*(20\d{2}[-年]\d{1,2}[-月]\d{1,2}[^。；;]{0,80})"]),
        "qualification_requirements": first_match(compact, [r"竞买人资格要求\s*(.*?)(?:[一二三四五六七八九十]、|申请|挂牌|拍卖|$)"]),
        "risk_summary": risk_text,
        "is_clean_transfer": is_clean,
    }
