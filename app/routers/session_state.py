from __future__ import annotations

import hmac
import logging

from fastapi import APIRouter, Header

from app.config import get_settings
from app.response import fail, ok
from app.schemas.session_state import SessionStateRequest
from app.services import session_state as session_state_svc
from app.services.session_state import SessionStateError

router = APIRouter(tags=["session-state"])
logger = logging.getLogger(__name__)


def _authenticate(provided_token: str | None):
    configured_token = get_settings().cmeagent_state_tool_token
    if not configured_token:
        return fail(
            "会话状态工具尚未配置鉴权令牌",
            status_code=503,
            error_type="state_tool_not_configured",
        )
    if not provided_token or not hmac.compare_digest(provided_token, configured_token):
        return fail(
            "会话状态工具鉴权失败",
            status_code=401,
            error_type="unauthorized",
        )
    return None


@router.post("/api/session/state")
def manage_session_state(
    params: SessionStateRequest,
    state_token: str | None = Header(default=None, alias="X-CmeAgent-Tool-Token"),
):
    auth_error = _authenticate(state_token)
    if auth_error is not None:
        return auth_error
    try:
        result = session_state_svc.manage(params)
        meta = {
            "tool": "session_state_manager",
            "operation": params.operation,
            **result.get("meta", {}),
        }
        return ok("会话状态操作成功", data=result["state"], meta=meta)
    except SessionStateError as exc:
        return fail(
            exc.message,
            status_code=exc.status_code,
            error_type=exc.error_type,
            meta={"tool": "session_state_manager", **(exc.meta or {})},
        )
    except Exception as exc:  # noqa: BLE001
        # 不记录 session_id、患者信息、问题、回答、令牌或数据库异常文本。
        logger.error(
            "session state dependency failed: operation=%s error_type=%s",
            params.operation,
            type(exc).__name__,
        )
        return fail(
            "会话状态服务暂时不可用",
            status_code=503,
            error_type="dependency_unavailable",
            meta={"tool": "session_state_manager"},
        )
