"""统一错误类型与异常处理：把领域异常映射为稳定的 ``{error: {code, message, hint, field}}`` 结构。"""
from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from ria.contracts import RiaNotFoundError, RiaUnavailableError, RiaValidationError

logger = logging.getLogger("ria.api")

UNAVAILABLE_HINT = "可切换为示例数据（mock，离线）继续体验"


class ApiError(Exception):
    """API 层业务错误基类（带 HTTP 状态码与稳定错误码）。"""

    status_code: int = 400
    code: str = "INTERNAL_ERROR"

    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        code: Optional[str] = None,
        hint: Optional[str] = None,
        field: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.message = str(message)
        if status_code is not None:
            self.status_code = int(status_code)
        if code is not None:
            self.code = str(code)
        self.hint = hint
        self.field = field


class ConfirmationRequiredError(ApiError):
    """未确认版本尝试应用 / 未确认槽位试图进入下游。"""

    status_code = 409
    code = "CONFIRMATION_REQUIRED"


class DuplicateRecordError(ApiError):
    """重复录入同月实绩（replace=False）。"""

    status_code = 409
    code = "DUPLICATE_RECORD"


def error_body(
    code: str,
    message: str,
    *,
    hint: Optional[str] = None,
    field: Optional[str] = None,
) -> dict[str, Any]:
    """统一错误响应体。"""
    payload: dict[str, Any] = {"code": code, "message": message}
    if hint:
        payload["hint"] = hint
    if field:
        payload["field"] = field
    return {"error": payload}


def _json_error(
    status_code: int,
    code: str,
    message: str,
    *,
    hint: Optional[str] = None,
    field: Optional[str] = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=error_body(code, message, hint=hint, field=field),
    )


def _field_from_loc(loc: Any) -> Optional[str]:
    if not isinstance(loc, (list, tuple)):
        return None
    parts = [str(x) for x in loc if str(x) not in ("body", "query", "path")]
    return ".".join(parts) or None


def register_exception_handlers(app: FastAPI) -> None:
    """在 FastAPI 实例上注册全局异常处理。"""

    @app.exception_handler(ApiError)
    async def _handle_api_error(_: Request, exc: ApiError) -> JSONResponse:
        return _json_error(
            exc.status_code,
            exc.code,
            exc.message,
            hint=exc.hint,
            field=exc.field,
        )

    @app.exception_handler(RiaValidationError)
    async def _handle_validation(_: Request, exc: RiaValidationError) -> JSONResponse:
        return _json_error(422, "VALIDATION_ERROR", str(exc) or "参数校验失败")

    @app.exception_handler(RiaNotFoundError)
    async def _handle_not_found(_: Request, exc: RiaNotFoundError) -> JSONResponse:
        return _json_error(404, "NOT_FOUND", str(exc) or "请求的资源不存在")

    @app.exception_handler(RiaUnavailableError)
    async def _handle_unavailable(_: Request, exc: RiaUnavailableError) -> JSONResponse:
        message = str(exc) or "外部服务暂不可用"
        hint = UNAVAILABLE_HINT
        if "mock" in message.lower() or "示例数据" in message:
            # 领域层可能已带切回提示，仍统一补一条可操作 hint
            hint = UNAVAILABLE_HINT
        return _json_error(503, "UNAVAILABLE", message, hint=hint)

    @app.exception_handler(RequestValidationError)
    async def _handle_request_validation(
        _: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = exc.errors() or []
        first = errors[0] if errors else {}
        loc = _field_from_loc(first.get("loc"))
        msg = str(first.get("msg") or "请求参数格式不正确")
        label = f"「{loc}」" if loc else ""
        return _json_error(
            422,
            "VALIDATION_ERROR",
            f"请求参数校验失败：{label}{msg}",
            field=loc,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        status_code = int(exc.status_code or 500)
        detail = exc.detail if isinstance(exc.detail, str) else ""
        if status_code == 404:
            return _json_error(404, "NOT_FOUND", detail or "接口或资源不存在")
        if status_code == 405:
            return _json_error(405, "METHOD_NOT_ALLOWED", detail or "请求方法不被允许")
        if status_code == 503:
            return _json_error(503, "UNAVAILABLE", detail or "服务暂不可用", hint=UNAVAILABLE_HINT)
        code = "VALIDATION_ERROR" if 400 <= status_code < 500 else "INTERNAL_ERROR"
        return _json_error(status_code, code, detail or "请求处理失败")

    @app.exception_handler(Exception)
    async def _handle_unexpected(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled API error: %s", exc)
        return _json_error(500, "INTERNAL_ERROR", "服务器内部错误，请稍后重试")


__all__ = [
    "ApiError",
    "ConfirmationRequiredError",
    "DuplicateRecordError",
    "UNAVAILABLE_HINT",
    "error_body",
    "register_exception_handlers",
]
