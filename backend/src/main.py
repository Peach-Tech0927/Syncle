from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from workers import asgi

import events_get
from errors import handle_validation_error

app = FastAPI(
    title="対面活動自動化 bot",
    description="「仕様案」と表示された操作は API の設計資料です。それ以外の操作は実行できます。",
)
Default = asgi.entrypoint(app)

app.add_exception_handler(RequestValidationError, handle_validation_error)
app.include_router(events_get.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/db")
async def database_health(request: Request) -> dict[str, str]:
    try:
        result = await request.scope["env"].DB.prepare("SELECT 1 AS healthy").first("healthy")
    except Exception:
        raise HTTPException(status_code=503, detail="D1 connection failed") from None

    if result != 1:
        raise HTTPException(status_code=503, detail="D1 health check failed")

    return {"status": "ok"}


def openapi_with_planned_api() -> dict:
    if app.openapi_schema is None:
        from planned_api import add_planned_api

        schema = get_openapi(
            title=app.title,
            version=app.version,
            openapi_version=app.openapi_version,
            description=app.description,
            routes=app.routes,
        )
        # 予定IDは任意の文字列で検証エラーにならないため、FastAPI が自動で加える 422 を除く。
        del schema["paths"]["/api/activities/{activity_id}"]["get"]["responses"]["422"]
        add_planned_api(schema)
        app.openapi_schema = schema
    return app.openapi_schema


app.openapi = openapi_with_planned_api
