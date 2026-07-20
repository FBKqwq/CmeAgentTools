from typing import Any

from fastapi.responses import JSONResponse


def ok(msg: str = "success", data: Any = None, **extra: Any) -> JSONResponse:
    body: dict[str, Any] = {"code": 0, "msg": msg}
    if data is not None:
        body["data"] = data
    body.update(extra)
    return JSONResponse(content=body)


def fail(msg: str, status_code: int = 500, **extra: Any) -> JSONResponse:
    body: dict[str, Any] = {"code": 1, "msg": msg}
    body.update(extra)
    return JSONResponse(content=body, status_code=status_code)
