"""工作负载（含容器）的检查规则。

这些规则看的是 **spec 上写了什么**，不是「现在跑得怎么样」。「这个容器
有没有 readinessProbe」是一个字段读数，不需要问集群状态，也不需要问模型。

每条规则一个纯函数：`ClusterSnapshot -> Iterable[Finding]`。规则不相互
调用 —— 一条规则的改动不会改变另一条的输出。
"""
from __future__ import annotations

from app.domain.entities.checks import ClusterSnapshot
from app.domain.services.checks.helpers import image_tag, selector_matches
from app.domain.services.checks.model import Finding, Rule, Severity

CATEGORY = "workload"


def _containers(snap: ClusterSnapshot):
    for w in snap.workloads:
        for c in w.containers:
            # init 容器不需要探针，也通常不长期运行 —— 把它们算成「没探针」
            # 会让每个带迁移脚本的 Deployment 都报两次。
            if c.is_init:
                continue
            yield w, c


def _has_pdb_for(snap: ClusterSnapshot, w) -> bool:
    return any(
        p.namespace == w.namespace
        and selector_matches(p.selector_labels, w.pod_labels)
        for p in snap.pdbs
    )


def _no_readiness_probe(snap: ClusterSnapshot):
    for w, c in _containers(snap):
        if not c.has_readiness_probe:
            yield Finding(
                w.kind, w.name, w.namespace,
                f"container {c.name}: no readinessProbe",
                (("container", c.name),),
            )


def _no_liveness_probe(snap: ClusterSnapshot):
    for w, c in _containers(snap):
        if not c.has_liveness_probe:
            yield Finding(
                w.kind, w.name, w.namespace,
                f"container {c.name}: no livenessProbe",
                (("container", c.name),),
            )


def _no_cpu_request(snap: ClusterSnapshot):
    for w, c in _containers(snap):
        if not c.cpu_request:
            yield Finding(
                w.kind, w.name, w.namespace,
                f"container {c.name}: no cpu request — the scheduler cannot plan for it",
                (("container", c.name),),
            )


def _no_memory_request(snap: ClusterSnapshot):
    for w, c in _containers(snap):
        if not c.memory_request:
            yield Finding(
                w.kind, w.name, w.namespace,
                f"container {c.name}: no memory request — this pod is evicted first",
                (("container", c.name),),
            )


def _no_cpu_limit(snap: ClusterSnapshot):
    for w, c in _containers(snap):
        if not c.cpu_limit:
            yield Finding(
                w.kind, w.name, w.namespace,
                f"container {c.name}: no cpu limit — one loop can starve its node",
                (("container", c.name),),
            )


def _no_memory_limit(snap: ClusterSnapshot):
    for w, c in _containers(snap):
        if not c.memory_limit:
            yield Finding(
                w.kind, w.name, w.namespace,
                f"container {c.name}: no memory limit — one leak can take the node down",
                (("container", c.name),),
            )


def _image_latest_tag(snap: ClusterSnapshot):
    """tag 是 `latest` 或者压根没写。

    没写 tag 与写 `latest` 是同一件事（Kubernetes 一样去拉 latest），
    而 digest 不是 —— `image_tag` 用 `""` 表示 digest，所以这里跳过它：
    钉了 digest 的镜像是这些写法里最稳的。
    """
    for w, c in _containers(snap):
        tag = image_tag(c.image)
        if tag == "":
            continue
        if tag is None or tag == "latest":
            yield Finding(
                w.kind, w.name, w.namespace,
                f"container {c.name}: image {c.image} has no pinned tag",
                (("container", c.name), ("image", c.image)),
            )


def _privileged_container(snap: ClusterSnapshot):
    for w, c in _containers(snap):
        if c.privileged:
            yield Finding(
                w.kind, w.name, w.namespace,
                f"container {c.name}: runs privileged — it owns the node",
                (("container", c.name),),
            )


def _privilege_escalation_allowed(snap: ClusterSnapshot):
    for w, c in _containers(snap):
        if c.allow_privilege_escalation:
            yield Finding(
                w.kind, w.name, w.namespace,
                f"container {c.name}: allowPrivilegeEscalation is true",
                (("container", c.name),),
            )


def _root_user(snap: ClusterSnapshot):
    for w, c in _containers(snap):
        if c.run_as_root:
            yield Finding(
                w.kind, w.name, w.namespace,
                f"container {c.name}: runAsUser is 0",
                (("container", c.name),),
            )


def _writable_root_fs(snap: ClusterSnapshot):
    for w, c in _containers(snap):
        if not c.read_only_root_fs:
            yield Finding(
                w.kind, w.name, w.namespace,
                f"container {c.name}: root filesystem is writable",
                (("container", c.name),),
            )


def _host_network(snap: ClusterSnapshot):
    for w in snap.workloads:
        if w.host_network:
            yield Finding(
                w.kind, w.name, w.namespace,
                "hostNetwork is true — the pod shares the node's network",
            )


def _host_pid(snap: ClusterSnapshot):
    for w in snap.workloads:
        if w.host_pid:
            yield Finding(
                w.kind, w.name, w.namespace,
                "hostPID is true — the pod can see every process on the node",
            )


def _host_ipc(snap: ClusterSnapshot):
    for w in snap.workloads:
        if w.host_ipc:
            yield Finding(
                w.kind, w.name, w.namespace,
                "hostIPC is true — the pod shares the node's IPC namespace",
            )


def _automount_sa_token(snap: ClusterSnapshot):
    """默认 ServiceAccount 的 token 被挂进了容器。

    非默认 SA 挂 token 可能是真的需要（调 apiserver）；默认的那个挂了就是
    白给 —— 每一个被攻陷的 pod 都拿到一张能问 apiserver 的票。
    """
    for w in snap.workloads:
        if not w.automount_sa_token:
            continue
        if (w.service_account_name or "default") == "default":
            yield Finding(
                w.kind, w.name, w.namespace,
                "the default service account token is mounted",
            )


def _single_replica_no_pdb(snap: ClusterSnapshot):
    """期望 1 个副本，且没有任何 PDB 保护它。

    单副本本来就没有冗余；一次节点 drain 就会让它彻底不可用 —— 这不一定
    错（有些服务就是单副本），但值得知道。`desired_replicas=None` 是读不
    到，跳过 —— 跳过它是本仓库那条「读不到不是 0」的同一件事。
    """
    if not snap.pdbs_readable:
        # 「没读到 PDB 列表」不是「没有 PDB 保护」。
        return
    for w in snap.workloads:
        if w.desired_replicas != 1:
            continue
        if _has_pdb_for(snap, w):
            continue
        yield Finding(
            w.kind, w.name, w.namespace,
            "runs 1 replica with no PodDisruptionBudget — a drain takes it down",
        )


RULES: tuple[Rule, ...] = (
    Rule("workload.no_readiness_probe", Severity.WARNING, CATEGORY,
         "No readinessProbe", _no_readiness_probe),
    Rule("workload.no_liveness_probe", Severity.WARNING, CATEGORY,
         "No livenessProbe", _no_liveness_probe),
    Rule("workload.no_cpu_request", Severity.WARNING, CATEGORY,
         "No CPU request", _no_cpu_request),
    Rule("workload.no_memory_request", Severity.WARNING, CATEGORY,
         "No memory request", _no_memory_request),
    Rule("workload.no_cpu_limit", Severity.WARNING, CATEGORY,
         "No CPU limit", _no_cpu_limit),
    Rule("workload.no_memory_limit", Severity.WARNING, CATEGORY,
         "No memory limit", _no_memory_limit),
    Rule("workload.image_latest_tag", Severity.WARNING, CATEGORY,
         "Image tag is latest or missing", _image_latest_tag),
    Rule("workload.privileged_container", Severity.ERROR, CATEGORY,
         "Privileged container", _privileged_container),
    Rule("workload.privilege_escalation_allowed", Severity.WARNING, CATEGORY,
         "allowPrivilegeEscalation is true", _privilege_escalation_allowed),
    Rule("workload.root_user", Severity.WARNING, CATEGORY,
         "Container runs as root", _root_user),
    Rule("workload.writable_root_fs", Severity.INFO, CATEGORY,
         "Writable root filesystem", _writable_root_fs),
    Rule("workload.host_network", Severity.WARNING, CATEGORY,
         "hostNetwork is true", _host_network),
    Rule("workload.host_pid", Severity.WARNING, CATEGORY,
         "hostPID is true", _host_pid),
    Rule("workload.host_ipc", Severity.WARNING, CATEGORY,
         "hostIPC is true", _host_ipc),
    Rule("workload.automount_sa_token", Severity.WARNING, CATEGORY,
         "Default service account token mounted", _automount_sa_token),
    Rule("workload.single_replica_no_pdb", Severity.WARNING, CATEGORY,
         "Single replica with no PodDisruptionBudget", _single_replica_no_pdb),
)
