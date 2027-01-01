"""AI provider + analyze DTOs."""
from __future__ import annotations

from typing import Annotated, Any, Optional

from pydantic import BaseModel, Field


class AIProviderIn(BaseModel):
    name: str = Field(max_length=100)
    provider: str = Field(max_length=40)
    model: str = Field(max_length=200)
    api_key: str = Field(default="", max_length=512)
    api_base: Optional[str] = Field(default=None, max_length=2048)
    temperature: float = 0.2
    max_tokens: int = 1024
    #: 这个模型的上下文窗口（token）。**0 = 不填** —— 服务端按模型目录自动探测。
    context_window: int = 0
    is_default: bool = False
    enabled: bool = True
    #: 透传给 LiteLLM 的 provider 参数。值是**任意 JSON 形状** —— `top_p` 是
    #: 浮点、`stop` 是数组、`thinking` 是对象。只能是字符串的话，这些参数
    #: 要么被类型报错拒掉、要么被静默忽略，读者以为配上了而实际没生效。
    #:
    #: 目的地相关的键由领域层禁掉（`entities/ai.py` 的 `_RESERVED_EXTRA_KEYS`），
    #: 这一层只管形状。
    extra: dict[str, Any] = Field(default_factory=dict)


class AIProviderOut(BaseModel):
    id: int
    name: str
    provider: str
    model: str
    api_base: Optional[str] = None
    temperature: float
    max_tokens: int
    #: 读者填的窗口（0 = 自动探测）。
    context_window: int
    #: **实际生效**的窗口与来源（manual / auto / fallback）—— 界面上要显示
    #: 「这个 8192 是你填的还是我们猜的」，只给一个数字是在冒充事实。
    context_window_effective: int
    context_window_source: str
    is_default: bool
    enabled: bool
    extra: dict[str, Any] = Field(default_factory=dict)
    api_key_masked: str  # never expose the secret back to UI


class AIHistoryTurn(BaseModel):
    """One completed question/answer turn sent back as conversation context.

    **这两个上限只守传输，不做语义裁剪。** 真正裁到模型预算里的是
    `AIUseCases._prepare_history`（`HISTORY_MAX_*`）—— 它先遮蔽、再按轮次与
    总字符数截断，是**唯一**该决定「发多少上下文」的地方。

    此前这里的 `answer` 上限（8000 字符）低于模型自己就能产出的长度
    （`MAX_TOKENS_CEILING = 8192` token ≈ 8192 个中文字符，英文约 32000），而
    `question` 上限（2000）也低于 `AIAnalyzeIn.question` 收的 4000 —— 于是读者
    第一轮拿到一份详尽分析（或问了 3000 字），第二轮追问时那条记录进 history
    就被 Pydantic 拒掉 → 422，而界面只显示一句英文校验片段和一个永远失败的
    「重试」。

    放宽到「调用方实际能产生的长度」：截断是用例层的事，传输层不该替它拒绝
    一个合法的追问。
    """

    #: 与 `AIAnalyzeIn.question` 同上限 —— 读者第一轮能问多长，第二轮它进
    #: history 就能多长。
    question: str = Field(default="", max_length=4000)
    #: 模型 `max_tokens` 上限 8192 token；一个 token 至少一个字符，而英文约
    #: 4 字符/token —— 留到 4x 才不会在合法的长回答上拒绝追问。
    answer: str = Field(default="", max_length=32768)


class AIRetrievalIn(BaseModel):
    """一次**服务端取证**的请求条件。

    **条件由人给，执行由服务端做。** 模型不参与决定检索什么 ——
    理由见 `application/use_cases/ai_retrieval.py` 的模块文档（provider
    无保证、不可观测、循环无界、信任边界扩张）。

    **只读**：取证只调 `read_logs` / `list_pods`，不碰任何写集群的 API。

    **上限都在这里**，不是在用例里：坏输入要在**读集群之前**被拒 ——
    `gather_pods` 把每个 Pod 的异常都记成「读不到」，所以一路传到
    adapter 才抛的坏参数，会被渲染成「我们读不到日志」。
    """

    #: 在哪个命名空间找。取证是**跨 Pod**的（同一工作负载的其它副本，
    #: 或者同命名空间的别的服务），所以命名空间是必填的。
    namespace: str = Field(min_length=1, max_length=253)
    #: 查询语法串 —— 与日志面板同一门语言（`domain/services/log_query.py`）。
    #: 空 = 只要时间窗里的全部行。
    query: str = Field(default="", max_length=200)
    #: 时间窗的起点。`5m` / `2h` / ISO 串。空 = 不限。
    since: str = Field(default="", max_length=64)
    #: 时间窗的终点。ISO 串。空 = 读到最新。
    until: str = Field(default="", max_length=64)
    #: 容器名。空 = 全部容器（含 init 容器）。
    container: str = Field(default="", max_length=253)
    #: 指定一个 Pod。空 = 该命名空间里的全部 Pod。
    pod: str = Field(default="", max_length=253)
    #: 每个 Pod 取多少行。与 `/pods/{ns}/{name}/logs` 同一个区间。
    tail_lines: int = Field(default=200, ge=10, le=5000)
    #: 最多带回多少行。取证的行会与浏览器那份一起进 prompt，两份加起来
    #: 要过 token 预算（默认 8,000 tokens），所以这里给一个独立的界。
    limit: int = Field(default=200, ge=10, le=500)
    #: 读**上一轮**（`kubectl logs --previous` 那份）。
    #:
    #: 重启过的容器根因在上一轮：当前实例只带「进程起来了」。此前取证没有这个
    #: 开关，AI 拿到的永远是重启后的干净日志，模型会答「服务正常启动，没有
    #: 错误」，而真相是它 OOM 了 7 次。
    previous: bool = False


class AIRetrievalOut(BaseModel):
    """一次取证的结果 —— 「找过什么、找到多少」这些事实。

    **这些事实要一起看**：只看 `lines` 会让读者以为「这个条件就是这个
    范围」。`unreadable_pods` 里的那些 Pod 是**读不到**（不是没有日志），
    `skipped_pods` 里的是**没读**（超过上限）—— 两者都不是「没有」。
    """

    lines: list[str] = Field(default_factory=list)
    pods_total: int = 0
    pods_read: int = 0
    unreadable_pods: list[str] = Field(default_factory=list)
    skipped_pods: list[str] = Field(default_factory=list)
    #: 扫描了多少行（取回来之后按查询筛之前）。
    total_scanned: int = 0
    #: 命中查询条件的行数（可能大于 `lines` 的长度 —— 被 limit 裁了）。
    matched: int = 0
    #: 取回的行被 limit 裁过。
    truncated: bool = False
    #: 服务端遮蔽了几处疑似凭据。与其它出口同一个数。
    redacted_count: int = 0


class AISnippetIn(BaseModel):
    """一段**粘贴**进来的日志片段 —— 不挂在任何 Pod 上。

    读者从工单、聊天记录、或者别的工具里拷来一段日志，想直接让模型分析。
    与 Pod 分析同一条遮蔽/降噪/预算链路，只是没有 namespace/name 头。
    """

    provider_id: int = Field(ge=1, le=2**63 - 1)
    question: str = Field(default="请分析这段日志的根因、异常点和建议", max_length=4000)
    log_lines: list[Annotated[str, Field(max_length=8000)]] = Field(
        default_factory=list, max_length=2000,
    )
    scope: str = Field(default="", max_length=500)
    #: 粘贴的是读者**特意选出来**的一段 —— 不按尾部窗口裁（见 `AIAnalyzeIn`）。
    explicit_selection: bool = False
    context: str = Field(default="", max_length=20000)
    context_is_user_supplied: bool = False
    history: list[AIHistoryTurn] = Field(default_factory=list, max_length=8)
    # 服务端取证（可选）。粘贴的片段来自工单 / 聊天记录，读者常常想拿**集群里
    # 现在的**日志对照着看 —— 给了就后端自己去取，条件由读者给。
    #
    # `namespace` 必填：取证是跨 Pod 的，片段本身不属于任何对象，没有可推断的
    # 命名空间。
    retrieval: AIRetrievalIn | None = None


class AIAnalyzeIn(BaseModel):
    # int64 bound: FastAPI/Pydantic int handles arbitrary precision, but the
    # SQL provider_id column is a 64-bit integer — reject absurd ids at the
    # edge with a 422 instead of letting them reach the database.
    provider_id: int = Field(ge=1, le=2**63 - 1)
    question: str = Field(default="请分析这些日志的根因、异常点和建议", max_length=4000)
    log_lines: list[Annotated[str, Field(max_length=8000)]] = Field(default_factory=list, max_length=2000)
    # 范围声明：这些行是怎么筛出来的（level>=error · trace=…）。它进 prompt
    # 头 —— 不说清范围，模型会把「只有 error 行」误当成「日志只有 error」。
    scope: str = Field(default="", max_length=500)
    #: 这些行是读者**逐行选中**的（不是筛出来的尾部窗口）。
    #:
    #: 选中行的根因在**前面**：读者框选 800 行是为了让模型看从首次报错开始的
    #: 那一段。按尾部窗口裁（`_bounded` 的 `[-500:]` + `fit_lines_budget` 保尾）
    #: 会把根因行丢掉，只留一串连锁症状的尾巴。
    #:
    #: 所以选中模式下服务端**不按行数裁**（DTO 的 2000 行上限仍然守着传输），
    #: 只受 token 预算约束 —— 而预算裁剪会如实报出裁了多少行。
    explicit_selection: bool = False
    # 这些日志行属于一个 Pod 还是一个工作负载。
    #
    # - 空 = 一个 Pod（默认，与以前的请求一致）；
    # - 四个工作负载类型（Deployment / StatefulSet / DaemonSet / ReplicaSet）
    #   = 该工作负载的聚合日志：行**可能**来自它的几个 Pod。
    #
    # 不传的话 prompt 头会写成 `# Pod: ns/name`，而聚合日志的几行来自不同
    # 副本 —— 那等于告诉模型它们是同一个进程的输出。实际发了几个副本的行，
    # 后端不知道（单副本的 Deployment 也只有一行），所以提示里只说「可能」。
    # 校验在路由里做，这里只留一个普通字符串。
    target_kind: str = Field(default="", max_length=64)
    # 一段**证据文本**（不是日志行）：Pod 事件原文、节点快照等。
    #
    # 它和 log_lines 是两条不同的证据形态，所以分成两个字段而不是塞进
    # log_lines：log_lines 是「一行一条日志」，而事件原文是带 reason/message/
    # 次数/时间的记录，塞进去会被当成日志行解析，模型会按日志的读法去读它。
    #
    # 自带的证据必须显式声明（`context_is_user_supplied`）—— 它是**数据**，
    # 不是核实过的集群状态。不区分的话，读者写一句「这个集群昨天 OOM 了」，
    # 模型会当成事实顺着编。
    context: str = Field(default="", max_length=20000)
    context_is_user_supplied: bool = False
    # 证据窗口声明（取的是最近 N 行 / 共 M 行），进 prompt 头，避免模型
    # 把截取后的尾部当成完整日志。
    evidence_window: str = Field(default="", max_length=300)
    # Earlier turns of the same on-screen conversation (bounded server-side
    # too). They are context, not evidence: the model must still ground its
    # answer in the evidence of this request.
    history: list[AIHistoryTurn] = Field(default_factory=list, max_length=8)
    # 服务端取证（可选）。给了就**后端自己去集群取**这份证据，条件由
    # 读者给 —— 模型不参与决定检索什么。
    #
    # `None` = 不取证，行为与以前逐字不变（`log_lines` 仍是唯一的证据）。
    retrieval: AIRetrievalIn | None = None


class AIContextOut(BaseModel):
    """The cluster snapshot a cluster-level question is grounded in.

    Assembled by the BACKEND, from the same use cases and the same verdict
    service the dashboard reads — so the model and the reader see the same
    cluster.

    **Cluster-level asking is retired** (the product decision: the dashboard
    already answers "who is broken", and the model's unique value is reading
    unstructured text). This endpoint stays because the node-level path
    reuses the same assembling machinery.

    **`None` means "could not be read".** It is not zero: "0 nodes" is a
    fact about the cluster, while "could not read the node list" is a fact
    about permissions. Collapsing them makes the model state a falsehood.
    """

    cluster: str
    namespace: str
    view: str
    total_pods: int
    running: int
    pending: int
    failed: int
    succeeded: int
    # Verdict buckets — the same ones the dashboard and the pod list use.
    error_pods: int
    warning_pods: int
    nodes_ready: Optional[int] = None
    nodes_total: Optional[int] = None
    warning_events: Optional[int] = None
    # The pods named in the snapshot. Only these get linked in an answer:
    # they are what the model actually read, so the link points at a pod
    # that exists.
    pods: list[str] = Field(default_factory=list)
    # What could not be read, and why.
    unavailable: list[str] = Field(default_factory=list)
    # The machine-facing snapshot — exactly what goes into the prompt.
    prompt: str


class AINodeContextOut(BaseModel):
    """节点上下文 —— 给节点级提问用的那份事实清单。

    **与 `AIContextOut` 的区别**：那一份是**集群**的（Pod 计数、告警数），
    这一份是**节点**的（状态、原因、余量、Pod 密度）。两者的共同点是
    「读不到就说读不到」。

    `prompt` 是原样进提示词的那段文本；`nodes` 是点名的那几个节点，
    答案里**只**链接它们 —— 它们是模型真正读到的东西。
    """

    cluster: str
    #: 节点总数。None = 读不到整个列表。
    total_nodes: Optional[int] = None
    #: 就绪的节点数。None = 读不到。
    ready_nodes: Optional[int] = None
    #: 没就绪的节点数。None = 读不到。
    not_ready_nodes: Optional[int] = None
    #: 点名的节点。
    nodes: list[str] = Field(default_factory=list)
    #: 读不到的维度（节点名 → 维度名）。
    unavailable: dict[str, list[str]] = Field(default_factory=dict)
    #: 读不到的**整体**项。
    unavailable_summary: list[str] = Field(default_factory=list)
    #: True when the focused node is not present in the read node list.
    focus_missing: bool = False
    #: 原样进提示词的那段文本。
    prompt: str


class AIResourceContextOut(BaseModel):
    """资源上下文 —— 问一个资源时，模型看到的那份事实清单。

    与 `AINodeContextOut` 同一条纪律：**读不到就说读不到**。
    `verdict_tone` / `verdict_issue` 与页面同源（`domain/services/*_verdict.py`），
    `prompt` 是原样进提示词的那段文本。

    `found=False` 表示「列表读到了，但命名空间里没有这个东西」—— 它与
    「读不到列表」（403/502，由 k8s_call 映射）是两件事，不能互相冒充。
    """

    kind: str
    namespace: str
    name: str
    cluster: str
    #: 目标是否找到。False = 读到了列表但没有这个东西。
    found: bool
    #: 判定档位（success / warning / error）。找不到时为空串。
    verdict_tone: str = ""
    #: 判定的具体问题（no_endpoints…）。没话可说 / 找不到时为 None。
    verdict_issue: Optional[str] = None
    #: 读不到的维度与缺失事实。「读不到」不是「没有问题」。
    unavailable: list[str] = Field(default_factory=list)
    #: 原样进提示词的那段文本。
    prompt: str


class AIAnalyzeOut(BaseModel):
    answer: str
    model: str
    latency_ms: int
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    # 本次遮蔽了几处疑似凭据。
    #
    # 读者问的从来不是「你有没有遮蔽」，而是「你遮蔽了什么」—— 而那个数
    # 要能当场核对。「我们会遮蔽凭据」是一句承诺，「本次遮蔽了 3 处」是
    # 一件可以验证的事。
    redacted_count: int = 0
    # 本次降噪折掉了几行（相邻重复折叠）。0 = 没有重复可折。
    #
    # 与 `redacted_count` 同一条纪律：读者可以核对的那个数。
    denoised_count: int = 0
    # 本次因为 token 预算从前面裁掉了几行。0 = 全量发出去了。
    budget_dropped: int = 0
    # 发出的行里有被 token 预算**单行截断**的（` …[truncated]`）。单行截断时
    # 行数不变、`budget_dropped` 为 0 —— 所以它需要自己的标志，否则读者看不到
    # 任何「有一行被截断了」的提示。
    line_truncated: bool = False
    # 模型的回答在 max_tokens 处被截断了（finish_reason=length）。截断的
    # 「根因 + 下一步」不能被当成完整结论 —— 必须明确告诉读者。
    truncated: bool = False
    # ── 服务端取证的覆盖事实（读者也要看到）──────────────────────────────
    #
    # 此前这些只进了模型那份 prompt（`build_retrieval_prompt`）：模型知道
    # 证据不全，读者却不知道。答案的边界必须对两边都成立。
    #: 取证时**读不到日志**的 Pod（读失败 —— 不是「没有日志」）。
    retrieval_unreadable_pods: list[str] = Field(default_factory=list)
    #: 取证时**超过上限没读**的 Pod（没读，不是读不到）。
    retrieval_skipped_pods: list[str] = Field(default_factory=list)
    #: 取证时到扫描上限而**根本没看过**的行数（与「看过而没命中」不同）。
    retrieval_scan_dropped: int = 0
    #: 取证段被 token 预算从前面裁掉的行数。
    retrieval_budget_dropped: int = 0
    #: 最终进了 prompt 的那段取证行（已遮蔽、降噪、按预算裁剪）—— 与给模型
    #: 的 `## Retrieved logs` 逐行对应。读者要能核对模型看到了哪几行，模型
    #: 逐字引用的取证行也要能匹配到引用角标。
    retrieval_lines: list[str] = Field(default_factory=list)
    #: 这次取证**按什么条件、在哪个范围**读的 —— 证据列表上方的来源说明。
    #: 空串/0 = 没有开取证（与 `retrieval_lines` 同一条事实）。
    retrieval_query: str = ""
    retrieval_namespace: str = ""
    retrieval_since: str = ""
    retrieval_until: str = ""
    retrieval_pods_read: int = 0
    retrieval_pods_total: int = 0