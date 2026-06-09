"""应用级错误类型。

AppError 表示"可以安全展示给用户的业务错误"，携带 HTTP 状态码和提示信息。
其余未预期的异常应记录到后端日志，对外只返回通用提示，避免泄露路径/SQL/堆栈。
"""

from __future__ import annotations


class AppError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
