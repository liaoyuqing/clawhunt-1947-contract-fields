from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from .api import router as contracts_router
from .db import Base, engine
from .settings import APP_NAME, APP_VERSION


def create_app() -> FastAPI:
    app = FastAPI(
        title=APP_NAME,
        version=APP_VERSION,
        description=(
            "合同抽取字段的查询、修改与选用备选值接口。"
            "鉴权由 S2-IAM 桩提供（doc.contract.review）；校验引擎对接 DOC-019 重算。"
        ),
    )

    @app.on_event("startup")
    def _create_schema() -> None:
        # 本地/演示环境直接建表；生产由 Alembic 迁移（见 alembic/versions）。
        Base.metadata.create_all(bind=engine)

    @app.get("/healthz", tags=["ops"], summary="存活探针")
    def healthz() -> dict:
        return {"status": "ok", "app": APP_NAME, "version": APP_VERSION}

    app.include_router(contracts_router)

    @app.exception_handler(ValueError)
    async def _value_error_handler(_request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"code": "invalid_value", "message": str(exc)})

    return app


app = create_app()
