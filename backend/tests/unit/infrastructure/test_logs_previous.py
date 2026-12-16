"""Reading the PREVIOUS instance's logs — `kubectl logs --previous`.

重启会换掉一次运行。容器被内核杀掉（OOMKilled）时，kubelet 记下的是
「进程死了」，而「为什么死」写在**上一个**实例的输出里：内存分配失败、
cgroup OOM 前的最后几行。当前实例的日志里那些行根本不存在 —— 重启把它们
换掉了。

而这条路径以前整个是空的：apiserver 的 `read_namespaced_pod_log` 本来就带
`previous` 参数，SDK 也支持，只是从没有人传过。于是「容器重启了 284 次」
这种 Pod，界面上看起来和一个刚启动的 Pod 一模一样 —— 崩溃现场拿不到。

这些测试盯住三件事：
  1. `previous=True` 真的传到了 SDK（否则整条路是死的）；
  2. 默认**不传**这个键（传了也无害，但「没传」才证明开关真的起作用）；
  3. 容器从没重启过时，回答的是「没有上一轮」而不是「Pod 不存在」。
"""
from __future__ import annotations

import asyncio

import pytest
from kubernetes.client.exceptions import ApiException

from app.domain.services.no_previous_instance import NoPreviousInstanceError
from app.domain.value_objects.primitives import ResourceRef
from app.infrastructure.k8s import adapter as adapter_mod

REF = ResourceRef(cluster="c", namespace="ns", kind="Pod", name="p")


class _C:
    def __init__(self, name: str) -> None:
        self.name = name


class _Spec:
    def __init__(self, containers) -> None:
        self.containers = [_C(n) for n in containers]


class _Pod:
    def __init__(self, spec) -> None:
        self.spec = spec


class _Api:
    """Records every `read_namespaced_pod_log` call it receives.

    `previous_ok=False` reproduces the apiserver's answer for a container
    that never restarted: 400 with "previous terminated container not found".
    """

    def __init__(self, logs: str = "2026-10-21T10:00:01.000Z boom\n",
                 previous_ok: bool = True) -> None:
        self.logs = logs
        self.previous_ok = previous_ok
        self.calls: list[dict] = []

    def read_namespaced_pod(self, **kw):
        return _Pod(_Spec(["app"]))

    def read_namespaced_pod_log(self, **kw):
        self.calls.append(dict(kw))
        if kw.get("previous") and not self.previous_ok:
            raise ApiException(
                status=400, reason="previous terminated container not found",
            )
        return self.logs


def _repo(api) -> adapter_mod.KubernetesAdapter:
    repo = object.__new__(adapter_mod.KubernetesAdapter)
    repo._pool = type("P", (), {"get": staticmethod(lambda *a, **k: (api, "ctx"))})()
    repo._session_token = "tok"
    repo._kubeconfig_path = None
    repo._timeout = 5
    return repo


def test_the_keyword_matches_the_real_sdk_signature() -> None:
    """我们传的那个键名，必须真的存在于 Kubernetes SDK 的签名里。

    键名写错（比如 `prev`）不会报错 —— SDK 把它当成未知参数吞掉，或者
    报一个 TypeError 让整个日志面板 500。这条测试对着**真实的**
    `CoreV1Api.read_namespaced_pod_log` 签名断言，SDK 改名就会红。
    """
    import inspect

    from kubernetes.client import CoreV1Api

    params = inspect.signature(CoreV1Api.read_namespaced_pod_log).parameters
    assert "previous" in params, "SDK 不再接受 previous 参数了"


def test_asking_for_the_previous_instance_reaches_the_apiserver() -> None:
    """`previous=True` 必须真的到了 SDK —— 否则这条路径是死的。

    断言的是**传下去的值**，不是「函数跑完了」：整条链路上任何一个环节
    忘了传，读者看到的都是同一个空面板。
    """
    api = _Api()
    asyncio.run(_repo(api).read_logs(REF, "app", 100, None, previous=True))
    assert api.calls, "SDK 一次都没被叫到"
    assert api.calls[0].get("previous") is True


def test_the_default_read_does_not_ask_for_the_previous_instance() -> None:
    """默认**不传** `previous` 这个键。

    apiserver 的默认值就是 False，所以传 `previous=False` 也无害 —— 但
    「没传」才是「这个开关真的在控制它」的证据。只断言「结果是 False」
    的话，把代码改成永远传 False 也能过。
    """
    api = _Api()
    asyncio.run(_repo(api).read_logs(REF, "app", 100, None))
    assert api.calls
    assert "previous" not in api.calls[0]


def test_the_previous_instance_logs_come_back() -> None:
    api = _Api("2026-10-21T10:00:01.000Z OOMKilled before restart\n")
    entries = asyncio.run(
        _repo(api).read_logs(REF, "app", 100, None, previous=True)
    )
    assert [e.content for e in entries] == ["OOMKilled before restart"]
    assert entries[0].container == "app"


def test_a_container_that_never_restarted_says_so() -> None:
    """从没重启过的容器：说「没有上一轮」，不是「Pod 不存在」。

    这两种答案把读者引向完全不同的地方 —— 前者只需要接受「它没崩过」，
    后者要去找 Pod 为什么不见了。apiserver 用的是同一个 400，翻译成哪个
    说法是这个代码的责任。
    """
    api = _Api(previous_ok=False)
    with pytest.raises(NoPreviousInstanceError) as exc:
        asyncio.run(_repo(api).read_logs(REF, "app", 100, None, previous=True))
    assert exc.value.container == "app"


def test_a_missing_pod_is_not_mistaken_for_a_missing_previous_instance() -> None:
    """Pod 真没了（404）时，不能报成「没有上一轮」。

    这两个答案差着一个数量级：一个是「这个容器没崩过」，另一个是「Pod
    被人删了」。所以只有 400 + previous 才转，404 照旧往上抛。
    """
    class _Gone(_Api):
        def read_namespaced_pod_log(self, **kw):
            raise ApiException(status=404, reason="pods not found")

    with pytest.raises(ApiException) as exc:
        asyncio.run(_repo(_Gone()).read_logs(REF, "app", 100, None, previous=True))
    assert exc.value.status == 404
