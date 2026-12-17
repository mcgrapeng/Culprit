"""检查器的路由。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.application.dto.checks import ChecksOut
from app.application.use_cases.checks import DEFAULT_DIR, ChecksUseCases
from app.interface.api.v1.dependencies import checks_uc, require_permission
from app.interface.api.v1.k8s_errors import k8s_call

router = APIRouter(tags=["checks"])

_STATUS_DESC = "all|error|warning|info，或一条具体的 rule_id（如 workload.image_latest_tag）"


@router.get(
    "/checks",
    response_model=ChecksOut,
    dependencies=[Depends(require_permission("checks.read"))],
)
async def list_checks(
    context: str | None = Query(default=None),
    namespace: str | None = Query(default=None, description="namespace name or '_all'"),
    status: str = Query(default="all", description=_STATUS_DESC),
    search: str | None = Query(default=None),
    sort: str = Query(default="severity", description="severity|name|namespace|rule"),
    dir: str = Query(default=DEFAULT_DIR, description="asc|desc"),
    uc: ChecksUseCases = Depends(checks_uc),
):
    """List deterministic check findings.

    A set of pure-function rules over a read-only snapshot of the cluster —
    no model is involved, so every finding is reproducible and explainable.
    Severity is decided by the rule, not by this endpoint.

    `items` are findings; `rules` is the full rule catalogue (a rule that
    never fires and a rule that does not exist must look different).
    `scope_total` says how many objects were checked — so "zero findings"
    can be told apart from "zero objects".
    """
    return await k8s_call(
        uc.list_checks(context, namespace, status, search, sort, dir),
        what="执行检查器",
    )
