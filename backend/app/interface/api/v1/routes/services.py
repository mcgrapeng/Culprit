"""Service routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.application.dto.services import ServiceListOut
from app.application.use_cases.services import (
    DEFAULT_DIR,
    DEFAULT_SORT,
    ServiceUseCases,
)
from app.interface.api.v1.dependencies import require_permission, service_uc
from app.interface.api.v1.k8s_errors import k8s_call

router = APIRouter(tags=["services"])


@router.get(
    "/services",
    response_model=ServiceListOut,
    dependencies=[Depends(require_permission("services.read"))],
)
async def list_services(
    context: str | None = Query(default=None),
    namespace: str | None = Query(default=None, description="namespace name or '_all'"),
    status: str = Query(
        default="all",
        description="all|error|warning|ok，或一条具体 issue（no_endpoints 等）",
    ),
    search: str | None = Query(default=None),
    sort: str = Query(
        default=DEFAULT_SORT,
        description="name|namespace|type|endpoints|age",
    ),
    dir: str = Query(default=DEFAULT_DIR, description="asc|desc"),
    uc: ServiceUseCases = Depends(service_uc),
):
    """List Services with their endpoint counts and the backend's verdict.

    判定（`verdict_tone` / `verdict_issue`）是后端算的 —— 前端读字段，
    不自己再判一遍。`endpoint_count` 为 null = **没读到** Endpoints，
    不是 0：「后面没有就绪地址」与「我们没读到」是两件事。
    """
    return await k8s_call(
        uc.list_services(context, namespace, status, search, sort, dir),
        what="查询 Service",
    )
