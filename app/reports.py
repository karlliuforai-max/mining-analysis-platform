from __future__ import annotations

import html
from pathlib import Path

try:
    from .db import REPORT_DIR, connect, new_id, now
except ImportError:
    from db import REPORT_DIR, connect, new_id, now


def esc(value: object) -> str:
    return html.escape("" if value is None else str(value))


def generate_summary_report(project_id: str) -> dict[str, str]:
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
    html_text = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>{esc(project['name'])} - 系统分析摘要</title>
  <style>
    body {{ font-family: "Microsoft YaHei", Arial, sans-serif; margin: 32px; color: #1f2933; }}
    h1 {{ font-size: 24px; margin-bottom: 8px; }}
    h2 {{ font-size: 17px; margin-top: 28px; border-bottom: 1px solid #d8dee6; padding-bottom: 6px; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 10px; font-size: 13px; }}
    th, td {{ border: 1px solid #d8dee6; padding: 8px; vertical-align: top; }}
    th {{ background: #f3f6f8; text-align: left; }}
    .meta {{ color: #64748b; font-size: 12px; }}
    .risk-high {{ color: #b42318; font-weight: 700; }}
    .risk-mid {{ color: #b54708; font-weight: 700; }}
    @media print {{ body {{ margin: 16mm; }} }}
  </style>
</head>
<body>
  <h1>{esc(project['name'])} - 系统分析摘要</h1>
  <div class="meta">生成时间：{esc(generated_at)}</div>

  <h2>项目基础信息</h2>
  <table>
    <tr><th>矿山/矿权</th><td>{esc(project['mine_name'])}</td><th>矿种</th><td>{esc(project['mineral_type'])}</td></tr>
    <tr><th>矿权类型</th><td>{esc(project['right_type'])}</td><th>位置</th><td>{esc(project['location'])}</td></tr>
    <tr><th>面积</th><td>{esc(project['area'])}</td><th>矿权有效期</th><td>{esc(project['valid_until'] if 'valid_until' in project.keys() else '')}</td></tr>
    <tr><th>采高范围</th><td>{esc(project['mining_elevation'] if 'mining_elevation' in project.keys() else '')}</td><th>勘查程度</th><td>{esc(project['exploration_level'])}</td></tr>
    <tr><th>风险等级</th><td colspan="3">{esc(project['risk_level'])}</td></tr>
    <tr><th>资源量摘要</th><td colspan="3">{esc(project['resource_summary'])}</td></tr>
  </table>

  <h2>资料清单</h2>
  <table><tr><th>文件名</th><th>类型</th><th>解析状态</th><th>页数</th></tr>
    {''.join(f"<tr><td>{esc(row['file_name'])}</td><td>{esc(row['document_type'])}</td><td>{esc(row['parse_status'])}</td><td>{esc(row['page_count'])}</td></tr>" for row in files)}
  </table>

  <h2>结构化字段</h2>
  <table><tr><th>模块</th><th>字段</th><th>采用值</th><th>置信度</th></tr>
    {''.join(f"<tr><td>{esc(row['module'])}</td><td>{esc(row['field_label'])}</td><td>{esc(row['final_value'])}</td><td>{esc(row['confidence'])}</td></tr>" for row in fields)}
  </table>

  <h2>资源量</h2>
  <table><tr><th>矿种</th><th>范围/来源口径</th><th>类别</th><th>编码</th><th>矿石量</th><th>金属/矿物量</th><th>品位</th><th>口径</th></tr>
    {''.join(f"<tr><td>{esc(row['mineral_name'])}</td><td>{esc(row['resource_scope'] if 'resource_scope' in row.keys() else '')}</td><td>{esc(row['resource_category'])}</td><td>{esc(row['resource_code'])}</td><td>{esc(row['ore_amount'])}</td><td>{esc(row['metal_amount'] or row['mineral_amount'])}</td><td>{esc(row['grade'])}</td><td>{esc(row['data_scope'])}</td></tr>" for row in resources)}
  </table>

  <h2>探矿工作</h2>
  <table><tr><th>工作类型</th><th>工程名称/编号</th><th>工作量/进尺</th><th>孔数/数量</th><th>分布/网度</th><th>备注</th></tr>
    {''.join(f"<tr><td>{esc(row['work_type'])}</td><td>{esc(row['item_name'])}</td><td>{esc(row['workload'])}</td><td>{esc(row['hole_count'])}</td><td>{esc(row['distribution'])}</td><td>{esc(row['note'])}</td></tr>" for row in exploration_works) or '<tr><td colspan="6">暂无探矿工作数据</td></tr>'}
  </table>

  <h2>矿脉/矿体分布</h2>
  <table><tr><th>矿脉/矿体</th><th>走向</th><th>倾向/倾角</th><th>分布/产状</th><th>长度</th><th>厚度</th><th>资源量</th><th>质量/品位</th></tr>
    {''.join(f"<tr><td>{esc(row['vein_name'])}</td><td>{esc(row['strike'])}</td><td>{esc(row['dip'])}</td><td>{esc(row['distribution'])}</td><td>{esc(row['length'])}</td><td>{esc(row['thickness'])}</td><td>{esc(row['resource_amount'])}</td><td>{esc(row['quality'])}</td></tr>" for row in ore_veins) or '<tr><td colspan="8">暂无矿脉/矿体数据</td></tr>'}
  </table>

  <h2>风险预警</h2>
  <table><tr><th>等级</th><th>类型</th><th>标题</th><th>说明</th><th>建议</th></tr>
    {''.join(f"<tr><td>{esc(row['level'])}</td><td>{esc(row['risk_type'])}</td><td>{esc(row['title'])}</td><td>{esc(row['description'])}</td><td>{esc(row['suggestion'])}</td></tr>" for row in risks)}
  </table>

  <h2>公告信息</h2>
  <table><tr><th>标题</th><th>标的</th><th>交易条件</th><th>时间节点</th><th>资格/责任/风险</th></tr>
    {''.join(f"<tr><td>{esc(row['title'])}<br>{esc(row['notice_no'])}<br>{esc(row['source_site'])}</td><td>{esc(row['mine_name'] or row['mining_right_name'])}<br>矿种：{esc(row['mineral_type'])}<br>位置：{esc(row['location'])}<br>面积：{esc(row['area'])}<br>储量：{esc(row['reserve_summary'])}</td><td>方式：{esc(row['notice_type'])}<br>起始价：{esc(row['starting_price'])}<br>加价：{esc(row['bid_increment'])}<br>底价：{esc(row['has_reserve_price'] if 'has_reserve_price' in row.keys() else '')}<br>保证金：{esc(row['deposit_amount'])}</td><td>报名：{esc(row['registration_time'])}<br>保证金截止：{esc(row['deposit_deadline'])}<br>开始：{esc(row['auction_start_time'])}<br>截止：{esc(row['auction_end_time'])}</td><td>资格：{esc(row['qualification_requirements'])}<br>责任：{esc(row['responsibility_summary'] if 'responsibility_summary' in row.keys() else '')}<br>净矿：{esc(row['is_clean_transfer'])}<br>风险：{esc(row['risk_summary'])}</td></tr>" for row in notices)}
  </table>
</body>
</html>"""
    path.write_text(html_text, encoding="utf-8")
    with connect() as conn:
        conn.execute(
            "INSERT INTO reports (id, project_id, report_type, title, file_path, generated_at, created_by) VALUES (?, ?, 'summary_html', ?, ?, ?, 'default')",
            (report_id, project_id, f"{project['name']} - 系统分析摘要", str(path), generated_at),
        )
    return {"id": report_id, "title": f"{project['name']} - 系统分析摘要", "file_path": str(path), "generated_at": generated_at}
