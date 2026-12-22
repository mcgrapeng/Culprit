"""四个工作负载类型的词表只有一份。

以前这份清单有三份拷贝（`use_cases/workloads.py`、`use_cases/aggregate_logs.py`、
`routes/workloads.py` 的 Enum）。三份会漂：那里加一个 kind，另两处不认得，
或者更糟 —— AI 提示头认得的和聚合日志认得的不是同一批。

现在清单在 `domain/value_objects/enums.WORKLOAD_KINDS`，两个 use case 只留
别名。这里盯住三个出口说的是同一件事。
"""
from app.application.use_cases.aggregate_logs import KINDS as AGGREGATE_KINDS
from app.application.use_cases.workloads import KINDS as WORKLOAD_LIST_KINDS
from app.domain.value_objects.enums import WORKLOAD_KINDS
from app.interface.api.v1.routes.workloads import WorkloadKind


def test_the_use_cases_share_the_domain_vocabulary():
    assert WORKLOAD_LIST_KINDS is WORKLOAD_KINDS
    assert AGGREGATE_KINDS is WORKLOAD_KINDS


def test_the_query_enum_lists_the_same_kinds():
    # Enum 是 HTTP 那一层的（它把查询串映射成值），但值的清单不能自己长一份。
    assert tuple(kind.value for kind in WorkloadKind) == WORKLOAD_KINDS


def test_the_mcp_tool_schema_lists_the_same_kinds():
    # MCP 工具的参数 schema 是第四个出口（agent 看到的 kind 枚举）——
    # 这里以前硬写了一份列表，跟三处漂了没人知道。
    from app.interface.api.mcp.tools import TOOLS

    schema = next(t for t in TOOLS if t.name == "list_workloads").input_schema
    assert tuple(schema["properties"]["kind"]["enum"]) == WORKLOAD_KINDS
