"""A trimmed namespace list must not be reported as "this cluster has no namespaces".

**与 `test_nodes_permission_filtering.py` 同一个形状，但信号更强。** 节点那条
要靠 pod 的 `spec.nodeName` 交叉验证（pod 指向了列表里没有的节点）；命名空间
不需要交叉验证 —— **一个集群不可能没有命名空间**：apiserver 自己创建
`default` 与 `kube-system`。删掉它们是运维的极端动作，不是常态。

Teleport 的 `kubernetes_resources` 按角色裁剪资源时**不回 403，回空数组**。于
是 `list_namespace` 读到空列表，如实返回 `[]`，前端渲染成「这个集群没有命名
空间」并把选择器静默禁用 —— 一个运维工具把权限边界说成了集群状态。
"""
from __future__ import annotations

import pytest
from kubernetes.client.exceptions import ApiException

from app.infrastructure.k8s.adapter import KubernetesAdapter


class _FakeList:
    def __init__(self, items) -> None:
        self.items = items


class _FakeApi:
    def __init__(self, items) -> None:
        self._items = items

    def list_namespace(self, **_kw):
        return _FakeList(self._items)


class _FakePool:
    def __init__(self, api) -> None:
        self._api = api

    def get(self, *_a, **_kw):
        return self._api, "fake-context"


def _adapter(items) -> KubernetesAdapter:
    ad = KubernetesAdapter(session_token="t", kubeconfig_path=None)
    ad._pool = _FakePool(_FakeApi(items))
    return ad


def _ns(name: str):
    return type("NS", (), {
        "metadata": type("M", (), {"name": name, "labels": {}, "creation_timestamp": None})(),
        "status": type("S", (), {"phase": "Active"})(),
    })()


@pytest.mark.asyncio
async def test_an_empty_namespace_list_is_a_denial():
    """0 个命名空间 = 被裁了，不是「这个集群是空的」。"""
    with pytest.raises(ApiException) as exc:
        await _adapter([]).list_namespaces(None)
    assert exc.value.status == 403


@pytest.mark.asyncio
async def test_a_normal_namespace_list_is_unaffected():
    """正常路径不能抛 —— 这条闸只在空列表上生效。"""
    namespaces = await _adapter([_ns("default"), _ns("kube-system")]).list_namespaces(None)
    assert [n.name for n in namespaces] == ["default", "kube-system"]


@pytest.mark.asyncio
async def test_a_single_namespace_is_still_a_list():
    """只有一个命名空间是合法的（裁到只剩一个也一样）—— 只有 0 个才是信号。"""
    assert len(await _adapter([_ns("prod")]).list_namespaces(None)) == 1
