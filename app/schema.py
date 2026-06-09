"""共享数据列定义。

历史上公告字段列表分散在 server.py、analysis.py、db.py 三处，改一个字段要同步三处、
极易漂移。这里作为单一来源，其他模块统一从这里导入。
"""

from __future__ import annotations

# 由 DeepSeek 从公告正文抽取的字段（顺序即提示/解析顺序）。
NOTICE_AI_FIELDS: tuple[str, ...] = (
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

# 抓取/元数据字段，来自 fetch_notice 而非 LLM，重新分析时不应覆盖。
NOTICE_SEED_FIELDS: tuple[str, ...] = ("url", "source_site", "raw_html_path", "raw_text")

# auction_notices 写入/读取时使用的数据列（不含 id/project_id/created_at/updated_at）。
AUCTION_NOTICE_COLUMNS: tuple[str, ...] = (*NOTICE_SEED_FIELDS, *NOTICE_AI_FIELDS)

# LLM 返回 JSON 中按 NOTICE_RESULT_KEYS 取值；与 AI 字段一致。
NOTICE_RESULT_KEYS: tuple[str, ...] = NOTICE_AI_FIELDS

# 这些字段在数据库中以 JSON 文本存储。
NOTICE_JSON_KEYS: frozenset[str] = frozenset({"risk_items", "source_quotes"})
