from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4


ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
REPORT_DIR = DATA_DIR / "reports"
DB_PATH = DATA_DIR / "mining_platform.sqlite3"


AUCTION_NOTICE_EXTRA_COLUMNS = {
    "right_type": "TEXT",
    "coordinates": "TEXT",
    "elevation": "TEXT",
    "mining_method": "TEXT",
    "production_scale": "TEXT",
    "has_reserve_price": "TEXT",
    "application_materials": "TEXT",
    "payment_requirements": "TEXT",
    "bank_account": "TEXT",
    "contact_info": "TEXT",
    "responsibility_summary": "TEXT",
    "risk_items": "TEXT",
    "source_quotes": "TEXT",
}

MAP_GEOMETRY_EXTRA_COLUMNS = {
    "name": "TEXT",
    "source_type": "TEXT",
    "coordinate_format": "TEXT",
}

PROJECT_EXTRA_COLUMNS = {
    "valid_until": "TEXT",
    "mining_elevation": "TEXT",
    "sort_order": "INTEGER",  # 侧栏项目顺序，可拖动调整；NULL 表示未手动排序
}

RESOURCE_ITEM_EXTRA_COLUMNS = {
    "resource_scope": "TEXT",
}

# 当前 schema 版本。变更结构时：能用幂等的 CREATE/ALTER 表达就放进基线，
# 需要数据迁移或有序变更则加入 MIGRATIONS 并把版本号 +1。
# v2：新增 exploration_works（探矿工作）、ore_veins（矿脉分布）表。
SCHEMA_VERSION = 2

# 在已有数据库上幂等补列（按列是否存在判断），兼容旧版本逐表 ALTER 的历史数据。
_ENSURE_COLUMNS: dict[str, dict[str, str]] = {
    "auction_notices": AUCTION_NOTICE_EXTRA_COLUMNS,
    "map_geometries": MAP_GEOMETRY_EXTRA_COLUMNS,
    "projects": PROJECT_EXTRA_COLUMNS,
    "resource_items": RESOURCE_ITEM_EXTRA_COLUMNS,
    # OCR 置信度列：字段已在 document_pages 基线中，这里为早于该列的旧库补上。
    "document_pages": {"ocr_confidence": "REAL"},
}

# 外键列索引：列表/详情查询都按 project_id / file_id 过滤，没有索引会全表扫描。
_INDEXES: tuple[str, ...] = (
    "CREATE INDEX IF NOT EXISTS idx_project_files_project ON project_files(project_id)",
    "CREATE INDEX IF NOT EXISTS idx_document_pages_file ON document_pages(file_id)",
    "CREATE INDEX IF NOT EXISTS idx_extracted_fields_project ON extracted_fields(project_id)",
    "CREATE INDEX IF NOT EXISTS idx_resource_items_project ON resource_items(project_id)",
    "CREATE INDEX IF NOT EXISTS idx_ore_bodies_project ON ore_bodies(project_id)",
    "CREATE INDEX IF NOT EXISTS idx_risks_project ON risks(project_id)",
    "CREATE INDEX IF NOT EXISTS idx_auction_notices_project ON auction_notices(project_id)",
    "CREATE INDEX IF NOT EXISTS idx_map_geometries_project ON map_geometries(project_id)",
    "CREATE INDEX IF NOT EXISTS idx_reports_project ON reports(project_id)",
    "CREATE INDEX IF NOT EXISTS idx_exploration_works_project ON exploration_works(project_id)",
    "CREATE INDEX IF NOT EXISTS idx_ore_veins_project ON ore_veins(project_id)",
)

# 未来的有序迁移：键为目标版本号，值为该版本要执行的 SQL。
# 仅当数据库 user_version 小于该键时执行，执行完写回 user_version。
_MIGRATIONS: dict[int, tuple[str, ...]] = {}


def _ensure_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    for name, definition in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def _run_migrations(conn: sqlite3.Connection) -> None:
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    for version in sorted(_MIGRATIONS):
        if version > current:
            for statement in _MIGRATIONS[version]:
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {int(version)}")
    if current < SCHEMA_VERSION:
        conn.execute(f"PRAGMA user_version = {int(SCHEMA_VERSION)}")


def now() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:16]}"


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(exist_ok=True)
    UPLOAD_DIR.mkdir(exist_ok=True)
    REPORT_DIR.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    # WAL 允许读写并发，busy_timeout 让并发写排队而不是立即报 "database is locked"。
    # ThreadingHTTPServer 下多个请求线程会同时访问数据库，这两项是必需的。
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    data = dict(row)
    for key in ("source_refs", "raw_coordinates", "normalized_coordinates", "risk_items", "source_quotes"):
        if key in data and data[key]:
            try:
                data[key] = json.loads(data[key])
            except json.JSONDecodeError:
                pass
    return data


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [row_to_dict(row) or {} for row in rows]


def init_db() -> None:
    with connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL DEFAULT 'default',
                name TEXT NOT NULL,
                mine_name TEXT,
                mineral_type TEXT,
                right_type TEXT,
                location TEXT,
                area TEXT,
                valid_until TEXT,
                mining_elevation TEXT,
                exploration_level TEXT,
                mining_method TEXT,
                production_scale TEXT,
                resource_summary TEXT,
                development_stage TEXT,
                risk_level TEXT NOT NULL DEFAULT '未评估',
                status TEXT NOT NULL DEFAULT 'draft',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS project_files (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                file_name TEXT NOT NULL,
                file_type TEXT,
                mime_type TEXT,
                file_size INTEGER NOT NULL DEFAULT 0,
                storage_path TEXT NOT NULL,
                document_type TEXT,
                parse_status TEXT NOT NULL DEFAULT '未解析',
                ocr_required INTEGER NOT NULL DEFAULT 0,
                page_count INTEGER NOT NULL DEFAULT 0,
                text_hash TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS document_pages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_id TEXT NOT NULL,
                page_number INTEGER NOT NULL,
                text TEXT NOT NULL,
                ocr_confidence REAL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(file_id) REFERENCES project_files(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS extracted_fields (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                module TEXT NOT NULL,
                field_key TEXT NOT NULL,
                field_label TEXT NOT NULL,
                ai_value TEXT,
                user_value TEXT,
                final_value TEXT,
                confidence REAL NOT NULL DEFAULT 0,
                source_refs TEXT,
                updated_by TEXT,
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, module, field_key),
                FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS resource_items (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                mineral_name TEXT,
                resource_category TEXT NOT NULL,
                resource_code TEXT,
                ore_amount TEXT,
                metal_amount TEXT,
                mineral_amount TEXT,
                grade TEXT,
                unit TEXT,
                resource_scope TEXT,
                data_scope TEXT,
                source_refs TEXT,
                user_note TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS ore_bodies (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                body_no TEXT,
                body_name TEXT,
                length TEXT,
                width TEXT,
                thickness TEXT,
                strike TEXT,
                dip TEXT,
                dip_angle TEXT,
                area TEXT,
                volume TEXT,
                ore_amount TEXT,
                metal_amount TEXT,
                grade TEXT,
                source_refs TEXT,
                FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS risks (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                risk_type TEXT NOT NULL,
                title TEXT NOT NULL,
                level TEXT NOT NULL,
                description TEXT,
                evidence TEXT,
                suggestion TEXT,
                user_note TEXT,
                status TEXT NOT NULL DEFAULT 'open',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS auction_notices (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                url TEXT NOT NULL,
                title TEXT,
                notice_no TEXT,
                publish_date TEXT,
                source_site TEXT,
                transferor TEXT,
                trading_platform TEXT,
                notice_type TEXT,
                right_type TEXT,
                mine_name TEXT,
                mining_right_name TEXT,
                mining_right_no TEXT,
                mineral_type TEXT,
                location TEXT,
                area TEXT,
                coordinates TEXT,
                elevation TEXT,
                transfer_years TEXT,
                reserve_summary TEXT,
                mining_method TEXT,
                production_scale TEXT,
                starting_price TEXT,
                bid_increment TEXT,
                has_reserve_price TEXT,
                deposit_amount TEXT,
                deposit_method TEXT,
                registration_time TEXT,
                deposit_deadline TEXT,
                auction_start_time TEXT,
                auction_end_time TEXT,
                qualification_requirements TEXT,
                application_materials TEXT,
                payment_requirements TEXT,
                bank_account TEXT,
                contact_info TEXT,
                responsibility_summary TEXT,
                risk_summary TEXT,
                risk_items TEXT,
                is_clean_transfer TEXT,
                source_quotes TEXT,
                raw_html_path TEXT,
                raw_text TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS map_geometries (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                geometry_type TEXT NOT NULL,
                coordinate_system TEXT,
                raw_coordinates TEXT,
                normalized_coordinates TEXT,
                conversion_status TEXT,
                source_refs TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS reports (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                report_type TEXT NOT NULL,
                title TEXT NOT NULL,
                file_path TEXT NOT NULL,
                generated_at TEXT NOT NULL,
                created_by TEXT,
                FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                project_id TEXT,
                job_type TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                result TEXT,
                error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS exploration_works (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                work_type TEXT,
                item_name TEXT,
                workload TEXT,
                hole_count TEXT,
                distribution TEXT,
                note TEXT,
                source_refs TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS ore_veins (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                vein_name TEXT,
                strike TEXT,
                dip TEXT,
                distribution TEXT,
                length TEXT,
                thickness TEXT,
                resource_amount TEXT,
                quality TEXT,
                note TEXT,
                source_refs TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
            );
            """
        )
        for table, columns in _ENSURE_COLUMNS.items():
            _ensure_columns(conn, table, columns)
        for index_sql in _INDEXES:
            conn.execute(index_sql)
        _run_migrations(conn)


def update_project_fields(
    conn: sqlite3.Connection,
    project_id: str,
    values: dict[str, Any],
    *,
    extra_assignments: list[str] | None = None,
    extra_params: tuple[Any, ...] = (),
    stamp: str | None = None,
) -> None:
    """用 COALESCE(?, col) 方式批量更新 projects 字段，仅在新值非 None 时覆盖原值。

    extra_assignments 追加非 COALESCE 的赋值（例如 "risk_level = ?" 或 "status = 'analyzed'"），
    其占位参数由 extra_params 按顺序提供。updated_at 自动写入。
    """
    stamp = stamp or now()
    assignments = [f"{col} = COALESCE(?, {col})" for col in values]
    params: list[Any] = list(values.values())
    if extra_assignments:
        assignments.extend(extra_assignments)
        params.extend(extra_params)
    assignments.append("updated_at = ?")
    params.append(stamp)
    params.append(project_id)
    conn.execute(f"UPDATE projects SET {', '.join(assignments)} WHERE id = ?", params)


def upsert_field(
    conn: sqlite3.Connection,
    project_id: str,
    module: str,
    key: str,
    label: str,
    value: str | None,
    confidence: float = 0.65,
    source_refs: list[dict[str, Any]] | None = None,
) -> None:
    stamp = now()
    refs = json.dumps(source_refs or [], ensure_ascii=False)
    conn.execute(
        """
        INSERT INTO extracted_fields (
            id, project_id, module, field_key, field_label, ai_value, final_value,
            confidence, source_refs, updated_by, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'ai', ?)
        ON CONFLICT(project_id, module, field_key) DO UPDATE SET
            ai_value = excluded.ai_value,
            final_value = COALESCE(extracted_fields.user_value, excluded.ai_value),
            confidence = excluded.confidence,
            source_refs = excluded.source_refs,
            updated_by = 'ai',
            updated_at = excluded.updated_at
        """,
        (
            new_id("field"),
            project_id,
            module,
            key,
            label,
            value,
            value,
            confidence,
            refs,
            stamp,
        ),
    )


def replace_project_resources(
    conn: sqlite3.Connection, project_id: str, resources: list[dict[str, Any]]
) -> None:
    conn.execute("DELETE FROM resource_items WHERE project_id = ?", (project_id,))
    stamp = now()
    for item in resources:
        conn.execute(
            """
            INSERT INTO resource_items (
                id, project_id, mineral_name, resource_category, resource_code,
                ore_amount, metal_amount, mineral_amount, grade, unit, resource_scope, data_scope,
                source_refs, user_note, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_id("res"),
                project_id,
                item.get("mineral_name"),
                item.get("resource_category") or "unknown",
                item.get("resource_code"),
                item.get("ore_amount"),
                item.get("metal_amount"),
                item.get("mineral_amount"),
                item.get("grade"),
                item.get("unit"),
                item.get("resource_scope"),
                item.get("data_scope"),
                json.dumps(item.get("source_refs") or [], ensure_ascii=False),
                item.get("user_note"),
                stamp,
                stamp,
            ),
        )


def replace_project_exploration_works(
    conn: sqlite3.Connection, project_id: str, works: list[dict[str, Any]]
) -> None:
    conn.execute("DELETE FROM exploration_works WHERE project_id = ?", (project_id,))
    stamp = now()
    for item in works:
        conn.execute(
            """
            INSERT INTO exploration_works (
                id, project_id, work_type, item_name, workload, hole_count,
                distribution, note, source_refs, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_id("explore"),
                project_id,
                item.get("work_type"),
                item.get("item_name"),
                item.get("workload"),
                item.get("hole_count"),
                item.get("distribution"),
                item.get("note"),
                json.dumps(item.get("source_refs") or [], ensure_ascii=False),
                stamp,
            ),
        )


def replace_project_ore_veins(
    conn: sqlite3.Connection, project_id: str, veins: list[dict[str, Any]]
) -> None:
    conn.execute("DELETE FROM ore_veins WHERE project_id = ?", (project_id,))
    stamp = now()
    for item in veins:
        conn.execute(
            """
            INSERT INTO ore_veins (
                id, project_id, vein_name, strike, dip, distribution, length,
                thickness, resource_amount, quality, note, source_refs, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_id("vein"),
                project_id,
                item.get("vein_name"),
                item.get("strike"),
                item.get("dip"),
                item.get("distribution"),
                item.get("length"),
                item.get("thickness"),
                item.get("resource_amount"),
                item.get("quality"),
                item.get("note"),
                json.dumps(item.get("source_refs") or [], ensure_ascii=False),
                stamp,
            ),
        )


def replace_project_map_geometries(
    conn: sqlite3.Connection, project_id: str, geometries: list[dict[str, Any]]
) -> None:
    conn.execute("DELETE FROM map_geometries WHERE project_id = ?", (project_id,))
    stamp = now()
    for item in geometries:
        conn.execute(
            """
            INSERT INTO map_geometries (
                id, project_id, name, source_type, geometry_type, coordinate_system,
                coordinate_format, raw_coordinates, normalized_coordinates,
                conversion_status, source_refs, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_id("geom"),
                project_id,
                item.get("name"),
                item.get("source_type"),
                item.get("geometry_type") or "raw_coordinate_table",
                item.get("coordinate_system"),
                item.get("coordinate_format"),
                item.get("raw_coordinates"),
                json.dumps(item.get("normalized_coordinates") or {}, ensure_ascii=False),
                item.get("conversion_status"),
                json.dumps(item.get("source_refs") or [], ensure_ascii=False),
                stamp,
            ),
        )
