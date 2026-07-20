from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from app.routers import api_router
from app.response import fail

app = FastAPI(
    title="CmeAgent Tools",
    description="Python Agent 工具后端，路径对齐 agent-java-master",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 与 Java context-path=/agent/service 对齐
app.include_router(api_router, prefix="/agent/service")


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_request, exc: RequestValidationError):
    errors = [
        {
            "loc": list(item.get("loc", ())),
            "msg": item.get("msg"),
            "type": item.get("type"),
        }
        for item in exc.errors()
    ]
    return fail(
        "请求参数校验失败",
        status_code=422,
        error_type="validation_error",
        errors=errors,
    )


@app.get("/health")
def health():
    return {"status": "ok", "service": "agent_Toools"}


@app.get("/agent/service/health")
def service_health():
    return {"status": "ok", "service": "agent_Toools"}
