from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.routing import iter_route_contexts

import events_get
from errors import (
    AccessError, ApiFailure, ConflictError, handle_access_error, handle_api_failure, handle_conflict_error,
    handle_validation_error,
)
from routers import me, registration, scheduling, scheduling_detail, scheduling_response

app = FastAPI(
    title="対面活動自動化 bot",
    description="「仕様案」と表示された操作は API の設計資料です。それ以外の操作は実行できます。",
)
app.add_exception_handler(RequestValidationError, handle_validation_error)
app.add_exception_handler(AccessError, handle_access_error)
app.add_exception_handler(ApiFailure, handle_api_failure)
app.add_exception_handler(ConflictError, handle_conflict_error)
app.include_router(events_get.router)
app.include_router(me.router)
# 固定のパス（/api/scheduling/setup）を、調整回IDを受け取る詳細より先に登録する。
app.include_router(scheduling.router)
app.include_router(scheduling_detail.router)
app.add_exception_handler(registration.RegistrationError, registration.handle_registration_error)
app.include_router(registration.router)
app.include_router(scheduling_response.router)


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


def registered_http_operations(application: FastAPI) -> set[tuple[str, str]]:
    operations = set()
    for route in iter_route_contexts(application.routes):
        path = route.path_format
        if path is not None and route.methods:
            operations.update((method.lower(), path) for method in route.methods)
    return operations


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
        add_planned_api(schema, registered_http_operations(app))
        registration.add_registration_examples(schema)
        scheduling.add_scheduling_examples(schema)
        scheduling_detail.add_cycle_examples(schema)
        app.openapi_schema = schema
    return app.openapi_schema


app.openapi = openapi_with_planned_api
