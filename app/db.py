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
}

RESOURCE_ITEM_EXTRA_COLUMNS = {
    "resource_scope": "TEXT",
}


def now() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:16]}"


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(exist_ok=True)
    UPLOAD_DIR.mkdir(exist_ok=True)
    REPORT_DIR.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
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
            """
        )
        existing_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(auction_notices)").fetchall()
        }
        for name, definition in AUCTION_NOTICE_EXTRA_COLUMNS.items():
            if name not in existing_columns:
                conn.execute(f"ALTER TABLE auction_notices ADD COLUMN {name} {definition}")
        existing_map_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(map_geometries)").fetchall()
        }
        for name, definition in MAP_GEOMETRY_EXTRA_COLUMNS.items():
            if name not in existing_map_columns:
                conn.execute(f"ALTER TABLE map_geometries ADD COLUMN {name} {definition}")
        existing_project_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(projects)").fetchall()
        }
        for name, definition in PROJECT_EXTRA_COLUMNS.items():
            if name not in existing_project_columns:
                conn.execute(f"ALTER TABLE projects ADD COLUMN {name} {definition}")
        existing_resource_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(resource_items)").fetchall()
        }
        for name, definition in RESOURCE_ITEM_EXTRA_COLUMNS.items():
            if name not in existing_resource_columns:
                conn.execute(f"ALTER TABLE resource_items ADD COLUMN {name} {definition}")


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
