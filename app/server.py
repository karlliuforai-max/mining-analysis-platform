from __future__ import annotations

import json
import mimetypes
import os
import re
import shutil
import sys
import traceback
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, unquote, urlencode, urlparse
from urllib.request import Request, urlopen

try:
    from .analysis import analyze_geology, analyze_notice_text
    from .coordinate_extract import analyze_project_coordinates, extract_project_coordinate_sources
    from .coordinates import coordinate_sources_to_geometries, infer_coordinate_system
    from .db import UPLOAD_DIR, connect, init_db, new_id, now, replace_project_map_geometries, row_to_dict, rows_to_dicts
    from .errors import AppError
    from .jobs import cleanup_jobs, enqueue, get_job
    from .llm import test_deepseek_connection
    from .parsers import fetch_notice, is_notice_text_too_sparse, parse_document
    from .reports import generate_summary_report
    from .schema import AUCTION_NOTICE_COLUMNS
    from .settings import load_settings, save_settings, tianditu_token
except ImportError:
    from analysis import analyze_geology, analyze_notice_text
    from coordinate_extract import analyze_project_coordinates, extract_project_coordinate_sources
    from coordinates import coordinate_sources_to_geometries, infer_coordinate_system
    from db import UPLOAD_DIR, connect, init_db, new_id, now, replace_project_map_geometries, row_to_dict, rows_to_dicts
    from errors import AppError
    from jobs import cleanup_jobs, enqueue, get_job
    from llm import test_deepseek_connection
    from parsers import fetch_notice, is_notice_text_too_sparse, parse_document
    from reports import generate_summary_report
    from schema import AUCTION_NOTICE_COLUMNS
    from settings import load_settings, save_settings, tianditu_token


ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "app" / "static"
TIANDITU_TILESETS = {"img_w", "cia_w", "ibo_w"}
TIANDITU_MAX_ZOOM = 18
TIANDITU_REQUEST_TIMEOUT = 8
# 瓦片磁盘缓存：天地图瓦片不变，命中缓存可省去重复外网请求、降低延迟与配额消耗。
TILE_CACHE_DIR = ROOT / "data" / "tile_cache"
_TILE_EXT_BY_MIME = (("image/png", ".png"), ("image/jpeg", ".jpg"), ("image/webp", ".webp"))

# 请求体上限：JSON 接口很小，文件上传放宽。防止超大请求一次性读入内存撑爆进程。
MAX_JSON_BYTES = 12 * 1024 * 1024         # 12 MB（报告地图快照会随 JSON 上传）
MAX_UPLOAD_BYTES = 200 * 1024 * 1024      # 200 MB（单次 multipart 总大小）

# 公告列表不需要原文/原始 HTML 路径这类重型字段，显式选列以减小响应体；详情接口仍取全部列。
_NOTICE_LIST_COLUMNS = ", ".join(
    ["id", "project_id", *[c for c in AUCTION_NOTICE_COLUMNS if c not in {"raw_text", "raw_html_path"}], "created_at", "updated_at"]
)

# GET /api/projects/{id}/<name> 形式的只读子集合，统一用一张表驱动，避免重复的路由分支。
PROJECT_COLLECTIONS = {
    "files": "SELECT * FROM project_files WHERE project_id = ? ORDER BY created_at DESC",
    "fields": "SELECT * FROM extracted_fields WHERE project_id = ? ORDER BY module, field_label",
    "resources": "SELECT * FROM resource_items WHERE project_id = ? ORDER BY mineral_name, resource_category",
    "risks": "SELECT * FROM risks WHERE project_id = ? ORDER BY CASE level WHEN '高' THEN 1 WHEN '中' THEN 2 WHEN '低' THEN 3 ELSE 4 END, created_at DESC",
    "map-geometries": "SELECT * FROM map_geometries WHERE project_id = ? ORDER BY created_at DESC",
    "auction-notices": f"SELECT {_NOTICE_LIST_COLUMNS} FROM auction_notices WHERE project_id = ? ORDER BY created_at DESC",
    "reports": "SELECT * FROM reports WHERE project_id = ? ORDER BY generated_at DESC",
    "exploration-works": "SELECT * FROM exploration_works WHERE project_id = ? ORDER BY created_at",
    "ore-veins": "SELECT * FROM ore_veins WHERE project_id = ? ORDER BY created_at",
}


NOTICE_FIELD_DEFS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("right", "mine_name", "矿权名称", ("mine_name", "mining_right_name")),
    ("right", "right_type", "矿权类型", ("right_type",)),
    ("right", "right_no", "矿权编号", ("mining_right_no",)),
    ("right", "location", "矿权位置", ("location",)),
    ("right", "area", "矿区面积", ("area",)),
    ("right", "mining_elevation", "采高范围", ("elevation",)),
    ("right", "coordinates", "矿区拐点坐标", ("coordinates",)),
    ("resource", "mineral_type", "矿种", ("mineral_type",)),
    ("resource", "resource_summary", "保有资源量摘要", ("reserve_summary",)),
    ("development", "mining_method", "开采方式", ("mining_method",)),
    ("development", "production_scale", "生产规模", ("production_scale",)),
)

NOTICE_PROJECT_FIELDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("mine_name", ("mine_name", "mining_right_name")),
    ("mineral_type", ("mineral_type",)),
    ("right_type", ("right_type",)),
    ("location", ("location",)),
    ("area", ("area",)),
    ("resource_summary", ("reserve_summary",)),
    ("mining_elevation", ("elevation",)),
    ("mining_method", ("mining_method",)),
    ("production_scale", ("production_scale",)),
)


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


def _is_blank(value: object) -> bool:
    if value is None:
        return True
    text = str(value).strip()
    return text == "" or text.lower() in {"null", "none", "nan"} or text in {"未提取", "未填写", "未知"}


def _notice_value(data: dict[str, object], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = data.get(key)
        if not _is_blank(value):
            return str(value).strip()
    return None


def _notice_source_refs(data: dict[str, object], key: str) -> list[dict[str, object]]:
    refs: list[dict[str, object]] = [{
        "source_type": "notice",
        "source_id": data.get("id"),
        "url": data.get("url"),
        "title": data.get("title"),
    }]
    quotes = data.get("source_quotes")
    if isinstance(quotes, str) and quotes.strip():
        try:
            quotes = json.loads(quotes)
        except json.JSONDecodeError:
            refs[0]["quote"] = quotes[:240]
            return refs
    if isinstance(quotes, dict):
        quote = quotes.get(key)
        if quote:
            refs[0]["quote"] = str(quote)[:240]
    return refs


def _notice_field_can_update(row: object | None) -> bool:
    # 公告回填遵循资料优先：用户手动值或资料分析(ai)值不被公告覆盖；
    # 仅在字段为空、或字段本身就来自公告(notice)时才允许公告写入。
    if row is None:
        return True
    if not _is_blank(row["user_value"]):
        return False
    if _is_blank(row["final_value"]):
        return True
    return row["updated_by"] == "notice"


def upsert_notice_field(
    conn: object,
    project_id: str,
    module: str,
    key: str,
    label: str,
    value: str,
    data: dict[str, object],
    stamp: str,
) -> None:
    row = conn.execute(
        """
        SELECT id, user_value, final_value, updated_by
        FROM extracted_fields
        WHERE project_id = ? AND module = ? AND field_key = ?
        """,
        (project_id, module, key),
    ).fetchone()
    if not _notice_field_can_update(row):
        return

    refs = json.dumps(_notice_source_refs(data, key), ensure_ascii=False)
    if row is None:
        conn.execute(
            """
            INSERT INTO extracted_fields (
                id, project_id, module, field_key, field_label, ai_value, final_value,
                confidence, source_refs, updated_by, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 0.62, ?, 'notice', ?)
            """,
            (new_id("field"), project_id, module, key, label, value, value, refs, stamp),
        )
    else:
        conn.execute(
            """
            UPDATE extracted_fields
            SET ai_value = ?, final_value = ?, confidence = 0.62,
                source_refs = ?, updated_by = 'notice', updated_at = ?
            WHERE id = ?
            """,
            (value, value, refs, stamp, row["id"]),
        )


def sync_notice_map_geometry(conn: object, project_id: str, data: dict[str, object], stamp: str) -> None:
    coordinates = _notice_value(data, ("coordinates",))
    if coordinates is None:
        return
    existing = conn.execute(
        "SELECT source_type FROM map_geometries WHERE project_id = ?",
        (project_id,),
    ).fetchall()
    if existing and any(str(row["source_type"] or "") not in {"公告", "notice", "拍卖公告"} for row in existing):
        return
    coordinate_system = infer_coordinate_system(coordinates) or infer_coordinate_system(data.get("raw_text"))
    geometries = coordinate_sources_to_geometries([
        {
            "title": data.get("mine_name") or data.get("mining_right_name") or data.get("title") or "公告坐标",
            "source_type": "公告",
            "coordinate_system": coordinate_system,
            "raw_coordinates": coordinates,
        }
    ])
    if geometries:
        replace_project_map_geometries(conn, project_id, geometries)


def update_project_from_notice(conn: object, project_id: str, data: dict[str, object], stamp: str) -> None:
    project_values = {
        column: _notice_value(data, keys)
        for column, keys in NOTICE_PROJECT_FIELDS
    }
    if any(value is not None for value in project_values.values()):
        assignments = [
            f"""
            {column} = CASE
                WHEN {column} IS NULL OR TRIM({column}) IN ('', '未知', '未提取', '未填写', 'null', 'None')
                THEN ? ELSE {column}
            END
            """
            for column in project_values
        ]
        params: list[object] = list(project_values.values())
        assignments.append("updated_at = ?")
        params.extend((stamp, project_id))
        conn.execute(f"UPDATE projects SET {', '.join(assignments)} WHERE id = ?", params)

    for module, key, label, source_keys in NOTICE_FIELD_DEFS:
        value = _notice_value(data, source_keys)
        if value is None:
            continue
        upsert_notice_field(conn, project_id, module, key, label, value, data, stamp)
    coordinates = _notice_value(data, ("coordinates",))
    coordinate_system = infer_coordinate_system(coordinates) if coordinates else ""
    if coordinate_system:
        upsert_notice_field(conn, project_id, "right", "coordinate_system", "坐标系统", coordinate_system, data, stamp)
    sync_notice_map_geometry(conn, project_id, data, stamp)


def tianditu_tile_url(tile_set: str, zoom: int, x: int, y: int, token: str) -> str:
    params = urlencode({"T": tile_set, "x": x, "y": y, "l": zoom, "tk": token})
    return f"https://t{(x + y) % 8}.tianditu.gov.cn/DataServer?{params}"


def _tile_cache_dir(tile_set: str, zoom: int, x: int) -> Path:
    return TILE_CACHE_DIR / tile_set / str(zoom) / str(x)


def read_tile_cache(tile_set: str, zoom: int, x: int, y: int) -> tuple[bytes, str] | None:
    base = _tile_cache_dir(tile_set, zoom, x)
    for mime, ext in _TILE_EXT_BY_MIME:
        path = base / f"{y}{ext}"
        if path.exists():
            try:
                return path.read_bytes(), mime
            except OSError:
                return None
    return None


def write_tile_cache(tile_set: str, zoom: int, x: int, y: int, data: bytes, content_type: str) -> None:
    ext = next((ext for mime, ext in _TILE_EXT_BY_MIME if content_type.startswith(mime)), None)
    if ext is None:
        return  # 未知图片类型不缓存，下次仍走网络
    base = _tile_cache_dir(tile_set, zoom, x)
    try:
        base.mkdir(parents=True, exist_ok=True)
        tmp = base / f"{y}{ext}.{os.getpid()}.tmp"
        tmp.write_bytes(data)
        tmp.replace(base / f"{y}{ext}")  # 原子替换，避免并发写出半截文件
    except OSError:
        pass  # 缓存写入失败不影响本次响应


def fetch_tianditu_tile(tile_set: str, zoom: int, x: int, y: int) -> tuple[bytes, str]:
    if tile_set not in TIANDITU_TILESETS:
        raise AppError("不支持的天地图瓦片类型", 404)
    if zoom < 0 or zoom > TIANDITU_MAX_ZOOM:
        raise AppError("天地图瓦片缩放级别超出范围", 404)
    max_tile = 2**zoom
    if x < 0 or x >= max_tile or y < 0 or y >= max_tile:
        raise AppError("天地图瓦片坐标超出范围", 404)

    cached = read_tile_cache(tile_set, zoom, x, y)
    if cached is not None:
        return cached

    token = tianditu_token()
    if not token:
        raise AppError("天地图令牌未配置：请设置环境变量 TIANDITU_TOKEN，或在 data/settings.json 中填写 tianditu_token", 503)

    request = Request(
        tianditu_tile_url(tile_set, zoom, x, y, token),
        headers={"User-Agent": "curl/8.7.1", "Accept": "*/*"},
    )
    try:
        with urlopen(request, timeout=TIANDITU_REQUEST_TIMEOUT) as response:
            content_type = response.headers.get_content_type() or "application/octet-stream"
            data = response.read()
    except HTTPError as exc:
        raise AppError(f"天地图瓦片请求失败：HTTP {exc.code}", 502) from exc
    except URLError as exc:
        raise AppError(f"天地图瓦片请求失败：{exc.reason}", 502) from exc
    if not content_type.startswith("image/") or not data:
        raise AppError("天地图瓦片返回了非图片内容", 502)
    write_tile_cache(tile_set, zoom, x, y, data, content_type)
    return data, content_type


def require_project(project_id: str) -> None:
    with connect() as conn:
        if not conn.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone():
            raise AppError("项目不存在", 404)


def _parse_lock_stale(updated_at: str | None, max_age_minutes: int = 30) -> bool:
    """判断「解析中」状态是否已过期（进程可能中途被杀，锁需可被后续请求解除）。"""
    if not updated_at:
        return True
    try:
        started = datetime.fromisoformat(str(updated_at))
    except ValueError:
        return True
    return datetime.now() - started > timedelta(minutes=max_age_minutes)


def run_parse_job(file_id: str) -> dict[str, object]:
    """后台解析单个文件：提取/OCR 文本、重建 document_pages、更新解析状态。

    任何异常都会先把文件置为「解析失败」再抛出，避免文件永久卡在「解析中」。
    """
    try:
        with connect() as conn:
            file_row = conn.execute("SELECT * FROM project_files WHERE id = ?", (file_id,)).fetchone()
            if not file_row:
                raise AppError("文件不存在", 404)
            result = parse_document(Path(file_row["storage_path"]), file_row["file_name"])
            conn.execute("DELETE FROM document_pages WHERE file_id = ?", (file_id,))
            stamp = now()
            confidences = result.get("confidences") or []
            for idx, page_text in enumerate(result["pages"], start=1):
                confidence = confidences[idx - 1] if idx - 1 < len(confidences) else None
                conn.execute(
                    "INSERT INTO document_pages (file_id, page_number, text, ocr_confidence, created_at) VALUES (?, ?, ?, ?, ?)",
                    (file_id, idx, page_text, confidence, stamp),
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
    except Exception:
        with connect() as conn:
            conn.execute(
                "UPDATE project_files SET parse_status = ?, updated_at = ? WHERE id = ?",
                ("解析失败", now(), file_id),
            )
        raise

    scored = [c for c in confidences if isinstance(c, (int, float))]
    return {
        "status": status,
        "pages": len(result["pages"]),
        "error": result["error"],
        "note": result.get("note"),
        "ocr_used": bool(scored),
        "ocr_pages": len(scored),
        "avg_confidence": round(sum(scored) / len(scored), 3) if scored else None,
    }


def run_notice_fetch_job(project_id: str, url: str) -> dict[str, object]:
    raw_dir = ROOT / "data" / "raw_pages" / project_id
    seed = fetch_notice(url, raw_dir)
    if is_notice_text_too_sparse(str(seed.get("raw_text") or "")):
        raise AppError("未抓取到有效公告正文：该网页可能是动态加载、需要登录或启用了反爬，请换用原文详情页链接。")
    data = analyze_notice_text(seed["raw_text"], seed)
    require_project(project_id)
    notice_id = new_id("notice")
    stamp = now()
    with connect() as conn:
        conn.execute(
            f"""
            INSERT INTO auction_notices (
                id, project_id, {', '.join(AUCTION_NOTICE_COLUMNS)}, created_at, updated_at
            )
            VALUES ({', '.join(['?'] * (len(AUCTION_NOTICE_COLUMNS) + 4))})
            """,
            (notice_id, project_id, *[data.get(col) for col in AUCTION_NOTICE_COLUMNS], stamp, stamp),
        )
        update_project_from_notice(conn, project_id, data, stamp)
        row = conn.execute("SELECT * FROM auction_notices WHERE id = ?", (notice_id,)).fetchone()
    return row_to_dict(row) or {}


def run_notice_reanalyze_job(notice_id: str) -> dict[str, object]:
    with connect() as conn:
        row = conn.execute("SELECT * FROM auction_notices WHERE id = ?", (notice_id,)).fetchone()
        if not row:
            raise AppError("公告不存在", 404)
        raw_text = str(row["raw_text"] or "").strip()
        seed = {key: row[key] for key in ("url", "title", "publish_date", "source_site", "raw_html_path") if key in row.keys()}
        url = str(row["url"] or "").strip()
        if url:
            try:
                fetched = fetch_notice(url, ROOT / "data" / "raw_pages" / row["project_id"])
                fetched_text = str(fetched.get("raw_text") or "").strip()
                if fetched_text and (is_notice_text_too_sparse(raw_text) or len(fetched_text) > len(raw_text)):
                    seed = fetched
                    raw_text = fetched_text
            except Exception as exc:
                if not raw_text or is_notice_text_too_sparse(raw_text):
                    raise AppError(f"公告重新抓取失败：{exc}") from exc
        if not raw_text or is_notice_text_too_sparse(raw_text):
            raise AppError("公告原文为空或过短，无法重新分析；请确认链接能打开完整公告正文。")
        data = analyze_notice_text(raw_text, seed)
        data["raw_text"] = raw_text
        stamp = now()
        updates = {key: data.get(key) for key in AUCTION_NOTICE_COLUMNS if key != "url"}
        updates["updated_at"] = stamp
        assignments = ", ".join(f"{key} = ?" for key in updates)
        conn.execute(f"UPDATE auction_notices SET {assignments} WHERE id = ?", (*updates.values(), notice_id))
        update_project_from_notice(conn, row["project_id"], data, stamp)
        updated = conn.execute("SELECT * FROM auction_notices WHERE id = ?", (notice_id,)).fetchone()
    return row_to_dict(updated) or {}


class AppHandler(BaseHTTPRequestHandler):
    server_version = "MiningPlatform/0.2"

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

    def send_binary(self, data: bytes, content_type: str, status: int = 200, cache_seconds: int = 86400) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", f"public, max-age={cache_seconds}")
        self.end_headers()
        self.wfile.write(data)

    def _content_length(self) -> int:
        try:
            return int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            return 0

    def read_body(self, max_bytes: int) -> bytes:
        length = self._content_length()
        if length > max_bytes:
            raise AppError(f"请求体过大，上限 {max_bytes // (1024 * 1024)}MB", 413)
        return self.rfile.read(length) if length else b""

    def read_json(self) -> dict[str, object]:
        raw = self.read_body(MAX_JSON_BYTES)
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8"))

    def _dispatch(self, route: "Callable[[], None]") -> None:
        try:
            route()
        except AppError as exc:
            self.send_error_json(exc.message, exc.status)
        except (ValueError, RuntimeError) as exc:
            # 业务侧主动抛出的错误，提示信息为可展示的中文文案（如 DeepSeek 反馈）。
            self.send_error_json(str(exc), 400)
        except BrokenPipeError:
            pass  # 客户端断开，无需处理
        except Exception:
            # 未预期的异常：完整堆栈进后端日志，对外只给通用提示，避免泄露内部细节。
            traceback.print_exc()
            self.send_error_json("服务器内部错误，请查看后端日志", 500)

    def do_GET(self) -> None:
        self._dispatch(self.route_get)

    def do_POST(self) -> None:
        self._dispatch(self.route_post)

    def do_PATCH(self) -> None:
        self._dispatch(self.route_patch)

    def do_DELETE(self) -> None:
        self._dispatch(self.route_delete)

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
        if len(segments) == 3 and segments[:2] == ["api", "jobs"]:
            job = get_job(segments[2])
            return self.send_json(job or {"error": "任务不存在"}, 200 if job else 404)
        if len(segments) == 6 and segments[:2] == ["api", "map-tiles"]:
            tile_set = segments[2]
            zoom, x, y = (int(value) for value in segments[3:6])
            data, content_type = fetch_tianditu_tile(tile_set, zoom, x, y)
            return self.send_binary(data, content_type)
        if segments == ["api", "projects"]:
            with connect() as conn:
                # 手动排序的项目（sort_order 非空）置顶并按其升序；其余按更新时间倒序。
                rows = conn.execute(
                    "SELECT * FROM projects ORDER BY sort_order IS NULL, sort_order, updated_at DESC"
                ).fetchall()
            return self.send_json({"items": rows_to_dicts(rows)})
        if len(segments) == 3 and segments[:2] == ["api", "projects"]:
            with connect() as conn:
                row = conn.execute("SELECT * FROM projects WHERE id = ?", (segments[2],)).fetchone()
            return self.send_json(row_to_dict(row) or {}, 200 if row else 404)
        if len(segments) == 4 and segments[:2] == ["api", "projects"] and segments[3] in PROJECT_COLLECTIONS:
            with connect() as conn:
                rows = conn.execute(PROJECT_COLLECTIONS[segments[3]], (segments[2],)).fetchall()
            return self.send_json({"items": rows_to_dicts(rows)})
        if len(segments) == 4 and segments[:2] == ["api", "projects"] and segments[3] == "document-coordinates":
            return self.send_json({"items": extract_project_coordinate_sources(segments[2])})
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
                        valid_until, mining_elevation, exploration_level, mining_method, production_scale,
                        created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        project_id,
                        name,
                        payload.get("mine_name"),
                        payload.get("mineral_type"),
                        payload.get("right_type"),
                        payload.get("location"),
                        payload.get("area"),
                        payload.get("valid_until"),
                        payload.get("mining_elevation"),
                        payload.get("exploration_level"),
                        payload.get("mining_method"),
                        payload.get("production_scale"),
                        stamp,
                        stamp,
                    ),
                )
                row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            return self.send_json(row_to_dict(row), 201)

        if segments == ["api", "projects", "reorder"]:
            payload = self.read_json()
            order = payload.get("order")
            if not isinstance(order, list):
                return self.send_error_json("缺少项目排序列表")
            stamp = now()
            with connect() as conn:
                for index, project_id in enumerate(order):
                    conn.execute(
                        "UPDATE projects SET sort_order = ?, updated_at = updated_at WHERE id = ?",
                        (index, str(project_id)),
                    )
            return self.send_json({"ok": True, "count": len(order)})

        if segments == ["api", "settings"]:
            payload = self.read_json()
            return self.send_json(save_settings(payload))

        if segments == ["api", "settings", "test"]:
            payload = self.read_json()
            return self.send_json(test_deepseek_connection(payload))

        if len(segments) == 4 and segments[:2] == ["api", "projects"] and segments[3] == "files":
            project_id = segments[2]
            body = self.read_body(MAX_UPLOAD_BYTES)
            fields, files = parse_multipart(body, self.headers.get("Content-Type", ""))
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
            # 解析可能触发 OCR（每页 1-2 秒），改走后台任务队列，避免阻塞 HTTP 线程。
            with connect() as conn:
                file_row = conn.execute("SELECT * FROM project_files WHERE id = ?", (file_id,)).fetchone()
                if not file_row:
                    return self.send_error_json("文件不存在", 404)
                if file_row["parse_status"] == "解析中" and not _parse_lock_stale(file_row["updated_at"]):
                    return self.send_error_json("该文件正在解析中，请稍候", 409)
                project_id = file_row["project_id"]
                conn.execute(
                    "UPDATE project_files SET parse_status = ?, updated_at = ? WHERE id = ?",
                    ("解析中", now(), file_id),
                )
            job_id = enqueue(project_id, "file_parse", lambda: run_parse_job(file_id))
            return self.send_json({"job_id": job_id, "status": "pending"}, 202)

        if len(segments) == 5 and segments[:2] == ["api", "projects"] and segments[3:] == ["analysis", "geology"]:
            project_id = segments[2]
            require_project(project_id)
            job_id = enqueue(project_id, "analysis_geology", lambda: analyze_geology(project_id))
            return self.send_json({"job_id": job_id, "status": "pending"}, 202)

        if len(segments) == 5 and segments[:2] == ["api", "projects"] and segments[3:] == ["coordinates", "analyze"]:
            payload = self.read_json()
            project_id = segments[2]
            prompt = str(payload.get("prompt") or "").strip()
            require_project(project_id)
            job_id = enqueue(project_id, "coordinate_analyze", lambda: analyze_project_coordinates(project_id, prompt))
            return self.send_json({"job_id": job_id, "status": "pending"}, 202)

        if len(segments) == 5 and segments[:2] == ["api", "projects"] and segments[3:] == ["auction-notices", "fetch"]:
            payload = self.read_json()
            url = str(payload.get("url") or "").strip()
            if not url:
                return self.send_error_json("公告链接不能为空")
            project_id = segments[2]
            require_project(project_id)
            job_id = enqueue(project_id, "notice_fetch", lambda: run_notice_fetch_job(project_id, url))
            return self.send_json({"job_id": job_id, "status": "pending"}, 202)

        if len(segments) == 4 and segments[:2] == ["api", "auction-notices"] and segments[3] == "analyze":
            notice_id = segments[2]
            job_id = enqueue(None, "notice_reanalyze", lambda: run_notice_reanalyze_job(notice_id))
            return self.send_json({"job_id": job_id, "status": "pending"}, 202)

        if len(segments) == 5 and segments[:2] == ["api", "projects"] and segments[3:] == ["reports", "summary"]:
            payload = self.read_json()
            snapshot = payload.get("map_snapshot") if isinstance(payload.get("map_snapshot"), dict) else None
            return self.send_json(generate_summary_report(segments[2], snapshot), 201)

        return self.send_error_json("接口不存在", 404)

    def patch_record(self, table: str, record_id: str, updates: dict[str, object]) -> None:
        """按白名单字段更新单条记录并返回最新行；无可更新字段时报 400。"""
        if not updates:
            return self.send_error_json("没有可更新字段")
        updates = {**updates, "updated_at": now()}
        assignments = ", ".join(f"{key} = ?" for key in updates)
        with connect() as conn:
            conn.execute(f"UPDATE {table} SET {assignments} WHERE id = ?", (*updates.values(), record_id))
            row = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (record_id,)).fetchone()
        return self.send_json(row_to_dict(row) or {}, 200 if row else 404)

    # PATCH /api/<resource>/{id} 白名单字段，统一用 patch_record 处理。
    PATCH_RESOURCES = {
        "projects": {
            "name", "mine_name", "mineral_type", "right_type", "location", "area",
            "valid_until", "mining_elevation", "exploration_level", "mining_method",
            "production_scale", "resource_summary", "risk_level", "status",
        },
        "risks": {"level", "title", "description", "suggestion", "user_note", "status"},
        "auction-notices": set(AUCTION_NOTICE_COLUMNS) - {"url", "source_site", "raw_html_path", "raw_text"},
    }
    PATCH_TABLES = {"projects": "projects", "risks": "risks", "auction-notices": "auction_notices"}

    def route_patch(self) -> None:
        segments = [unquote(seg) for seg in urlparse(self.path).path.strip("/").split("/") if seg]
        payload = self.read_json()
        if len(segments) == 3 and segments[0] == "api" and segments[1] in self.PATCH_RESOURCES:
            resource = segments[1]
            allowed = self.PATCH_RESOURCES[resource]
            updates = {key: payload.get(key) for key in allowed if key in payload}
            return self.patch_record(self.PATCH_TABLES[resource], segments[2], updates)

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
        if len(segments) == 3 and segments[:2] == ["api", "reports"]:
            with connect() as conn:
                row = conn.execute("SELECT file_path FROM reports WHERE id = ?", (segments[2],)).fetchone()
                conn.execute("DELETE FROM reports WHERE id = ?", (segments[2],))
            if row:
                try:
                    Path(row["file_path"]).unlink(missing_ok=True)
                except OSError:
                    pass
            return self.send_json({"deleted": segments[2]})
        return self.send_error_json("接口不存在", 404)


def main() -> None:
    init_db()
    cleanup_jobs()
    # 默认仅监听本机回环地址；服务器部署建议保持 127.0.0.1 并由 Nginx 反向代理对外，
    # 若需直接对外可设 MINING_PLATFORM_HOST=0.0.0.0（务必自行加好防火墙/鉴权）。
    host = os.environ.get("MINING_PLATFORM_HOST", "127.0.0.1")
    port = int(os.environ.get("MINING_PLATFORM_PORT", "8765"))
    server = ThreadingHTTPServer((host, port), AppHandler)
    print(f"Mining platform running at http://{host}:{port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
