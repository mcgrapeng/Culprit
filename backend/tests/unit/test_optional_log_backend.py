"""默认安装的形状 —— 历史日志后端必须是**可选**的。

三条保证：

1. **默认 `requirements.txt` 里没有历史后端的依赖。** 装了 Culprit 就该
   能跑，不该因为一个没人用的日志后端多装一堆东西。
2. **默认路径不需要任何历史后端的模块。** 没配 `history_log_backend` 时，
   连 `import` 都不该发生 —— 所以「装了但没配」和「没装」的行为逐字
   相同。
3. **默认行为与「从来没有这个功能」一致**：读当前实例 + `--previous`，
   一行不变。

这三条都是**回归**：将来有人「顺手」把 VictoriaLogs 的客户端库加进默认
依赖，这三条里至少有一条会变红。
"""
from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]
APP = BACKEND / "app"

#: 历史后端可能用到的、**不属于**默认安装的包。
#:
#: `httpx` 不在里面 —— 它已经是默认依赖了（`requirements.txt` 里有），
#: 而 VictoriaLogs 的查询就是一个普通的 HTTP POST，不需要客户端库。
OPTIONAL_ONLY_PACKAGES = (
    "victorialogs",
    "vlogs",
    "loki",
    "python-loki",
    "elasticsearch",
    "opensearchpy",
    "clickhouse_connect",
    "clickhouse-driver",
)


def test_the_default_requirements_have_no_history_backend_dependency():
    """默认安装不多带一个历史后端的包。"""
    text = (BACKEND / "requirements.txt").read_text(encoding="utf-8")
    # 去掉注释再逐行看 —— 注释里提到这些名字是允许的（说明它们是可选的）。
    lines = [
        line.split("#", 1)[0].strip().lower()
        for line in text.splitlines()
    ]
    packages = [line for line in lines if line]
    for name in OPTIONAL_ONLY_PACKAGES:
        assert not any(
            pkg == name or pkg.startswith(f"{name}[") or pkg.startswith(f"{name}=")
            or pkg.startswith(f"{name}>") or pkg.startswith(f"{name}<")
            for pkg in packages
        ), f"默认依赖里出现了 {name}"


def test_optional_requirements_exist_and_are_separate():
    """可选依赖有自己的一份清单。"""
    optional = BACKEND / "requirements-optional.txt"
    assert optional.exists(), "可选依赖应该有独立的清单文件"


def test_the_default_path_does_not_import_any_history_backend():
    """没配后端时，连 import 都不该发生。

    这条不只是「洁癖」：历史后端的模块会带自己的依赖（客户端库、SDK），
    在默认路径上 import 它们，等于让一个没人用的功能去拖慢每一次启动，
    或者在依赖没装齐时把整个应用搞挂。
    """
    # 依赖装配里构造适配器的地方必须是**惰性**的 —— import 在函数体内。
    tree = ast.parse((APP / "interface" / "api" / "v1" / "dependencies.py").read_text())
    module_level_imports = [
        node
        for node in tree.body
        if isinstance(node, (ast.Import, ast.ImportFrom))
    ]
    for node in module_level_imports:
        names = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        for name in names:
            assert "logs" not in name or "victorialogs" not in name, (
                f"历史后端的适配器在模块层被 import 了：{name}"
            )


def test_the_unconfigured_history_use_case_has_no_backend():
    """默认配置下，这个用例没有后端 —— 于是接口会说「没配」。"""
    from app.application.use_cases.history_logs import HistoryUseCases
    from app.infrastructure.config.settings import Settings

    settings = Settings(history_log_backend="", history_log_url="")
    assert settings.history_log_configured is False

    uc = HistoryUseCases(None)
    assert uc.backend_name == ""


def test_a_half_configured_backend_is_not_configured():
    """只给一半不算「开启」。

    只给名字没 URL = 没有地方查；只给 URL 没名字 = 不知道用哪个适配器。
    两种情况下接口都必须说「没配」，而不是去猜。
    """
    from app.infrastructure.config.settings import Settings

    assert Settings(history_log_backend="victorialogs", history_log_url="").history_log_configured is False
    assert Settings(history_log_backend="", history_log_url="http://vl:9428").history_log_configured is False
    assert Settings(
        history_log_backend="victorialogs", history_log_url="http://vl:9428",
    ).history_log_configured is True


def test_the_victorialogs_adapter_only_needs_default_dependencies():
    """这个适配器只用默认就有的包。

    它的查询是一个普通的 HTTP POST —— 所以不需要客户端库，`httpx` 就够。
    这正是选它当第一个适配器的原因之一。
    """
    source = (APP / "infrastructure" / "logs" / "victorialogs.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])

    # `re` 是标准库（大小写不敏感子串、OTel 级别数值区间都靠它拼 LogsQL），
    # 不增加任何安装负担 —— 与 `json` / `datetime` 同一档。
    third_party = imported - {
        "app", "__future__", "json", "datetime", "typing", "httpx", "re",
    }
    assert not third_party, f"适配器引入了默认安装之外的包：{third_party}"
    # httpx 确实在默认依赖里。
    assert "httpx" in (BACKEND / "requirements.txt").read_text(encoding="utf-8")


def test_the_configured_field_names_reach_the_adapter():
    """配置里的字段名要**真的**到适配器上。

    不然「客户改了摄取标签名，配了一下」就静默不生效 —— 而症状是
    「永远查不到」（字段名对不上），不报错。

    `history_log_trace_field` 是同一份契约的第四个字段：OTel 集群常把
    trace id 放独立字段、正文里没有，留空则 `trace:` 回落正文子串并由
    `trace_match` 如实报出。它漏在这个夹具里时 `dependencies.history_uc()`
    直接 `AttributeError` —— 这条测试守的就是「配了的东西真的到了」。
    """
    from app.interface.api.v1 import dependencies as deps

    class _FakeSettings:
        history_log_configured = True
        history_log_backend = "victorialogs"
        history_log_url = "http://vl:9428"
        history_log_namespace_field = "k8s.ns.name"
        history_log_pod_field = "k8s.pod"
        history_log_container_field = "k8s.container"
        history_log_trace_field = "k8s.trace_id"

    import app.interface.api.v1.dependencies as dep_mod

    original = dep_mod.get_settings
    dep_mod.get_settings = lambda: _FakeSettings()
    try:
        uc = deps.history_uc()
    finally:
        dep_mod.get_settings = original

    backend = uc._backend
    assert backend is not None
    assert backend._namespace_field == "k8s.ns.name"
    assert backend._pod_field == "k8s.pod"
    assert backend._container_field == "k8s.container"
    assert backend._trace_field == "k8s.trace_id"


def test_an_unset_trace_field_reaches_the_adapter_as_empty():
    """留空 = 不猜：适配器拿到空串，`trace:` 回落正文子串。

    默认安装没有配这个字段。如果适配器拿到 `None` 之外的任何东西，
    `trace:` 会去匹配一个不存在的字段并静默查不到。
    """
    from app.interface.api.v1 import dependencies as deps

    class _FakeSettings:
        history_log_configured = True
        history_log_backend = "victorialogs"
        history_log_url = "http://vl:9428"
        history_log_namespace_field = "kubernetes.namespace"
        history_log_pod_field = "kubernetes.pod.name"
        history_log_container_field = "kubernetes.container.name"
        history_log_trace_field = ""

    import app.interface.api.v1.dependencies as dep_mod

    original = dep_mod.get_settings
    dep_mod.get_settings = lambda: _FakeSettings()
    try:
        uc = deps.history_uc()
    finally:
        dep_mod.get_settings = original

    assert uc._backend is not None
    assert uc._backend._trace_field == ""
