"""资源级 AI 上下文的组装 —— 问一个资源时，模型看到的**事实清单**。

## 为什么是「事实」而不是「描述」

与 `node_context.py` / `ai_context.py` 同一条纪律，每一条都对应一句
模型会说的假话：

* 每一项要么是读到的**事实**，要么明写 `unreadable`。**没有第三种** ——
  「0 个端点」「0 个 Pod」这类读不到的默认值，模型会当真说给读者听。
* 判定全部复用 `domain/services/*_verdict.py` —— 与页面同一份实现，
  这里不自写判定，否则又是一个会漂的第二实现。
* **顶层目标列表读取失败不吞**：异常冒泡给路由层 `k8s_call`，由它映射成
  403/404/502。「没权限」与「没有这个东西」是两件事，混成一个就是假话。
* **关联证据（Pod / 事件 / 后端 Service）失败降级**：那一段写
  `unreadable` 并进 `unavailable`，不拖垮整次组装，也绝不写成 0。

## 支持哪些 kind

`RESOURCE_KINDS` 是白名单，**大小写敏感**，与路由层共用同一份。
"""
from __future__ import annotations
import asyncio

from dataclasses import dataclass, field
from typing import Optional

from app.domain.entities.resources import (
    HorizontalPodAutoscaler,
    Ingress,
    PersistentVolumeClaim,
    Service,
    Workload,
)
from app.domain.services.access_verdict import (
    hpa_verdict,
    ingress_verdict,
    pvc_verdict,
)
from app.domain.services.log_parser import now_iso
from app.domain.services.pod_verdict import pod_verdict_rank, pod_verdict_tone
from app.domain.services.service_verdict import has_selector, service_verdict
from app.domain.services.workload_verdict import workload_verdict
from app.domain.value_objects.enums import WORKLOAD_KINDS
from app.domain.value_objects.primitives import LabelSelector

#: kind 白名单 —— **大小写敏感**。路由层先用它把非白名单的 kind 拒成 400。
#: 顺序与契约一致：Service / Ingress / 四个工作负载 / PVC / HPA。
RESOURCE_KINDS: tuple[str, ...] = ("Service", "Ingress", *WORKLOAD_KINDS, "PVC", "HPA")

#: 提示里点名多少个关联 Pod。坏的先列（`pod_verdict_rank`），与节点上下文
#: 同一个理由：模型真正需要的是「不健康的那些」。
MAX_RELATED_PODS = 12

#: 每个资源取几条事件。与 Pod 详情页的事件窗口同口径。
EVENT_LIMIT = 10


@dataclass(frozen=True, slots=True)
class ResourceContext:
    """一次资源上下文组装的结果。"""

    kind: str
    namespace: str
    name: str
    cluster: str
    #: 目标是否找到。False = 列表读到了，但命名空间里没有这个东西。
    found: bool
    #: 判定档位（`success` / `warning` / `error`）。找不到时为空串。
    verdict_tone: str = ""
    #: 判定的具体问题（`no_endpoints`…）。没话可说 / 找不到时为 None。
    verdict_issue: Optional[str] = None
    #: 读不到的维度与缺失事实。「读不到」不是「没有问题」。
    unavailable: list[str] = field(default_factory=list)
    #: 原样进提示词的那段文本。
    prompt: str = ""


# ── 渲染小工具 ───────────────────────────────────────────────────────────


def _v(tone, issue) -> tuple[str, Optional[str]]:
    """domain 判定 → (tone 值, issue 值或 None)。"""
    return tone.value, issue.value if issue is not None else None


def _num(value: int | None) -> str:
    """数字：读不到是 `unreadable`，**不是 0**。"""
    return str(value) if value is not None else "unreadable"


def _issue_str(v) -> str:
    return v.issue.value if v.issue is not None else "none"


def _verdict_lines(v) -> list[str]:
    """`verdict: <tone> / <issue or none>` 加读不到的维度行。"""
    lines = [f"  verdict: {v.tone.value} / {_issue_str(v)}"]
    if v.unknown_dimensions:
        lines.append(f"  verdict_unknown_dimensions: {', '.join(v.unknown_dimensions)}")
    return lines


def _pairs(d: dict[str, str]) -> str:
    return ", ".join(f"{_one_line(k)}={_one_line(val)}" for k, val in d.items())


def _one_line(text: object) -> str:
    """把外部文本压成单行：防止换行伪造 `verdict:` / `# Verdict:` 等提示头。"""
    return " ".join(str(text).split())


# ── 各 kind 的目标段（复用 domain 判定，不自写）─────────────────────────


def _service_section(svc: Service) -> tuple[list[str], str, Optional[str]]:
    v = service_verdict(svc)
    lines = [
        "## Resource",
        f"- name: {svc.name}",
        f"  namespace: {svc.namespace}",
        f"  type: {svc.type}",
        f"  cluster_ip: {svc.cluster_ip or 'unset'}",
        f"  external_ips: {', '.join(svc.external_ips) if svc.external_ips else 'none'}",
    ]
    if svc.ports:
        lines.append("  ports:")
        for p in svc.ports:
            lines.append(
                f"    - port={p.port} target_port={p.target_port or 'unset'} "
                f"protocol={p.protocol} node_port={p.node_port if p.node_port is not None else 'unset'}"
            )
    else:
        lines.append("  ports: none")
    lines.append(
        f"  selector: {_pairs(svc.selector)}" if svc.selector
        else "  selector: none (not a selector-based Service)"
    )
    # `endpoint_count` 的 None 与 0 是两件事：None 是没读到，0 是读到的事实。
    lines.append(f"  endpoint_count: {_num(svc.endpoint_count)}")
    lines.append(f"  not_ready_endpoint_count: {_num(svc.not_ready_endpoint_count)}")
    # **地址本身**。只有数量的话，模型知道「3 就绪」却说不出「流量落到
    # 哪台机器上」—— 也就推不出「这个 Pod 的 IP 不在地址里，所以它没被
    # 这个 Service 选中」。没有地址时（空 tuple）不写一行空的。
    if svc.ready_endpoint_addresses:
        lines.append(
            "  ready_endpoint_addresses: "
            + ", ".join(_one_line(a) for a in svc.ready_endpoint_addresses)
        )
    if svc.not_ready_endpoint_addresses:
        lines.append(
            "  not_ready_endpoint_addresses: "
            + ", ".join(_one_line(a) for a in svc.not_ready_endpoint_addresses)
        )
    if svc.endpoints_error:
        lines.append(f"  endpoints_error: {_one_line(svc.endpoints_error)}")
    lines.extend(_verdict_lines(v))
    return lines, v.tone.value, v.issue.value if v.issue is not None else None


def _workload_section(w: Workload) -> tuple[list[str], str, Optional[str]]:
    v = workload_verdict(w)
    lines = [
        "## Resource",
        f"- kind: {w.kind}",
        f"  name: {w.name}",
        f"  namespace: {w.namespace}",
        f"  desired_replicas: {_num(w.desired_replicas)}",
        f"  ready_replicas: {_num(w.ready_replicas)}",
        f"  available_replicas: {_num(w.available_replicas)}",
        f"  updated_replicas: {_num(w.updated_replicas)}",
    ]
    if w.conditions:
        lines.append("  conditions:")
        for c in w.conditions:
            lines.append(
                f"    - {_one_line(c.type)} status={_one_line(c.status)} "
                f"reason={_one_line(c.reason or 'none')} message={_one_line(c.message or 'none')}"
            )
    else:
        lines.append("  conditions: none")
    # 「多久算超时」的阈值（只有 Deployment 有）。没有它，一条
    # `ProgressDeadlineExceeded` 的 condition 只说了「超时了」，模型说
    # 不出「刚过 30 秒」还是「已经超了 10 分钟」—— 那是两种完全不同的处境。
    if w.progress_deadline_seconds is not None:
        lines.append(
            f"  progress_deadline_seconds: {w.progress_deadline_seconds}"
        )
    lines.append(f"  images: {', '.join(_one_line(i) for i in w.images) if w.images else 'none'}")
    if w.revision is not None:
        lines.append(f"  revision: {w.revision}")
    if w.owner_kind:
        lines.append(f"  owner: {_one_line(w.owner_kind)}/{_one_line(w.owner_name)}")
    lines.append(
        f"  selector_labels: {_pairs(w.selector_labels)}"
        if w.selector_labels else "  selector_labels: none"
    )
    if v.unknown_dimensions:
        lines.append(f"  unknown_dimensions: {', '.join(v.unknown_dimensions)}")
    lines.append(f"  verdict: {v.tone.value} / {_issue_str(v)}")
    return lines, v.tone.value, v.issue.value if v.issue is not None else None


def _ingress_section(ing: Ingress) -> tuple[list[str], str, Optional[str]]:
    v = ingress_verdict(ing)
    lines = [
        "## Resource",
        f"- name: {_one_line(ing.name)}",
        f"  class_name: {_one_line(ing.class_name or '(unset; cluster default may apply)')}",
    ]
    # 读不到地址 ≠ 读到空地址。空地址才是 `no_load_balancer`（判定负责说）。
    if not ing.load_balancer_readable:
        lines.append("  load_balancer_ips: unreadable")
    else:
        lines.append(
            f"  load_balancer_ips: {', '.join(_one_line(ip) for ip in ing.load_balancer_ips) if ing.load_balancer_ips else 'none'}"
        )
    lines.extend([
        f"  hosts: {', '.join(_one_line(h) for h in ing.hosts) if ing.hosts else 'none'}",
        f"  tls_count: {ing.tls_count}",
        f"  backend_services: {', '.join(_one_line(b) for b in ing.backend_services) if ing.backend_services else 'none'}",
    ])
    lines.extend(_verdict_lines(v))
    return lines, v.tone.value, v.issue.value if v.issue is not None else None


def _pvc_section(pvc: PersistentVolumeClaim) -> tuple[list[str], str, Optional[str]]:
    v = pvc_verdict(pvc)
    lines = [
        "## Resource",
        f"- name: {_one_line(pvc.name)}",
        f"  phase: {_one_line(pvc.phase) or 'unreadable'}",
        f"  capacity: {_one_line(pvc.capacity) or 'unreadable'}",
        f"  access_modes: {', '.join(_one_line(m) for m in pvc.access_modes) if pvc.access_modes else 'none'}",
        f"  storage_class_name: {_one_line(pvc.storage_class_name) or 'unreadable'}",
        f"  volume_name: {_one_line(pvc.volume_name) or 'not bound'}",
    ]
    lines.extend(_verdict_lines(v))
    return lines, v.tone.value, v.issue.value if v.issue is not None else None


def _hpa_section(hpa: HorizontalPodAutoscaler) -> tuple[list[str], str, Optional[str]]:
    v = hpa_verdict(hpa)
    mu = hpa.metrics_unavailable
    lines = [
        "## Resource",
        f"- name: {_one_line(hpa.name)}",
        f"  target: {_one_line(hpa.target_kind)}/{_one_line(hpa.target_name)}",
        f"  min_replicas: {_num(hpa.min_replicas)}",
        f"  max_replicas: {_num(hpa.max_replicas)}",
        f"  current_replicas: {_num(hpa.current_replicas)}",
        f"  desired_replicas: {_num(hpa.desired_replicas)}",
        f"  metrics_unavailable: {str(mu).lower() if mu is not None else 'unreadable'}",
    ]
    # controller 自己的条件 —— `AbleToScale=False` / `ScalingActive=False`
    # 是「它扩不动」的原始凭据。不给模型看，它只能从副本数猜。
    if hpa.conditions:
        for c in hpa.conditions:
            lines.append(
                f"  condition: {_one_line(c.type)} status={_one_line(c.status)} "
                f"reason={_one_line(c.reason or 'none')}"
            )
    else:
        lines.append("  conditions: none")
    lines.extend(_verdict_lines(v))
    return lines, v.tone.value, v.issue.value if v.issue is not None else None


# ── 关联证据（非顶层：失败降级，绝不失败整请求，绝不写成 0）────────────


async def _related_pods(repo, cluster, namespace, selector, empty_message):
    """按 selector 读关联 Pod。返回 (行, 写进 unavailable 的标签或 None)。"""
    if not selector:
        return ["## Related pods", f"  {empty_message}"], None
    try:
        pods = await repo.list_pods(
            cluster or None, namespace, LabelSelector(pairs=dict(selector)),
            None, None,
        )
        # 纵深防御：即使底层仓储没按 labelSelector/namespace 过滤（缓存或 fake），
        # 进模型证据前也必须严格匹配 selector，不能把别的应用的崩溃 Pod 算进来。
        pods = [
            p for p in pods
            if (not namespace or namespace == "_all" or p.namespace == namespace)
            and all(p.labels.get(k) == v for k, v in selector.items())
        ]
    except Exception:  # noqa: BLE001 —— 关联项失败只降级这一段
        return ["## Related pods", "  related_pods: unreadable"], "related_pods"
    unhealthy = sum(1 for p in pods if pod_verdict_tone(p) is not None)
    # 坏的在前（error/warning 优先），同档按名字 —— 与节点上下文同一策略。
    ordered = sorted(pods, key=lambda p: (-pod_verdict_rank(p), p.name))
    heading = "## Related pods (selector match)"
    if len(pods) > MAX_RELATED_PODS:
        # 只列前 MAX_RELATED_PODS 个时必须说清总数，否则模型把「列出的 12 个」
        # 当成「一共 12 个」（08-P3-2）。
        heading += f" (showing {MAX_RELATED_PODS} of {len(pods)})"
    lines = [
        heading,
        f"- matched: {len(pods)}, unhealthy: {unhealthy}",
    ]
    for p in ordered[:MAX_RELATED_PODS]:
        lines.append(
            f"- {_one_line(p.name)} phase={_one_line(p.phase)} reason={_one_line(p.reason or '-')} "
            f"restarts={p.restart_count} node={_one_line(p.node or 'unset')}"
        )
        for c in p.containers:
            if not c.ready:
                lines.append(
                    f"    not_ready_container: {_one_line(c.name)}: {_one_line(c.state)}/{_one_line(c.reason or 'unknown')}"
                )
    return lines, None


async def _events(repo, cluster, namespace, name):
    """读目标对象的最近事件。返回 (行, 标签或 None)。"""
    try:
        events = await repo.list_events(cluster or None, namespace, name, EVENT_LIMIT)
    except Exception:  # noqa: BLE001
        return ["## Events", "- events: unreadable"], "events"
    lines = ["## Events"]
    if not events:
        lines.append("- none")
    elif len(events) >= EVENT_LIMIT:
        # 仓储按 limit 截断且不报总数 —— 只能诚实说明「只取了最近 N 条」，
        # 不猜总数（08-P3-2）。
        lines.append(
            f"- note: capped at the {EVENT_LIMIT} most recent events; older events may exist"
        )
    for e in events:
        lines.append(
            f"- {_one_line(e.type)} {_one_line(e.reason)} count={e.count} "
            f"last_seen={_one_line(e.last_seen or 'unknown')} message={_one_line(e.message)}"
        )
    return lines, None


async def _backend_services(repo, cluster, namespace, backends):
    """Ingress 的后端 Service 证据：endpoint 数 + 判定（复用 service_verdict）。"""
    try:
        services = await repo.list_services(cluster or None, namespace)
    except Exception:  # noqa: BLE001
        return ["## Backend services", "- backend_services: unreadable"], "backend_services"
    by_name = {s.name: s for s in services}
    lines = ["## Backend services"]
    for b in backends:
        svc = by_name.get(b)
        if svc is None:
            lines.append(f"- {_one_line(b)}: not found in namespace '{_one_line(namespace)}'")
            continue
        v = service_verdict(svc)
        # 与 `_service_section` **同一口径** —— 此前这里只送 `endpoint_count`，
        # 于是一个「3 就绪 + 7 未就绪」的后端在 Ingress 这条路上被读成正常。
        # `unreadable` 与 0 也要分开（None 是没读到，0 是读到的事实）。
        # 纯地址这一块与 `_service_section` 同口径：Ingress 这条路上也要能
        # 看见「地址是谁」，不然「后端有 3 个就绪」仍然答不了「哪台在接流量」。
        addr_lines: list[str] = []
        if svc.ready_endpoint_addresses:
            addr_lines.append(
                "    ready_addresses: "
                + ", ".join(_one_line(a) for a in svc.ready_endpoint_addresses)
            )
        if svc.not_ready_endpoint_addresses:
            addr_lines.append(
                "    not_ready_addresses: "
                + ", ".join(_one_line(a) for a in svc.not_ready_endpoint_addresses)
            )
        lines.append(
            f"- {_one_line(b)}: endpoint_count={_num(svc.endpoint_count)} "
            f"not_ready_endpoint_count={_num(svc.not_ready_endpoint_count)} "
            f"verdict: {v.tone.value} / {_issue_str(v)}"
        )
        lines.extend(addr_lines)
    return lines, None


# ── 组装入口 ─────────────────────────────────────────────────────────────


def _prompt(kind, namespace, name, cluster,
            verdict: tuple[str, Optional[str]] | None,
            unavailable: list[str], sections: list[list[str]],
            *, as_of: str | None = None) -> str:
    parts = [
        f"# Resource: {_one_line(kind)} {_one_line(namespace)}/{_one_line(name)}",
        f"# Cluster: {_one_line(cluster or 'default')}",
    ]
    if verdict is not None:
        tone, issue = verdict
        parts.append(f"# Verdict: {tone} / {issue or 'none'}")
    parts.append(f"# As of: {_one_line(as_of or now_iso())}")
    if unavailable:
        parts.append("# Could not read: " + ", ".join(_one_line(u) for u in unavailable))
    for sec in sections:
        parts.extend(sec)
    return "\n".join(parts)


async def _find_target(repo, kind, cluster, namespace, name):
    """顶层目标读取 —— **异常不吞**，由路由层 k8s_call 映射。"""
    if kind == "Service":
        items = await repo.list_services(cluster or None, namespace)
    elif kind in WORKLOAD_KINDS:
        items = await repo.list_workloads(cluster or None, namespace, kind)
    elif kind == "Ingress":
        items = await repo.list_ingresses(cluster or None, namespace)
    elif kind == "PVC":
        items = await repo.list_pvcs(cluster or None, namespace)
    else:  # HPA（路由层已用 RESOURCE_KINDS 挡掉别的）
        items = await repo.list_hpas(cluster or None, namespace)
    for x in items:
        if x.name == name:
            return x
    return None


async def build_resource_context(
    repo, kind: str, namespace: str, name: str, *, cluster: str = "",
    as_of: str | None = None,
) -> ResourceContext:
    """读一个资源并组装成给模型的事实清单。

    `repo` 是 `K8sRepositoryPort`（鸭子类型，与 `node_context.py` 同法）。

    **顶层目标列表读取失败不吞** —— 异常冒泡给路由层 `k8s_call`，由它
    映射成 403/404/502。关联子项（Pod / 事件 / 后端 Service）失败降级成
    `unreadable` 并进 `unavailable`，不拖垮整次组装。
    """
    if kind not in RESOURCE_KINDS:
        raise ValueError(f"unsupported resource kind: {kind}")

    target = await _find_target(repo, kind, cluster, namespace, name)
    sampled_at = as_of or now_iso()
    if target is None:
        note = f"not found in namespace '{namespace}'"
        return ResourceContext(
            kind=kind, namespace=namespace, name=name, cluster=cluster,
            found=False, unavailable=[note],
            prompt=_prompt(kind, namespace, name, cluster, None, [note], [],
                           as_of=sampled_at),
        )
    events_task = asyncio.create_task(_events(repo, cluster, namespace, name))

    sections: list[list[str]] = []
    unavailable: list[str] = []
    tone: str
    issue: Optional[str]

    if kind == "Service":
        section, tone, issue = _service_section(target)
        sections.append(section)
        if has_selector(target):
            section, label = await _related_pods(
                repo, cluster, namespace, target.selector,
                "related_pods: selector unavailable (cannot match pods without selector)",
            )
        else:
            section, label = ["## Related pods",
                              "  related_pods: not selector-based (Service has no selector)"], None
        sections.append(section)
        if label:
            unavailable.append(label)
    elif kind in WORKLOAD_KINDS:
        section, tone, issue = _workload_section(target)
        sections.append(section)
        # 空 selector 是「读不到选择器」或「本来没写」—— 不能当成 0 个 Pod。
        section, label = await _related_pods(
            repo, cluster, namespace, target.selector_labels,
            "related_pods: selector unavailable (cannot match pods without selector)",
        )
        sections.append(section)
        if label:
            unavailable.append(label)
    elif kind == "Ingress":
        section, tone, issue = _ingress_section(target)
        sections.append(section)
        if target.backend_services:
            section, label = await _backend_services(
                repo, cluster, namespace, target.backend_services,
            )
            sections.append(section)
            if label:
                unavailable.append(label)
    elif kind == "PVC":
        section, tone, issue = _pvc_section(target)
        sections.append(section)
    else:  # HPA
        section, tone, issue = _hpa_section(target)
        sections.append(section)

    section, label = await events_task
    sections.append(section)
    if label:
        unavailable.append(label)

    return ResourceContext(
        kind=kind, namespace=namespace, name=name, cluster=cluster,
        found=True, verdict_tone=tone, verdict_issue=issue,
        unavailable=unavailable,
        prompt=_prompt(kind, namespace, name, cluster, (tone, issue),
                       unavailable, sections, as_of=sampled_at),
    )
