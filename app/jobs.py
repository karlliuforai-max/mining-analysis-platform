"""轻量后台任务。

地质分析、公告分析都要调用 DeepSeek，单次可能耗时上百秒。若在请求线程里同步执行，
客户端只能干等、无法取消、也容易触发超时。这里用一个小线程池把这类任务挪到后台，
请求侧立即拿到 job_id，再通过 GET /api/jobs/{id} 轮询状态和结果。

每个任务自己通过 db.connect() 开独立连接，符合 sqlite 每线程一连接的要求。
"""

from __future__ import annotations

import json
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

try:
    from .db import connect, new_id, now
except ImportError:
    from db import connect, new_id, now


_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="job")


def _set_status(job_id: str, status: str, *, result: Any = None, error: str | None = None) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE jobs SET status = ?, result = ?, error = ?, updated_at = ? WHERE id = ?",
            (
                status,
                json.dumps(result, ensure_ascii=False) if result is not None else None,
                error,
                now(),
                job_id,
            ),
        )


def enqueue(project_id: str | None, job_type: str, func: Callable[[], dict[str, Any]]) -> str:
    """登记一个 pending 任务并提交后台执行，返回 job_id。"""
    job_id = new_id("job")
    stamp = now()
    with connect() as conn:
        conn.execute(
            "INSERT INTO jobs (id, project_id, job_type, status, created_at, updated_at) VALUES (?, ?, ?, 'pending', ?, ?)",
            (job_id, project_id, job_type, stamp, stamp),
        )

    def task() -> None:
        _set_status(job_id, "running")
        try:
            result = func()
            _set_status(job_id, "done", result=result)
        except Exception as exc:  # noqa: BLE001 - 任务内任何异常都要记录并标记失败
            traceback.print_exc()
            _set_status(job_id, "failed", error=str(exc))

    _EXECUTOR.submit(task)
    return job_id


def cleanup_jobs(keep: int = 200) -> int:
    """只保留最近 keep 条任务记录，删除其余，防止 jobs 表无限增长。返回删除条数。"""
    with connect() as conn:
        deleted = conn.execute(
            """
            DELETE FROM jobs
            WHERE id NOT IN (
                SELECT id FROM jobs ORDER BY created_at DESC, id DESC LIMIT ?
            )
            """,
            (keep,),
        ).rowcount
    return deleted or 0


def get_job(job_id: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if not row:
        return None
    data = dict(row)
    if data.get("result"):
        try:
            data["result"] = json.loads(data["result"])
        except json.JSONDecodeError:
            pass
    return data
