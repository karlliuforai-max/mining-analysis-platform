from __future__ import annotations

import json
import mimetypes
import os
import re
import shutil
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

try:
    from .analysis import analyze_geology, analyze_notice_text
    from .db import UPLOAD_DIR, connect, init_db, new_id, now, row_to_dict, rows_to_dicts
    from .parsers import fetch_notice, parse_document
    from .reports import generate_summary_report
    from .settings import load_settings, save_settings
except ImportError:
    from analysis import analyze_geology, analyze_notice_text
    from db import UPLOAD_DIR, connect, init_db, new_id, now, row_to_dict, rows_to_dicts
    from parsers import fetch_notice, parse_document
    from reports import generate_summary_report
    from settings import load_settings, save_settings


ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "app" / "static"


def json_dumps(data: object) -> bytes:
    return json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")


def safe_name(filename: str) -> str:
    name = Path(filename).name
    return re.sub(r"[^\w.\-\u4e00-\u9fa5（）()]+", "_", name)


def parse_multipart(body: bytes, content_type: str) -> tuple[dict[str, str], list[dict[str, object]]]:
    match = re.search(r"boundary=(.+)", content_type)
    if not match:
        raise ValueError("缺少 multipart boundary")
    boundary = match.group(1).strip().strip('"').encode()
    fields: dict[str, str] = {}
    files: list[dict[str, object]] = []
    for part in body.split(b"--" + boundary):
        part = part.strip(b"\r\n")
        if not part or part == b"--":
            continue
        if b"\r\n\r\n" not in part:
            continue
        raw_headers, data = part.split(b"\r\n\r\n", 1)
        headers = raw_headers.decode("utf-8", errors="ignore")
        disposition = re.search(r"Content-Disposition:\s*form-data;?\s*(.*)", headers, re.I)
        if not disposition:
            continue
        attrs: dict[str, str] = {}
        for attr_match in re.finditer(r'([\w*]+)=(?:"([^"]*)"|([^;\r\n]+))', disposition.group(1)):
            attrs[attr_match.group(1)] = (attr_match.group(2) or attr_match.group(3) or "").strip()
        name = attrs.get("name")
        filename = attrs.get("filename") or attrs.get("filename*")
        if filename and "''" in filename:
            filename = filename.split("''", 1)[1]
        if not name:
            continue
        data = data.rstrip(b"\r\n")
        if filename:
            content_type_match = re.search(r"Content-Type:\s*([^\r\n]+)", headers, re.I)
            files.append(
                {
                    "name": name,
                    "filename": filename,
                    "content_type": content_type_match.group(1).strip() if content_type_match else "application/octet-stream",
                    "data": data,
                }
            )
        else:
            fields[name] = data.decode("utf-8", errors="ignore")
    return fields, files


class AppHandler(BaseHTTPRequestHandler):
    server_version = "MiningPlatform/0.1"

    def log_message(self, fmt: str, *args: object) -> None:
        sys.stdout.write("%s - %s\n" % (self.address_string(), fmt % args))

    def send_json(self, data: object, status: int = 200) -> None:
        payload = json_dumps(data)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def send_error_json(self, message: str, status: int = 400) -> None:
        self.send_json({"error": message}, status)

    def read_json(self) -> dict[str, object]:
        length = int(self.headers.get("Content-Length", "0"))
        if not length:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        try:
            self.route_get()
        except Exception as exc:
            self.send_error_json(str(exc), 500)

    def do_POST(self) -> None:
        try:
            self.route_post()
        except Exception as exc:
            self.send_error_json(str(exc), 500)

    def do_PATCH(self) -> None:
        try:
            self.route_patch()
        except Exception as exc:
            self.send_error_json(str(exc), 500)

    def do_DELETE(self) -> None:
        try:
            self.route_delete()
        except Exception as exc:
            self.send_error_json(str(exc), 500)

    def serve_static(self, path: str) -> None:
        if path == "/":
            file_path = STATIC_DIR / "index.html"
        else:
            rel = unquote(path.removeprefix("/static/"))
            file_path = STATIC_DIR / rel
        if not file_path.exists() or not file_path.resolve().is_relative_to(STATIC_DIR.resolve()):
            self.send_error(404)
            return
        data = file_path.read_bytes()
        mime = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
        if file_path.suffix == ".js":
            mime = "text/javascript"
        self.send_response(200)
        self.send_header("Content-Type", f"{mime}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def route_get(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/" or path.startswith("/static/"):
            return self.serve_static(path)
        segments = [unquote(seg) for seg in path.strip("/").split("/") if seg]
        if path == "/api/health":
            return self.send_json({"ok": True, "time": now()})
        if path == "/api/settings":
            return self.send_json(load_settings(include_secret=False))
        if segments == ["api", "projects"]:
            with connect() as conn:
                rows = conn.execute("SELECT * FROM projects ORDER BY updated_at DESC").fetchall()
            return self.send_json({"items": rows_to_dicts(rows)})
        if len(segments) == 3 and segments[:2] == ["api", "projects"]:
            with connect() as conn:
                row = conn.execute("SELECT * FROM projects WHERE id = ?", (segments[2],)).fetchone()
            return self.send_json(row_to_dict(row) or {}, 200 if row else 404)
        if len(segments) == 4 and segments[:2] == ["api", "projects"] and segments[3] == "files":
            with connect() as conn:
                rows = conn.execute("SELECT * FROM project_files WHERE project_id = ? ORDER BY created_at DESC", (segments[2],)).fetchall()
            return self.send_json({"items": rows_to_dicts(rows)})
        if len(segments) == 4 and segments[:2] == ["api", "projects"] and segments[3] == "fields":
            with connect() as conn:
                rows = conn.execute("SELECT * FROM extracted_fields WHERE project_id = ? ORDER BY module, field_label", (segments[2],)).fetchall()
            return self.send_json({"items": rows_to_dicts(rows)})
        if len(segments) == 4 and segments[:2] == ["api", "projects"] and segments[3] == "resources":
            with connect() as conn:
                rows = conn.execute("SELECT * FROM resource_items WHERE project_id = ? ORDER BY mineral_name, resource_category", (segments[2],)).fetchall()
            return self.send_json({"items": rows_to_dicts(rows)})
        if len(segments) == 4 and segments[:2] == ["api", "projects"] and segments[3] == "risks":
            with connect() as conn:
                rows = conn.execute("SELECT * FROM risks WHERE project_id = ? ORDER BY CASE level WHEN '高' THEN 1 WHEN '中' THEN 2 WHEN '低' THEN 3 ELSE 4 END, created_at DESC", (segments[2],)).fetchall()
            return self.send_json({"items": rows_to_dicts(rows)})
        if len(segments) == 4 and segments[:2] == ["api", "projects"] and segments[3] == "auction-notices":
            with connect() as conn:
                rows = conn.execute("SELECT * FROM auction_notices WHERE project_id = ? ORDER BY created_at DESC", (segments[2],)).fetchall()
            return self.send_json({"items": rows_to_dicts(rows)})
        if len(segments) == 4 and segments[:2] == ["api", "projects"] and segments[3] == "reports":
            with connect() as conn:
                rows = conn.execute("SELECT * FROM reports WHERE project_id = ? ORDER BY generated_at DESC", (segments[2],)).fetchall()
            return self.send_json({"items": rows_to_dicts(rows)})
        if len(segments) == 4 and segments[:2] == ["api", "reports"] and segments[3] == "download":
            report_id = segments[2]
            with connect() as conn:
                row = conn.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
            if not row:
                return self.send_error_json("报告不存在", 404)
            path_obj = Path(row["file_path"])
            if not path_obj.exists():
                return self.send_error_json("报告文件不存在", 404)
            data = path_obj.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Disposition", f"attachment; filename={report_id}.html")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        return self.send_error_json("接口不存在", 404)

    def route_post(self) -> None:
        parsed = urlparse(self.path)
        segments = [unquote(seg) for seg in parsed.path.strip("/").split("/") if seg]
        if segments == ["api", "projects"]:
            payload = self.read_json()
            name = str(payload.get("name") or "").strip()
            if not name:
                return self.send_error_json("项目名称不能为空")
            project_id = new_id("proj")
            stamp = now()
            with connect() as conn:
                conn.execute(
                    """
                    INSERT INTO projects (
                        id, name, mine_name, mineral_type, right_type, location, area,
                        exploration_level, mining_method, production_scale, development_stage,
                        created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        project_id,
                        name,
                        payload.get("mine_name"),
                        payload.get("mineral_type"),
                        payload.get("right_type"),
                        payload.get("location"),
                        payload.get("area"),
                        payload.get("exploration_level"),
                        payload.get("mining_method"),
                        payload.get("production_scale"),
                        payload.get("development_stage"),
                        stamp,
                        stamp,
                    ),
                )
                row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            return self.send_json(row_to_dict(row), 201)

        if segments == ["api", "settings"]:
            payload = self.read_json()
            return self.send_json(save_settings(payload))

        if len(segments) == 4 and segments[:2] == ["api", "projects"] and segments[3] == "files":
            project_id = segments[2]
            length = int(self.headers.get("Content-Length", "0"))
            fields, files = parse_multipart(self.rfile.read(length), self.headers.get("Content-Type", ""))
            if not files:
                return self.send_error_json("没有收到文件")
            created = []
            with connect() as conn:
                exists = conn.execute("SELECT id FROM projects WHERE id = ?", (project_id,)).fetchone()
                if not exists:
                    return self.send_error_json("项目不存在", 404)
                project_dir = UPLOAD_DIR / project_id
                project_dir.mkdir(parents=True, exist_ok=True)
                for item in files:
                    file_id = new_id("file")
                    original = safe_name(str(item["filename"]))
                    storage_name = f"{file_id}_{original}"
                    storage_path = project_dir / storage_name
                    storage_path.write_bytes(item["data"])  # type: ignore[arg-type]
                    stamp = now()
                    conn.execute(
                        """
                        INSERT INTO project_files (
                            id, project_id, file_name, file_type, mime_type, file_size,
                            storage_path, document_type, created_at, updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            file_id,
                            project_id,
                            original,
                            Path(original).suffix.lower().lstrip("."),
                            item.get("content_type"),
                            len(item["data"]),  # type: ignore[arg-type]
                            str(storage_path),
                            fields.get("document_type") or "其他",
                            stamp,
                            stamp,
                        ),
                    )
                    created.append(file_id)
            return self.send_json({"created": created}, 201)

        if len(segments) == 4 and segments[:2] == ["api", "files"] and segments[3] == "parse":
            file_id = segments[2]
            with connect() as conn:
                file_row = conn.execute("SELECT * FROM project_files WHERE id = ?", (file_id,)).fetchone()
                if not file_row:
                    return self.send_error_json("文件不存在", 404)
                result = parse_document(Path(file_row["storage_path"]), file_row["file_name"])
                conn.execute("DELETE FROM document_pages WHERE file_id = ?", (file_id,))
                stamp = now()
                for idx, page_text in enumerate(result["pages"], start=1):
                    conn.execute(
                        "INSERT INTO document_pages (file_id, page_number, text, created_at) VALUES (?, ?, ?, ?)",
                        (file_id, idx, page_text, stamp),
                    )
                status = "需OCR" if result["ocr_required"] else "解析成功"
                if result["error"]:
                    status = "解析失败"
                conn.execute(
                    """
                    UPDATE project_files
                    SET parse_status = ?, ocr_required = ?, page_count = ?, text_hash = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        status,
                        1 if result["ocr_required"] else 0,
                        len(result["pages"]),
                        result["text_hash"],
                        stamp,
                        file_id,
                    ),
                )
            return self.send_json({"status": status, "pages": len(result["pages"]), "error": result["error"]})

        if len(segments) == 5 and segments[:2] == ["api", "projects"] and segments[3:] == ["analysis", "geology"]:
            return self.send_json(analyze_geology(segments[2]))

        if len(segments) == 5 and segments[:2] == ["api", "projects"] and segments[3:] == ["auction-notices", "fetch"]:
            payload = self.read_json()
            url = str(payload.get("url") or "").strip()
            if not url:
                return self.send_error_json("公告链接不能为空")
            project_id = segments[2]
            raw_dir = ROOT / "data" / "raw_pages" / project_id
            seed = fetch_notice(url, raw_dir)
            data = analyze_notice_text(seed["raw_text"], seed)
            notice_id = new_id("notice")
            stamp = now()
            columns = [
                "url", "title", "notice_no", "publish_date", "source_site", "transferor",
                "trading_platform", "notice_type", "mine_name", "mining_right_name",
                "mining_right_no", "mineral_type", "location", "area", "transfer_years",
                "reserve_summary", "starting_price", "bid_increment", "deposit_amount",
                "deposit_method", "registration_time", "deposit_deadline", "auction_start_time",
                "auction_end_time", "qualification_requirements", "risk_summary",
                "is_clean_transfer", "raw_html_path", "raw_text"
            ]
            with connect() as conn:
                exists = conn.execute("SELECT id FROM projects WHERE id = ?", (project_id,)).fetchone()
                if not exists:
                    return self.send_error_json("项目不存在", 404)
                conn.execute(
                    f"""
                    INSERT INTO auction_notices (
                        id, project_id, {', '.join(columns)}, created_at, updated_at
                    )
                    VALUES ({', '.join(['?'] * (len(columns) + 4))})
                    """,
                    (notice_id, project_id, *[data.get(col) for col in columns], stamp, stamp),
                )
                if data.get("mine_name") or data.get("mining_right_name") or data.get("mineral_type"):
                    conn.execute(
                        """
                        UPDATE projects
                        SET mine_name = COALESCE(?, mine_name),
                            mineral_type = COALESCE(?, mineral_type),
                            location = COALESCE(?, location),
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (data.get("mine_name") or data.get("mining_right_name"), data.get("mineral_type"), data.get("location"), stamp, project_id),
                    )
                row = conn.execute("SELECT * FROM auction_notices WHERE id = ?", (notice_id,)).fetchone()
            return self.send_json(row_to_dict(row), 201)

        if len(segments) == 5 and segments[:2] == ["api", "projects"] and segments[3:] == ["reports", "summary"]:
            return self.send_json(generate_summary_report(segments[2]), 201)

        return self.send_error_json("接口不存在", 404)

    def route_patch(self) -> None:
        segments = [unquote(seg) for seg in urlparse(self.path).path.strip("/").split("/") if seg]
        payload = self.read_json()
        allowed_project = {
            "name", "mine_name", "mineral_type", "right_type", "location", "area",
            "exploration_level", "mining_method", "production_scale", "resource_summary",
            "development_stage", "risk_level", "status"
        }
        if len(segments) == 3 and segments[:2] == ["api", "projects"]:
            updates = {key: payload.get(key) for key in allowed_project if key in payload}
            if not updates:
                return self.send_error_json("没有可更新字段")
            updates["updated_at"] = now()
            with connect() as conn:
                assignments = ", ".join(f"{key} = ?" for key in updates)
                conn.execute(f"UPDATE projects SET {assignments} WHERE id = ?", (*updates.values(), segments[2]))
                row = conn.execute("SELECT * FROM projects WHERE id = ?", (segments[2],)).fetchone()
            return self.send_json(row_to_dict(row) or {}, 200 if row else 404)

        if len(segments) == 3 and segments[:2] == ["api", "fields"]:
            value = payload.get("final_value")
            with connect() as conn:
                conn.execute(
                    """
                    UPDATE extracted_fields
                    SET user_value = ?, final_value = ?, updated_by = 'user', updated_at = ?
                    WHERE id = ?
                    """,
                    (value, value, now(), segments[2]),
                )
                row = conn.execute("SELECT * FROM extracted_fields WHERE id = ?", (segments[2],)).fetchone()
            return self.send_json(row_to_dict(row) or {}, 200 if row else 404)

        if len(segments) == 3 and segments[:2] == ["api", "risks"]:
            allowed = {"level", "title", "description", "suggestion", "user_note", "status"}
            updates = {key: payload.get(key) for key in allowed if key in payload}
            if not updates:
                return self.send_error_json("没有可更新字段")
            updates["updated_at"] = now()
            with connect() as conn:
                assignments = ", ".join(f"{key} = ?" for key in updates)
                conn.execute(f"UPDATE risks SET {assignments} WHERE id = ?", (*updates.values(), segments[2]))
                row = conn.execute("SELECT * FROM risks WHERE id = ?", (segments[2],)).fetchone()
            return self.send_json(row_to_dict(row) or {}, 200 if row else 404)

        if len(segments) == 3 and segments[:2] == ["api", "auction-notices"]:
            allowed = {
                "title", "notice_no", "publish_date", "transferor", "trading_platform",
                "notice_type", "mine_name", "mining_right_name", "mining_right_no",
                "mineral_type", "location", "area", "transfer_years", "reserve_summary",
                "starting_price", "bid_increment", "deposit_amount", "deposit_method",
                "registration_time", "deposit_deadline", "auction_start_time",
                "auction_end_time", "qualification_requirements", "risk_summary",
                "is_clean_transfer"
            }
            updates = {key: payload.get(key) for key in allowed if key in payload}
            if not updates:
                return self.send_error_json("没有可更新字段")
            updates["updated_at"] = now()
            with connect() as conn:
                assignments = ", ".join(f"{key} = ?" for key in updates)
                conn.execute(f"UPDATE auction_notices SET {assignments} WHERE id = ?", (*updates.values(), segments[2]))
                row = conn.execute("SELECT * FROM auction_notices WHERE id = ?", (segments[2],)).fetchone()
            return self.send_json(row_to_dict(row) or {}, 200 if row else 404)

        return self.send_error_json("接口不存在", 404)

    def route_delete(self) -> None:
        segments = [unquote(seg) for seg in urlparse(self.path).path.strip("/").split("/") if seg]
        if len(segments) == 3 and segments[:2] == ["api", "projects"]:
            with connect() as conn:
                conn.execute("DELETE FROM projects WHERE id = ?", (segments[2],))
            for base in (ROOT / "data" / "uploads", ROOT / "data" / "reports", ROOT / "data" / "raw_pages"):
                target = (base / segments[2]).resolve()
                base_resolved = base.resolve()
                try:
                    if target.is_relative_to(base_resolved):
                        shutil.rmtree(target, ignore_errors=True)
                except OSError:
                    pass
            return self.send_json({"deleted": segments[2]})
        if len(segments) == 3 and segments[:2] == ["api", "files"]:
            with connect() as conn:
                row = conn.execute("SELECT storage_path FROM project_files WHERE id = ?", (segments[2],)).fetchone()
                conn.execute("DELETE FROM project_files WHERE id = ?", (segments[2],))
            if row:
                try:
                    Path(row["storage_path"]).unlink(missing_ok=True)
                except OSError:
                    pass
            return self.send_json({"deleted": segments[2]})
        return self.send_error_json("接口不存在", 404)


def main() -> None:
    init_db()
    port = int(os.environ.get("MINING_PLATFORM_PORT", "8765"))
    server = ThreadingHTTPServer(("127.0.0.1", port), AppHandler)
    print(f"Mining platform running at http://127.0.0.1:{port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
