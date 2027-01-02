import { http } from './client'
import { readSSE, TruncatedStreamError } from './sse'
import type {
  AIAnalyzeOut, AIHistoryTurn, AIRetrievalIn, AIContextOut, AINodeContextOut, AIResourceContextOut, AIProviderOut, AIProviderIn, ClusterOut, DashboardOut,
  EventOut, FavoriteOut, HistoryHitsOut, HistorySearchOut, LogHistoryOut, LogLineOut,
  NamespaceOut, NodeOut, PodOut, PodListOut, ServiceListOut, WorkloadListOut,
  IngressListOut, PVCListOut, HPAListOut,
  ChecksOut, TimelineOut, AggregatedLogsOut,
  ClusterMetricsOut, NodeMetricsOut, PodMetricsOut,
} from '@/api/types'

const ctx = (c?: string | null) => ({ params: { context: c || undefined } })

// Auth shapes live inline (not in types.gen.ts) because the OpenAPI types
// haven't been regenerated against the T7 plugin-backed endpoints yet.
export interface ProviderField {
  name: string
  label: string
  type: string      // "text" | "password" | "otp" | "textarea" | "checkbox"
  required: boolean
  /** One line under the label. The backend sends its own wording; the login
   * page prefers `login.fieldHint.<name>` and falls back to this. */
  hint?: string
  /** 高级/备用字段：默认收起，不直接摆在主表单上。 */
  advanced?: boolean
}
export interface ProviderInfo {
  id: string
  label: string
  /** 这种登录方式是否问「用户名」（kubeconfig 凭据本身即身份，为 false）。 */
  uses_username?: boolean
  fields: ProviderField[]
}
export interface AuthSessionInfo {
  username: string
}
export interface AuthStatus {
  configured: boolean
  provider: ProviderInfo | null
  /** 这台部署提供的全部登录方式：登录页先让读者选一种，再给表单。 */
  providers?: ProviderInfo[]
  auth_required: boolean
  /** 显式允许无鉴权运行（ALLOW_OPEN_MODE=true 且没配任何认证方式）。 */
  open_mode?: boolean
  /** 没配认证方式也没显式开开放模式 —— 每个请求都会被 401。 */
  auth_unconfigured?: boolean
  client_session: boolean
  session: AuthSessionInfo | null
}
export interface PreflightCheck {
  key: string
  ok: boolean
  label: string
  detail: string
  fix: string
  /** `prepare()` 能把这一项自动补齐 —— 面板据此给「一键完成前置准备」。 */
  fixable?: boolean
}
export interface PreflightResult {
  provider: string
  ready: boolean
  checks: PreflightCheck[]
}
export interface LoginResult {
  ok: boolean
  kube_clusters: string[]
  message: string
  /** Non-null when enumeration FAILED (not "there are none"). An empty
   *  `kube_clusters` together with this set means the UI must NOT continue on
   *  the host kubeconfig — that would show the server's cluster, not the
   *  user's. */
  clusters_error: string | null
  /** Who this session belongs to. The cluster selection this browser holds is
   *  keyed on it: a cluster choice belongs to the identity, not the browser. */
  username?: string | null
}
export interface ChooseClusterResult {
  ok: boolean
  cluster: string
  context: string
}

export const authApi = {
  status: () => http.get<AuthStatus>('/auth/status').then((r) => r.data),
  // 没有表单上下文（Teleport）走 GET 的静态检查；集群凭据带着 server /
  // kubeconfig 走 POST /auth/preflight/check —— 路径里带 kubeconfig 不行。
  preflight: (provider: string, params?: Record<string, string>) => {
    const hasParams = !!params && Object.keys(params).length > 0
    return hasParams
      ? http
          .post<PreflightResult>('/auth/preflight/check', { provider, params }, { timeout: 15_000 })
          .then((r) => r.data)
      : http.get<PreflightResult>('/auth/preflight', { params: { provider } }).then((r) => r.data)
  },
  // 一键完成前置准备：后端把能自动补的项补上（写服务端 .env 的受控白名单），
  // 再返回重新检查的结果。同一条请求可能包含一次网络探测，给足超时。
  preparePreflight: (provider: string, params?: Record<string, string>) =>
    http
      .post<PreflightResult>('/auth/preflight/prepare', { provider, params: params ?? {} }, { timeout: 20_000 })
      .then((r) => r.data),
  // Login can take a while when the cluster enforces MFA — `tsh` fails fast at
  // 20s when no OTP is supplied and gets a 60s budget when one is, and after
  // that the route still enumerates the user's clusters (`tsh kube ls`, 15s).
  // 90s covers both so a slow-but-successful sign-in does not look like an
  // axios timeout to the reader.
  login: (username: string, fields: Record<string, string>, provider?: string | null) =>
    http.post<LoginResult>(
      '/auth/login',
      provider ? { username, fields, provider } : { username, fields },
      { timeout: 90_000 },
    ).then((r) => r.data),
  // `POST /auth/cluster` runs `tsh kube login <name>` with a 30s backend
  // timeout (or plugin acquire work of similar size), so it gets the same
  // headroom as login rather than the 30s client default.
  chooseCluster: (cluster: string) =>
    http.post<ChooseClusterResult>(
      '/auth/cluster', { cluster }, { timeout: 90_000 },
    ).then((r) => r.data),
  kubeClusters: () =>
    http.get<string[]>('/auth/kube-clusters', { timeout: 15_000 }).then((r) => r.data),
  logout: () => http.post('/auth/logout').then((r) => r.data as { ok: boolean }),
}

export const clustersApi = {
  list: () => http.get<ClusterOut[]>('/clusters').then((r) => r.data),
}

export const namespacesApi = {
  list: (cluster?: string | null) =>
    http.get<NamespaceOut[]>('/namespaces', { params: { context: cluster || undefined } }).then((r) => r.data),
}

export const podsApi = {
  /**
   * 一页 Pod + 分面计数。
   *
   * 不给 limit 就是全量（DashboardView 要全量算判定桶）；PodListView 给
   * limit/offset，只带走一页 —— 以前这里一次拉全集群，筛选排序切片全在
   * 浏览器里，代码自称「分页器是假的」。
   */
  list: (params: {
    cluster?: string | null; namespace?: string | null;
    status?: string; search?: string; labelSelector?: string;
    attention?: boolean;
    sort?: string; dir?: 'asc' | 'desc';
    limit?: number; offset?: number;
    signal?: AbortSignal;
  }) =>
    http.get<PodListOut>('/pods', {
      params: {
        context: params.cluster || undefined,
        namespace: params.namespace || undefined,
        status: params.status, search: params.search,
        label_selector: params.labelSelector,
        attention: params.attention || undefined,
        sort: params.sort, dir: params.dir,
        limit: params.limit, offset: params.offset,
      },
      signal: params.signal,
    }).then((r) => r.data),
  get: (cluster: string | null, namespace: string, name: string) =>
    http.get<PodOut>(`/pods/${encodeURIComponent(namespace)}/${encodeURIComponent(name)}`, ctx(cluster)).then((r) => r.data),
  stats: (cluster?: string | null, namespace?: string | null) =>
    http.get<DashboardOut>('/pods/stats', {
      params: { context: cluster || undefined, namespace: namespace || undefined },
    }).then((r) => r.data),
  historyLogs: (
    cluster: string | null, namespace: string, name: string,
    container?: string | null, tail = 500, since?: string,
    previous?: boolean, until?: string,
  ) =>
    http.get<LogHistoryOut>(
      `/pods/${encodeURIComponent(namespace)}/${encodeURIComponent(name)}/logs`,
      { params: {
          context: cluster || undefined,
          container: container || undefined,
          tail_lines: tail,
          since: since || undefined,
          // `until` 是同一个窗口的上界，与聚合接口同一个口径（ISO 时间戳或
          // `5m` / `1h` 短格式）。kubelet 只认 `sinceSeconds`，所以后端在解析
          // 每一行的时间戳之后裁掉晚于 `until` 的行 —— **没有时间戳的行不会
          // 被丢掉**（我们不知道它什么时候打的，丢掉就是把证据当成了没有）。
          // 解析不了、或 `until <= since`，是 400，且发生在读任何容器之前。
          until: until || undefined,
          // `previous` asks for the PREVIOUS instance's output — the one
          // from before the last restart. It only reads as true when set:
          // sending `false` would put a key in the query string that the
          // backend has to interpret, and the absence is the honest
          // encoding of "the current instance".
          previous: previous ? true : undefined,
      } },
    ).then((r) => r.data),
}

export const logsApi = {
  /**
   * 跨 Pod 的历史日志检索。
   *
   * 这条路是**可选的**：后端没配历史日志后端时，接口仍然返回 200，但
   * `available` 是 false 且带一句人话说明为什么 —— **不是** `total: 0`。
   * 零条与「没查」是两件事：前者是关于集群的事实，后者是关于我们与
   * 后端之间那条链路的事实。
   */
  history: (
    namespace: string,
    params?: {
      pod?: string | null
      container?: string | null
      since?: string | null
      until?: string | null
      keyword?: string | null
      query?: string | null
      /**
       * 级别下限（`err` / `warn` / `info` / `debug`）。
       *
       * 与 `query` 里的 `level:` 是同一件事 —— 后端翻译走同一条路径。
       * 芯片点出来的就是它，读者不必记得级别词怎么拼。
       */
      level?: string | null
      /**
       * 把 `query` 里的裸词与短语当**正则**（RE2 方言 —— 后端引擎）。
       */
      regex?: boolean
      /** 区分大小写（默认不敏感，与实时面板一致）。 */
      case_sensitive?: boolean
      sort?: 'asc' | 'desc'
      limit?: number
      offset?: number
    },
  ) =>
    http.get<HistorySearchOut>('/logs/history', {
      params: {
        namespace,
        pod: params?.pod || undefined,
        container: params?.container || undefined,
        since: params?.since || undefined,
        until: params?.until || undefined,
        keyword: params?.keyword || undefined,
        query: params?.query || undefined,
        level: params?.level || undefined,
        regex: params?.regex || undefined,
        case_sensitive: params?.case_sensitive || undefined,
        sort: params?.sort || undefined,
        limit: params?.limit ?? 500,
        offset: params?.offset ? params.offset : undefined,
      },
    }).then((r) => r.data),

  /**
   * 整个范围的日志量分布 —— 「尖峰在哪一段」。
   *
   * 与 `history` 是**同一套条件**（同一个 namespace / pod / 时间窗 / 查询
   * 语法 / 级别 / 正则 / 大小写），但它是整个范围而不是一页 —— 后端用
   * VictoriaLogs 的 `/select/logsql/hits` 直接对齐到等宽时间桶里数。
   *
   * `available=false` 与 `history` 同一个意思：链路不通，不是「这段时间
   * 没有日志」。界面据此说「读不到」，不画一张空图。
   */
  historyHits: (
    namespace: string,
    params?: {
      pod?: string | null
      container?: string | null
      since?: string | null
      until?: string | null
      keyword?: string | null
      query?: string | null
      level?: string | null
      regex?: boolean
      case_sensitive?: boolean
      buckets?: number
    },
  ) =>
    http.get<HistoryHitsOut>('/logs/history/hits', {
      params: {
        namespace,
        pod: params?.pod || undefined,
        container: params?.container || undefined,
        since: params?.since || undefined,
        until: params?.until || undefined,
        keyword: params?.keyword || undefined,
        query: params?.query || undefined,
        level: params?.level || undefined,
        regex: params?.regex || undefined,
        case_sensitive: params?.case_sensitive || undefined,
        buckets: params?.buckets ?? 40,
      },
    }).then((r) => r.data),

  streamUrl: (
    cluster: string | null | undefined, namespace: string, name: string,
    container?: string | null, tail = 200,
    since?: string | null, until?: string | null,
  ) => {
    const qs = new URLSearchParams()
    if (cluster) qs.set('context', cluster)
    if (container) qs.set('container', container)
    qs.set('tail_lines', String(tail))
    if (since) qs.set('since', since)
    if (until) qs.set('until', until)
    return `/api/v1/pods/${encodeURIComponent(namespace)}/${encodeURIComponent(name)}/logs/stream?${qs.toString()}`
  },

  /**
   * 一个工作负载的聚合日志 —— 多副本合成一条轴，每行带 pod / 容器归属。
   *
   * 权限与单 Pod 日志相同（pods.logs）。`tail_lines` 是**每个 Pod** 的，
   * 与 `kubectl logs --all-containers --tail=N` 一个口径。
   *
   * `since` 也是每个 Pod 一份（短格式 5m / 1h 或 ISO，后端 max_length 64），
   * 与 `tail_lines` 叠加：先切窗口，再取窗内最后 N 行。解析不了的 `since`
   * 是 400，而且发生在读任何 Pod 之前 —— 它不会变成 `unreadable_pods`。
   *
   * `until` 是同一个窗口的上界（ISO 时间戳或短格式）。kubelet 只认 `sinceSeconds`，
   * 所以后端在解析每一行的时间戳之后裁掉晚于 `until` 的行；解析不了或早于 `since`
   * 同样是 400，而且同样在读任何 Pod 之前。
   */
  /**
   * 聚合日志实时流的 URL（给 `EventSource` 用 —— GET，所以不用 fetch）。
   *
   * 与 `aggregate` 同一套查询参数；`since`/`until` 是同一个窗口的两端，
   * `query` 走服务端同一条查询语法，`previous` 读崩溃前那一轮。
   *
   * **不传 `tail_lines`**：跟读的每路 poll 自己决定窗口（与快照是两件事：
   * 快照要的是「回填多少行」，流要的是「从现在起的新行」）。
   */
  aggregateStreamUrl: (params: {
    cluster?: string | null
    namespace: string
    name: string
    kind?: string
    container?: string | null
    since?: string | null
    until?: string | null
    query?: string | null
    previous?: boolean
    regex?: boolean
    caseSensitive?: boolean
  }) => {
    const qs = new URLSearchParams()
    qs.set('namespace', params.namespace)
    qs.set('name', params.name)
    qs.set('kind', params.kind || 'Deployment')
    if (params.cluster) qs.set('context', params.cluster)
    if (params.container) qs.set('container', params.container)
    if (params.since) qs.set('since', params.since)
    if (params.until) qs.set('until', params.until)
    if (params.query) qs.set('query', params.query)
    if (params.previous) qs.set('previous', 'true')
    if (params.regex) qs.set('regex', 'true')
    if (params.caseSensitive) qs.set('case_sensitive', 'true')
    return `/api/v1/logs/aggregate/stream?${qs.toString()}`
  },
  aggregate: (params: {
    cluster?: string | null
    namespace: string
    name: string
    kind?: string
    container?: string | null
    since?: string | null
    until?: string | null
    tailLines?: number
    /**
     * 查询语法（`level:err`、`container:app`、`pod:xxx`、`trace:…`、
     * `key=value`）—— 与日志面板、历史检索同一门语言。
     *
     * **服务端筛**（不是字面子串）：轴是每个 Pod 的 tail，筛选发生在
     * 服务端，所以 `total` 是「符合条件且读到的行数」。
     */
    query?: string | null
    /**
     * 读每个容器的**上一个实例**（重启前那一轮）—— `kubectl logs --previous`。
     *
     * 一个 Deployment 整体 CrashLoopBackOff 时，根因在崩溃前那一轮输出里，
     * 而当前实例可能只说了句「starting」。没有这个开关，聚合页永远看不到它。
     */
    previous?: boolean
    /**
     * 把裸词/短语当正则 —— 与日志面板的 `.*` 开关同一件事。
     *
     * 服务端此前这门语言没有这个开关，于是带正则的查询不能下推、聚合页只能
     * 在前端筛已经读回来的那段窗口。现在服务端也认它，两边同一条口径。
     */
    regex?: boolean
    /** 区分大小写 —— 与日志面板的 `Aa` 开关同一件事。 */
    caseSensitive?: boolean
  }) =>
    http.get<AggregatedLogsOut>('/logs/aggregate', {
      params: {
        context: params.cluster || undefined,
        namespace: params.namespace,
        name: params.name,
        kind: params.kind || 'Deployment',
        container: params.container || undefined,
        since: params.since || undefined,
        until: params.until || undefined,
        tail_lines: params.tailLines || undefined,
        query: params.query || undefined,
        previous: params.previous || undefined,
        regex: params.regex || undefined,
        case_sensitive: params.caseSensitive || undefined,
      },
    }).then((r) => r.data),
}

export const eventsApi = {
  list: (params: { cluster?: string | null; namespace?: string | null; involved?: string; limit?: number }) =>
    http.get<EventOut[]>('/events', {
      params: {
        context: params.cluster || undefined,
        namespace: params.namespace || undefined,
        // Wire name is `involved`. `involved_name` is the RESPONSE field, and
        // sending it meant FastAPI dropped it — the filter did nothing.
        involved: params.involved || undefined,
        limit: params.limit || 200,
      },
    }).then((r) => r.data),
}

export const nodesApi = {
  list: (cluster?: string | null) =>
    http.get<NodeOut[]>('/nodes', { params: { context: cluster || undefined } }).then((r) => r.data),
}

/**
 * 资源用量（metrics.k8s.io）。
 *
 * **这些端点几乎不返回错误。** metrics-server 没装 / 被裁 / 权限不足是
 * 常态 —— 那时响应体里 `readable=false` 且 `reason` 说明为什么，HTTP 状态
 * 码仍然是 200。把 404 变成 500 会让调用方以为「整个页面坏了」，而真相
 * 是「这份集群没有用量数据」。
 */
export const metricsApi = {
  /** 集群级用量快照（Overview 用）。 */
  cluster: (params: { cluster?: string | null; namespace?: string | null }) =>
    http.get<ClusterMetricsOut>('/metrics/cluster', {
      params: { context: params.cluster || undefined, namespace: params.namespace || undefined },
    }).then((r) => r.data),
  /** 一个节点的用量（节点页的卡片用）。 */
  node: (params: { cluster?: string | null; name: string }) =>
    http.get<NodeMetricsOut>(`/metrics/nodes/${encodeURIComponent(params.name)}`, {
      params: { context: params.cluster || undefined },
    }).then((r) => r.data),
  /** 一个 Pod 的容器用量（Pod 详情页用）。 */
  pod: (params: { cluster?: string | null; namespace: string; name: string }) =>
    http.get<PodMetricsOut>(
      `/metrics/pods/${encodeURIComponent(params.namespace)}/${encodeURIComponent(params.name)}`,
      { params: { context: params.cluster || undefined } },
    ).then((r) => r.data),
}

export const servicesApi = {
  /**
   * Service 列表，带 Endpoints 计数与后端算的判定。
   *
   * `status` 可以是判定桶（`error` / `warning` / `ok`）或一条具体的
   * issue（`no_endpoints` 等）；`all` = 不筛。
   */
  list: (params: {
    cluster?: string | null
    namespace?: string | null
    status?: string
    search?: string
    sort?: string
    dir?: string
  }) =>
    http.get<ServiceListOut>('/services', {
      params: {
        context: params.cluster || undefined,
        namespace: params.namespace || undefined,
        status: params.status || 'all',
        search: params.search || undefined,
        sort: params.sort || undefined,
        dir: params.dir || undefined,
      },
    }).then((r) => r.data),
}

export const workloadsApi = {
  /**
   * 工作负载列表（Deployment / StatefulSet / DaemonSet / ReplicaSet），
   * 带后端算的判定。
   *
   * `kind` 是筛选的一部分，不是路由的一部分：四个资源在「能不能用」上是
   * 同一个形状，共用一份判定与一条链路。
   */
  list: (params: {
    cluster?: string | null
    namespace?: string | null
    kind?: string
    status?: string
    search?: string
    sort?: string
    dir?: string
  }) =>
    http.get<WorkloadListOut>('/workloads', {
      params: {
        context: params.cluster || undefined,
        namespace: params.namespace || undefined,
        kind: params.kind || undefined,
        status: params.status || 'all',
        search: params.search || undefined,
        sort: params.sort || undefined,
        dir: params.dir || undefined,
      },
    }).then((r) => r.data),
}

export const accessApi = {
  /** Ingress 列表，带后端算的判定。 */
  ingresses: (params: {
    cluster?: string | null
    namespace?: string | null
    status?: string
    search?: string
    sort?: string
    dir?: string
  }) =>
    http.get<IngressListOut>('/ingresses', {
      params: {
        context: params.cluster || undefined,
        namespace: params.namespace || undefined,
        status: params.status || 'all',
        search: params.search || undefined,
        sort: params.sort || undefined,
        dir: params.dir || undefined,
      },
    }).then((r) => r.data),

  /** PVC 列表，带后端算的判定。 */
  pvcs: (params: {
    cluster?: string | null
    namespace?: string | null
    status?: string
    search?: string
    sort?: string
    dir?: string
  }) =>
    http.get<PVCListOut>('/pvcs', {
      params: {
        context: params.cluster || undefined,
        namespace: params.namespace || undefined,
        status: params.status || 'all',
        search: params.search || undefined,
        sort: params.sort || undefined,
        dir: params.dir || undefined,
      },
    }).then((r) => r.data),

  /** HPA 列表，带后端算的判定。 */
  hpas: (params: {
    cluster?: string | null
    namespace?: string | null
    status?: string
    search?: string
    sort?: string
    dir?: string
  }) =>
    http.get<HPAListOut>('/hpas', {
      params: {
        context: params.cluster || undefined,
        namespace: params.namespace || undefined,
        status: params.status || 'all',
        search: params.search || undefined,
        sort: params.sort || undefined,
        dir: params.dir || undefined,
      },
    }).then((r) => r.data),
}

export const checksApi = {
  /** 跑确定性检查器并拿回发现清单（含全部规则元数据）。 */
  list: (params: {
    cluster?: string | null
    namespace?: string | null
    status?: string
    search?: string
    sort?: string
    dir?: string
  }) =>
    http.get<ChecksOut>('/checks', {
      params: {
        context: params.cluster || undefined,
        namespace: params.namespace || undefined,
        status: params.status || 'all',
        search: params.search || undefined,
        sort: params.sort || undefined,
        dir: params.dir || undefined,
      },
    }).then((r) => r.data),
}

export const timelineApi = {
  /** 变更时间线 —— 事件、发布、容器启动对齐到一条轴。 */
  whatChanged: (params: {
    cluster?: string | null
    namespace?: string | null
    limit?: number
  }) =>
    http.get<TimelineOut>('/timeline', {
      params: {
        context: params.cluster || undefined,
        namespace: params.namespace || undefined,
        limit: params.limit || undefined,
      },
    }).then((r) => r.data),
}

export const favoritesApi = {
  list: () => http.get<FavoriteOut[]>('/favorites').then((r) => r.data),
  add: (payload: Omit<FavoriteOut, 'id' | 'created_at'>) =>
    http.post<FavoriteOut>('/favorites', payload).then((r) => r.data),
  remove: (id: number) => http.delete(`/favorites/${id}`),
}

/**
 * 证据包导出 —— 一次排查的现场，一个能离线打开的 HTML 文件。
 *
 * 返回的不是 JSON，是**整份文件的文本**（响应是 `text/html`）。所以这里
 * 用 `responseType: 'text'` 拿原文，并在浏览器里包成 Blob 下载 —— 服务端
 * 的 `Content-Disposition` 在 XHR 里拿不到（跨域/同源都一样，浏览器不
 * 暴露它），文件名就按同样的规则在本地拼。
 *
 * `aiAnswer` 走请求体而不是 query：那段文字会被服务端脱敏后写进报告，
 * 放进 URL 就等于先把它写进了访问日志。
 */
export const evidenceApi = {
  exportPod: (
    cluster: string | null | undefined,
    namespace: string,
    name: string,
    opts?: { aiAnswer?: string; aiModel?: string; aiEndpoint?: string },
  ) =>
    http.post<string>(
      `/pods/${encodeURIComponent(namespace)}/${encodeURIComponent(name)}/evidence`,
      {
        ai_answer: opts?.aiAnswer ?? '',
        ai_model: opts?.aiModel ?? '',
        ai_endpoint: opts?.aiEndpoint ?? '',
      },
      {
        params: { context: cluster || undefined },
        responseType: 'text',
        // 组装 + 读集群 + 读日志要时间；别在 30s 把一份正在生成的报告
        // 掐断（它不会成功重试，只会让用户以为导出坏了）。
        timeout: 120_000,
      },
    ).then((r) => r.data),
}

export const aiApi = {
  listProviders: () => http.get<AIProviderOut[]>('/ai/providers').then((r) => r.data),
  addProvider: (p: AIProviderIn) => http.post<AIProviderOut>('/ai/providers', p).then((r) => r.data),
  updateProvider: (id: number, p: AIProviderIn) =>
    http.put<AIProviderOut>(`/ai/providers/${id}`, p).then((r) => r.data),
  deleteProvider: (id: number) => http.delete(`/ai/providers/${id}`),
  setDefault: (id: number) =>
    http.post<AIProviderOut>(`/ai/providers/${id}/default`).then((r) => r.data),
  /** 启用它，并停用其它（启用是单选，配置不是）。 */
  enableProvider: (id: number) =>
    http.post<AIProviderOut>(`/ai/providers/${id}/enable`).then((r) => r.data),
  /** 停用它（停用最后一个是可以的）。 */
  disableProvider: (id: number) =>
    http.post<AIProviderOut>(`/ai/providers/${id}/disable`).then((r) => r.data),
  /** Send a minimal probe to a saved provider (works even while disabled). */
  testProvider: (id: number) =>
    http.post<AIAnalyzeOut>(`/ai/providers/${id}/test`, undefined, { timeout: 60_000 }).then((r) => r.data),
  /**
   * The cluster snapshot a cluster-level question is grounded in.
   *
   * **The backend assembles it.** It used to be assembled by the browser —
   * which meant the permission check was not on this path at all (asking
   * needed only `ai.use`, while the stats call the snapshot was built from
   * needed `pods.read`), that the snapshot counted raw `phase` while the
   * dashboard counted verdicts, and that the context was free text the
   * backend took at face value. All three are gone now: the snapshot comes
   * from the same use cases and the same verdict service the reader's
   * dashboard reads.
   */
  context: (cluster: string | null, namespace: string | null, view?: string) =>
    http.get<AIContextOut>('/ai/context', {
      params: {
        context: cluster || undefined,
        namespace: namespace || undefined,
        view: view || undefined,
      },
    }).then((r) => r.data),
  /**
   * 带着证据问一个 Pod 的问题。
   *
   * 证据有两种形态：`logLines`（日志行）与 `context`（事件原文等）。
   * 至少要有一份 —— 两份都空的话，模型只能凭问题里的字编答案。
   *
   * `contextIsUserSupplied` 说清 context 是调用者自己带的还是后端读出来
   * 的。提示里要说清：自带的那段是**数据**，不是核实过的集群状态。
   */
  analyze: (cluster: string | null, namespace: string, name: string,
             providerId: number, logLines: string[], question: string,
             scope: string, signal?: AbortSignal,
             context?: string, contextIsUserSupplied = false,
             /**
              * 这些行属于一个 Pod 还是一个工作负载的多个 Pod（聚合日志）。
              *
              * 空 = 一个 Pod（以前的请求）。四个工作负载类型
              * （`Deployment` / `StatefulSet` / `DaemonSet` / `ReplicaSet`）=
              * 该工作负载的聚合行：prompt 头会写成 `# Workload: …` 并说明
              * 每行带 `[pod/container]` 归属。其它任何值后端 400。
              */
            targetKind?: string,
            evidenceWindow?: string,
            history?: AIHistoryTurn[],
            /**
             * 服务端取证：让**后端**自己去集群取日志证据。
             *
             * 给了就后端去读 —— 条件由读者给，执行由服务端做，模型不参与
             * 决定检索什么（provider 无保证、不可观测、循环无界、信任边界
             * 扩张 —— 见后端 `ai_retrieval.py` 的模块文档）。
             *
             * 不传 = 行为与以前逐字不变。
             */
            retrieval?: AIRetrievalIn) =>
    http.post<AIAnalyzeOut>(
      `/ai/analyze/${encodeURIComponent(namespace)}/${encodeURIComponent(name)}`,
      {
        provider_id: providerId, question,
        log_lines: logLines,
        scope: scope || undefined,
        context: context || undefined,
        context_is_user_supplied: contextIsUserSupplied,
        target_kind: targetKind || undefined,
        evidence_window: evidenceWindow || undefined,
        history: history?.length ? history : undefined,
        retrieval: retrieval || undefined,
      },
      { params: { context: cluster || undefined }, timeout: 90_000, signal },
    ).then((r) => r.data),
  /**
   * The same analysis, delivered token by token.
   *
   * Streaming is not for the looks: a 500-line analysis regularly runs past
   * the backend's hard timeout, and a whole-JSON answer means the reader
   * loses everything the model already wrote. Same reasoning as before —
   * `fetch` rather than `EventSource` because the request carries a body.
   */
  /**
   * 节点事实清单 —— 后端组装的，**不是**浏览器拼的。
   *
   * 与 `/ai/context`（集群快照）同一个理由：浏览器拼的那份不受权限约束，
   * 也不跟着节点页的判定走。
   */
  nodeContext: (cluster: string | null, focus?: string) =>
    http.get<AINodeContextOut>('/ai/nodes/context', {
      params: { context: cluster || undefined, focus: focus || undefined },
    }).then((r) => r.data),
  /**
   * 就一个**节点**提问。
   *
   * 上下文由后端组装（用的是与节点页同一份判定），所以这里不传 context ——
   * 传了的话前端拼的那份会覆盖后端的事实，而两份可能对不上。
   *
   * 节点的事实是**结构化**的，不是日志 —— 所以没有 log_lines。
   */
  analyzeNode: (cluster: string | null, name: string,
                providerId: number, question: string,
                signal?: AbortSignal, history?: AIHistoryTurn[],
                retrieval?: AIRetrievalIn) =>
    http.post<AIAnalyzeOut>(
      `/ai/nodes/${encodeURIComponent(name)}`,
      {
        provider_id: providerId, question,
        history: history?.length ? history : undefined,
        // 服务端取证：给了就后端自己去集群取。节点事实是结构化的，答不了
        // 「它为什么 NotReady」—— 那要日志。
        retrieval,
      },
      { params: { context: cluster || undefined }, timeout: 90_000, signal },
    ).then((r) => r.data),
  /** 服务端实时组装单个资源的事实清单（Service / Ingress / 工作负载 / PVC / HPA）。 */
  resourceContext: (
    cluster: string | null, kind: string, namespace: string, name: string,
  ) => http.get<AIResourceContextOut>(
    `/ai/resources/${encodeURIComponent(kind)}/${encodeURIComponent(namespace)}/${encodeURIComponent(name)}/context`,
    { params: { context: cluster || undefined }, timeout: 30_000 },
  ).then((r) => r.data),
  /**
   * 就一个资源提问 —— 后端重新实时读取集群组装证据，不传前端拼的 context。
   */
  analyzeResource: (
    cluster: string | null, kind: string, namespace: string, name: string,
    providerId: number, question: string, scope: string,
    signal?: AbortSignal, history?: AIHistoryTurn[],
    retrieval?: AIRetrievalIn,
  ) => http.post<AIAnalyzeOut>(
    `/ai/resources/${encodeURIComponent(kind)}/${encodeURIComponent(namespace)}/${encodeURIComponent(name)}`,
    {
      provider_id: providerId, question, scope,
      history: history?.length ? history : undefined,
      // Service / Ingress 的事实清单答不了「为什么 502」—— 那要后端 Pod 的日志。
      retrieval,
    },
    { params: { context: cluster || undefined }, timeout: 90_000, signal },
  ).then((r) => r.data),
  /**
   * 流式版节点提问 —— 证据与 `analyzeNode` 完全同一份（后端读集群组装）。
   *
   * 节点事实的分析同样可能跑过后端硬超时，整包 JSON 意味着超时即全丢；
   * 流式至少保住已写出的部分。SSE 协议与 `analyzePodStream` 一致。
   */
  analyzeNodeStream: async (
    cluster: string | null, name: string,
    providerId: number, question: string,
    onDelta: (text: string) => void,
    signal?: AbortSignal,
    onEvidence?: (info: AnalyzeEvidence) => void,
    history?: AIHistoryTurn[],
    onUsage?: (usage: StreamUsage) => void,
    onTruncated?: () => void,
    retrieval?: AIRetrievalIn,
    scope?: string,
  ): Promise<void> => {
    const resp = await fetch(
      `/api/v1/ai/nodes/${encodeURIComponent(name)}/stream`
        + `?context=${encodeURIComponent(cluster || '')}`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({
          provider_id: providerId, question,
          scope: scope || undefined,
          history: history?.length ? history : undefined,
          // 节点事实是结构化的，答不了「它为什么 NotReady」—— 那要日志。
          retrieval,
        }),
        signal,
      },
    )
    await consumeAnalyzeStream(resp, onDelta, onEvidence, onUsage, onTruncated)
  },
  /**
   * 流式版资源提问 —— 证据与 `analyzeResource` 完全同一份（后端读集群组装）。
   */
  analyzeResourceStream: async (
    cluster: string | null, kind: string, namespace: string, name: string,
    providerId: number, question: string,
    onDelta: (text: string) => void,
    signal?: AbortSignal,
    onEvidence?: (info: AnalyzeEvidence) => void,
    history?: AIHistoryTurn[],
    onUsage?: (usage: StreamUsage) => void,
    onTruncated?: () => void,
    retrieval?: AIRetrievalIn,
    scope?: string,
  ): Promise<void> => {
    const resp = await fetch(
      `/api/v1/ai/resources/${encodeURIComponent(kind)}/${encodeURIComponent(namespace)}/${encodeURIComponent(name)}/stream`
        + `?context=${encodeURIComponent(cluster || '')}`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({
          provider_id: providerId, question,
          scope: scope || undefined,
          history: history?.length ? history : undefined,
          retrieval,
        }),
        signal,
      },
    )
    await consumeAnalyzeStream(resp, onDelta, onEvidence, onUsage, onTruncated)
  },

  /**
   * 就**一个 Pod** 提问 —— 证据由**后端**读集群组装（Pod 判定 / 每个容器的
   * state·reason·重启次数·started_at / conditions / 这个 Pod 的事件原文）。
   *
   * body 里**只**发 `provider_id` / `question` / `scope` / `history`：后端把
   * `log_lines` / `context` / `target_kind` 一个字节都不进提示词 —— 客户端
   * 伪造的文本不能冒充集群事实，「读不到就说读不到」才成立。
   *
   * 与 `/ai/nodes/{name}`、`/ai/resources/{kind}/{ns}/{name}` 同一条纪律，
   * 差别只是这条路是**流式**的（Pod 事件原文 + 容器事实的分析经常跑过
   * 后端的硬超时，整包 JSON 意味着超时即全丢）。
   */
  analyzePodStream: async (
    cluster: string | null, namespace: string, name: string,
    providerId: number, question: string, scope: string,
    onDelta: (text: string) => void,
    signal?: AbortSignal,
    onEvidence?: (info: AnalyzeEvidence) => void,
    history?: AIHistoryTurn[],
    onUsage?: (usage: StreamUsage) => void,
    onTruncated?: () => void,
    retrieval?: AIRetrievalIn,
  ): Promise<void> => {
    const resp = await fetch(
      `/api/v1/ai/pods/${encodeURIComponent(namespace)}/${encodeURIComponent(name)}/stream`
        + `?context=${encodeURIComponent(cluster || '')}`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({
          provider_id: providerId, question,
          scope: scope || undefined,
          history: history?.length ? history : undefined,
          // Pod 事实答不了「它为什么重启」—— 那要日志本身。
          retrieval,
        }),
        signal,
      },
    )
    await consumeAnalyzeStream(resp, onDelta, onEvidence, onUsage, onTruncated)
  },

  analyzeStream: async (
    cluster: string | null, namespace: string, name: string,
    providerId: number, logLines: string[], question: string, scope: string,
    onDelta: (text: string) => void,
    signal?: AbortSignal,
    context?: string,
    contextIsUserSupplied = false,
    // 服务端在流开始前告诉读者：遮蔽了几处、哪几行变了（索引 → 遮蔽后的
    // 文本）。行号是引用角标的坐标系，而模型引用的是**遮蔽后**的那一行 ——
    // 不发回来的话，带凭据的日志行永远得不到角标，而那恰好是生产环境里
    // 最需要定位的行。
    onEvidence?: (info: AnalyzeEvidence) => void,
    /**
     * 证据的归属：空 = 一个 Pod，工作负载类型 = 该工作负载的多个 Pod 的行
     * （聚合日志）。与 `analyze` 的最后一个参数同一含义 —— 不传的话后端
     * prompt 头会写成 `# Pod:`。
     */
    targetKind?: string,
    evidenceWindow?: string,
    history?: AIHistoryTurn[],
    /** 流结束前的 `usage` 帧；provider 不报就不发（整帧缺席）。 */
    onUsage?: (usage: StreamUsage) => void,
    /** `truncated` 帧：答案在 max_tokens 处被截断。 */
    onTruncated?: () => void,
    /**
     * 这些行是读者逐行选中的 / 特意粘贴的 —— 后端不按尾部窗口裁。
     * 不传 = 行为与从前逐字不变。
     */
    explicitSelection?: boolean,
    /**
     * 服务端取证：让**后端**自己去集群取日志证据。
     *
     * 条件由读者给，执行由服务端做，模型不参与决定检索什么。不传 = 行为
     * 与以前逐字不变。
     */
    retrieval?: AIRetrievalIn,
  ): Promise<void> => {
    const resp = await fetch(
      `/api/v1/ai/analyze/${encodeURIComponent(namespace)}/${encodeURIComponent(name)}/stream`
        + `?context=${encodeURIComponent(cluster || '')}`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({
          provider_id: providerId, question,
          log_lines: logLines,
          scope: scope || undefined,
          context: context || undefined,
          context_is_user_supplied: contextIsUserSupplied,
          target_kind: targetKind || undefined,
          evidence_window: evidenceWindow || undefined,
          history: history?.length ? history : undefined,
          retrieval: retrieval || undefined,
          explicit_selection: explicitSelection || undefined,
        }),
        signal,
      },
    )
    await consumeAnalyzeStream(resp, onDelta, onEvidence, onUsage, onTruncated)
  },

  /**
   * 粘贴片段（不属于任何 Pod）的流式分析。协议与 `analyzeStream` 一致，
   * 只是路径不同 —— 片段没有 namespace/name。
   */
  analyzeSnippetStream: async (
    providerId: number, logLines: string[], question: string, scope: string,
    onDelta: (text: string) => void,
    signal?: AbortSignal,
    context?: string,
    contextIsUserSupplied = false,
    onEvidence?: (info: AnalyzeEvidence) => void,
    history?: AIHistoryTurn[],
    onUsage?: (usage: StreamUsage) => void,
    onTruncated?: () => void,
    /** 粘贴的是读者特意选出的一段 —— 后端不按尾部窗口裁。 */
    explicitSelection?: boolean,
    /** 服务端取证：让后端自己去集群取日志证据（命名空间由读者给）。 */
    retrieval?: AIRetrievalIn,
  ): Promise<void> => {
    const resp = await fetch('/api/v1/ai/analyze-snippet/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({
        provider_id: providerId, question,
        log_lines: logLines,
        scope: scope || undefined,
        context: context || undefined,
        context_is_user_supplied: contextIsUserSupplied,
        history: history?.length ? history : undefined,
        explicit_selection: explicitSelection || undefined,
        // 粘贴的片段来自工单 / 聊天记录 —— 读者常想拿集群里现在的日志对照。
        retrieval,
      }),
      signal,
    })
    await consumeAnalyzeStream(resp, onDelta, onEvidence, onUsage, onTruncated)
  },
}

/**
 * `evidence` 帧：服务端在流开始前说清它把证据改成了什么样。
 *
 * 遮蔽 / 降噪 / 预算三件事各有一个读者可以当场核对的数，而 `maskedLines`
 * 与 `collapsed` 是引用角标的坐标系（模型引用的是**改过之后**的那一行）。
 */
export interface AnalyzeEvidence {
  redactedCount: number
  maskedLines: Record<string, string>
  denoisedCount: number
  collapsed: [number, number][]
  budgetDropped: number
  /** 发出的行里有被字符预算单行截断的（` …[truncated]`）—— 见后端 `_line_truncated`。 */
  lineTruncated?: boolean
  /**
   * 服务端取证的覆盖事实（与给模型那份 prompt 里的头同一组事实）。
   *
   * 此前它们只写进了模型看到的 prompt：模型知道证据不全，读者却不知道。
   * 可选字段：没开取证、或旧后端不发时为空 —— 保持既有 fixture 兼容。
   */
  retrievalUnreadablePods?: string[]
  retrievalSkippedPods?: string[]
  retrievalScanDropped?: number
  retrievalBudgetDropped?: number
  /**
   * 最终进了 prompt 的那段取证行（已遮蔽、降噪、按预算裁剪）—— 与给模型的
   * `## Retrieved logs` 逐行对应。
   *
   * 读者要能核对模型到底看到了哪几行；模型逐字引用的取证行也要能匹配到
   * 引用角标（角标认的是发出去的那一行）。可选：旧后端不发时为空数组。
   */
  retrievalLines?: string[]
  /** 这次取证按什么条件、在哪个范围读的 —— 证据列表上方的来源说明。 */
  retrievalQuery?: string
  retrievalNamespace?: string
  retrievalSince?: string
  retrievalUntil?: string
  retrievalPodsRead?: number
  retrievalPodsTotal?: number
}

/**
 * `usage` 帧：这一次调用用了多少 token。
 *
 * **`null` = provider 没报，绝不是 0。** 一个 0 是关于这次调用的一个断言，
 * 而我们没有依据。provider 完全不报时后端**整帧不发**，所以没收到这一帧
 * 的界面就是「不知道」，不是「0」。
 */
export interface StreamUsage {
  inputTokens: number | null
  outputTokens: number | null
}

/**
 * 传输层的空闲上限：两次读之间一个字节都不来才算超时（连接死了）。
 *
 * 任何字节都重置计时，包括 sse-starlette 每 15s 的 keepalive ping —— 所以
 * 这条只在连接真的停住时才会响。
 */
const STREAM_IDLE_MS = 90_000

/**
 * 产出层的上限：两次**真帧**之间允许沉默多久。
 *
 * 与 `STREAM_IDLE_MS` 是两件事：ping 能重置传输看门狗，**不能**重置这一只。
 * 模型卡住、代理却在转发 ping 时，旧的纯字节看门狗永远不会响，而
 * `evidence` 帧之后 AIPanel 的 90s 总时限又已经撤掉 —— 读者只能看着
 * 「正在分析…」无限转圈。这里补上独立的兜底。
 *
 * 90s 与 AIPanel 的 `ASK_TIMEOUT_MS` 同档：这是浏览器侧既有的等待预算
 * （`settings.ai_llm_timeout_seconds` 的注释也写明后端要在浏览器 90s 放弃
 * 之前先返回）。默认 45s 读超时下，真卡住时后端会先发 `error` 帧；这条只在
 * 后端没注意到时（代理转发着 keepalive、provider 不断吐空块、或运维把后端
 * 超时调过了 90s）才响。沉默超过 90s 报「模型停止返回数据」本来就是实话。
 *
 * 推理型模型推理期间后端会发空文本的 `delta` 帧当进展信号（见
 * `litellm_provider.stream_analyze`），所以健康的长时间思考不会被它掐。
 */
const STREAM_PROGRESS_MS = 90_000

/**
 * 消费分析流的 SSE 帧。三条流式路（`analyzeStream` / `analyzeSnippetStream` /
 * `analyzePodStream`）共用。
 *
 * 抽出来因为这几件事只该有一份：`done` 终止帧的检查（缺 done = 被代理干净
 * 掐断）、`evidence` 帧的坐标字段（遮蔽 / 降噪 / 预算），与 `usage` 帧的
 * 「null = 没读到」纪律。
 */
async function consumeAnalyzeStream(
  resp: Response,
  onDelta: (text: string) => void,
  onEvidence?: (info: AnalyzeEvidence) => void,
  onUsage?: (usage: StreamUsage) => void,
  onTruncated?: () => void,
): Promise<void> {
  if (!resp.ok) {
    if (resp.status === 401) {
      const { useAuthStore } = await import('@/stores/auth')
      useAuthStore().requireLogin()
    }
    const body = await resp.json().catch(() => null)
    // 抛成 axios 的形状，readApiError 才读得出权限名与人话。
    throw Object.assign(new Error(`HTTP ${resp.status}`), {
      response: { status: resp.status, data: body },
    })
  }
  // `done` 是后端在 delta 循环收尾处发的终止帧：「结束了但没有 done」= 中间
  // 的代理把流干净地掐断了 —— 答案可能写了一半，而客户端看到的和正常结束
  // 一模一样（08-P2-1）。
  let sawDone = false
  for await (const frame of readSSE(resp, {
    idleMs: STREAM_IDLE_MS,
    progressMs: STREAM_PROGRESS_MS,
  })) {
    if (frame.event === 'delta') {
      const { text } = JSON.parse(frame.data) as { text: string }
      if (text) onDelta(text)
    } else if (frame.event === 'evidence') {
      const info = JSON.parse(frame.data) as {
        redacted_count?: number
        masked_lines?: Record<string, string>
        denoised_count?: number
        collapsed?: [number, number][]
        budget_dropped?: number
        line_truncated?: boolean
        retrieval_unreadable_pods?: string[]
        retrieval_skipped_pods?: string[]
        retrieval_scan_dropped?: number
        retrieval_budget_dropped?: number
        retrieval_lines?: string[]
        retrieval_query?: string
        retrieval_namespace?: string
        retrieval_since?: string
        retrieval_until?: string
        retrieval_pods_read?: number
        retrieval_pods_total?: number
      }
      onEvidence?.({
        redactedCount: info.redacted_count ?? 0,
        maskedLines: info.masked_lines ?? {},
        denoisedCount: info.denoised_count ?? 0,
        collapsed: info.collapsed ?? [],
        budgetDropped: info.budget_dropped ?? 0,
        lineTruncated: info.line_truncated ?? false,
        retrievalUnreadablePods: info.retrieval_unreadable_pods ?? [],
        retrievalSkippedPods: info.retrieval_skipped_pods ?? [],
        retrievalScanDropped: info.retrieval_scan_dropped ?? 0,
        retrievalBudgetDropped: info.retrieval_budget_dropped ?? 0,
        retrievalLines: info.retrieval_lines ?? [],
        retrievalQuery: info.retrieval_query ?? '',
        retrievalNamespace: info.retrieval_namespace ?? '',
        retrievalSince: info.retrieval_since ?? '',
        retrievalUntil: info.retrieval_until ?? '',
        retrievalPodsRead: info.retrieval_pods_read ?? 0,
        retrievalPodsTotal: info.retrieval_pods_total ?? 0,
      })
    } else if (frame.event === 'usage') {
      // `null` 原样传上去：provider 没报就是没读到，不是 0。整帧缺席同样
      // 是「不知道」—— 这个回调根本不会被调用。
      const info = JSON.parse(frame.data) as {
        input_tokens?: number | null
        output_tokens?: number | null
      }
      onUsage?.({
        inputTokens: typeof info.input_tokens === 'number' ? info.input_tokens : null,
        outputTokens: typeof info.output_tokens === 'number' ? info.output_tokens : null,
      })
    } else if (frame.event === 'truncated') {
      // provider 报告 finish_reason=length：答案在 max_tokens 处被截断。
      // 不是故障，但必须让读者知道下面这段不是完整结论。
      onTruncated?.()
    } else if (frame.event === 'error') {
      const { detail } = JSON.parse(frame.data) as { detail: string }
      throw new Error(detail)
    } else if (frame.event === 'done') {
      sawDone = true
    }
  }
  if (!sawDone) throw new TruncatedStreamError()
}
