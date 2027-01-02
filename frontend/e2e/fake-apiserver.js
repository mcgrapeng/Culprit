/**
 * A stand-in kube-apiserver: a real HTTP server on a real socket speaking real
 * Kubernetes JSON, which the real `kubernetes` Python SDK talks to over real TCP.
 *
 * Not a `page.route()` mock. That distinction is the whole point: mocked
 * fixtures answer whatever they are asked for, which is exactly why the
 * `?context=` / `?cluster=` mismatch survived since the initial commit — with a
 * mock, asking for the wrong cluster still returns plausible data. Here each
 * server serves ONE context and stamps its own short name into every object it
 * returns, so selecting the wrong cluster is impossible to miss.
 *
 *   node fake-apiserver.js <short-name> <port>
 *
 * Routes are matched on path shape so it survives SDK version drift. Anything
 * else returns a real Kubernetes 404 Status, so the client sees an error rather
 * than silently succeeding.
 *
 * Note on required fields: the SDK's pydantic models reject `None` for several
 * string/list fields. `spec.containers`, `containerStatuses.imageID` and
 * `containerID` must be present or the response 500s during deserialisation —
 * see `tests/unit/infrastructure/test_log_decode.py` for the sibling lesson.
 */
import http from 'node:http'

const shortName = process.argv[2] ?? 'unnamed'
const port = Number(process.argv[3] ?? 0)

if (!shortName || !port) {
  console.error('usage: node fake-apiserver.js <short-name> <port>')
  process.exit(2)
}

const PRIMARY_NS = `${shortName}-ns`
const SHARED_NS = 'shared-ns'
const NODE_NAME = `${shortName}-node`

function pod(namespace, name, phase = 'Running', opts = {}) {
  const {
    ready = true,
    restartCount = 3,
    state = 'running',
    reason = null,
  } = opts
  const containerState = state === 'waiting'
    ? { waiting: { reason: reason || 'CrashLoopBackOff' } }
    : state === 'terminated'
      ? { terminated: { reason: reason || 'Error', exitCode: 1 } }
      : { running: { startedAt: '2026-01-01T00:00:00Z' } }
  return {
    apiVersion: 'v1',
    kind: 'Pod',
    metadata: {
      name,
      namespace,
      uid: `uid-${name}`,
      resourceVersion: '1',
      creationTimestamp: '2026-01-01T00:00:00Z',
      labels: { app: name },
    },
    spec: {
      nodeName: NODE_NAME,
      // Required by V1PodSpec — the SDK rejects a null here.
      containers: [{ name: 'app', image: 'img:1' }],
      restartPolicy: 'Always',
    },
    status: {
      phase,
      podIP: '10.1.2.3',
      startTime: '2026-01-01T00:00:00Z',
      containerStatuses: [
        {
          name: 'app',
          ready,
          restartCount,
          image: 'img:1',
          // Also required — V1ContainerStatus rejects null strings.
          imageID: 'docker://img1',
          containerID: 'containerd://abc',
          state: containerState,
        },
      ],
    },
  }
}

const PODS = [
  pod(PRIMARY_NS, `${shortName}-pod-a`),
  pod(SHARED_NS, `${shortName}-pod-b`),
  // 判定三档各留一个样本：功能走查（functional-live.spec.ts）要能断言
  // 「坏了」「需要人看一眼」「正常」三个筛选各自命中多少行。
  pod(PRIMARY_NS, `${shortName}-broken-pod`, 'Running', { ready: false, state: 'waiting', reason: 'CrashLoopBackOff' }),
  pod(PRIMARY_NS, `${shortName}-notready-pod`, 'Running', { ready: false, state: 'running' }),
  pod(SHARED_NS, `${shortName}-noisy-pod`, 'Running', { restartCount: 500 }),
]

/**
 * 事件样本：功能走查要验「告警筛选计数 = 真值」「reason 芯片有解释」
 * 「消息句式解释在弹层里」「长消息能展开」。
 */
function event(name, reason, message, type, count = 1, involved = `${shortName}-notready-pod`) {
  return {
    apiVersion: 'v1',
    kind: 'Event',
    metadata: {
      name,
      namespace: PRIMARY_NS,
      uid: `uid-${name}`,
      resourceVersion: '1',
      creationTimestamp: '2026-01-01T00:00:00Z',
    },
    involvedObject: {
      kind: 'Pod',
      name: involved,
      namespace: PRIMARY_NS,
      uid: `uid-${involved}`,
      apiVersion: 'v1',
      resourceVersion: '1',
      fieldPath: 'spec.containers{app}',
    },
    reason,
    message,
    type,
    count,
    firstTimestamp: '2026-01-01T00:00:00Z',
    lastTimestamp: '2026-01-01T00:05:00Z',
    source: { component: 'kubelet', host: NODE_NAME },
  }
}

const EVENTS = [
  event(
    `${shortName}-event-unhealthy`,
    'Unhealthy',
    'Readiness probe failed: HTTP probe failed with statuscode: 503',
    'Warning',
    13,
  ),
  event(
    `${shortName}-event-pull-secret`,
    'FailedToRetrieveImagePullSecret',
    'Unable to retrieve some image pull secrets (harbor-example); attempting to pull the image may not succeed.',
    'Warning',
    4,
    `${shortName}-broken-pod`,
  ),
  // 长消息：窄屏下会撑破三行截断，于是「展开」按钮出现。
  event(
    `${shortName}-event-long`,
    'Pulled',
    'Container image "harbor.example.internal/team/eval-alert-monitor:basic-20260910-1@sha256:abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789" already present on machine. The registry mirror was refreshed 4 minutes ago and the manifest digest for this tag has not changed since, so the pull was resolved from the local content store instead of the remote registry. No admission controller rejected the image and no signature verification error was reported for this reference. The kubelet kept the previous container rootfs in place while the new image was staged, so the restart counter did not increment during the pull and the readiness probe continued to succeed against the old process until the new entrypoint completed its own initialisation and began serving traffic on the configured port.',
    'Normal',
    2,
    `${shortName}-pod-a`,
  ),
  // 正常事件：「正常 Normal」筛选的计数真值靠它（没有它，筛选是空集）。
  event(
    `${shortName}-event-normal`,
    'Scheduled',
    'Successfully assigned pod to node',
    'Normal',
    1,
    `${shortName}-pod-a`,
  ),
]

function list(kind, items) {
  return { apiVersion: 'v1', kind, metadata: { resourceVersion: '1' }, items }
}

// 日志行的固定时间戳与内容池。
//
// **为什么每一行都要带固定时间戳。** 真实 apiserver 在 `timestamps=True`
// 时给每行加 RFC3339 戳，后端靠它区分「这一行」和「那一行」—— 它的流式
// 去重键是 `hash((ts, container, line))`。没有戳时后端回退到「现在」，于是
// 同一段内容每轮都算新行，**去重形同虚设**，面板无限增长。
//
// 那个增长不是「更真实的实时流」，而是一个 bug 的症状：读者看到的是同一
// 几行反复堆叠，而「相邻两行内容相同」那条断言本来就是为了抓它。
//
// 固定戳 + 固定内容 = 同一行，于是轮询之间不会重复。想测「新的内容进来」
// 是另一件事，不需要靠「每轮重发同样的几行」来模拟。
/**
 * 日志正文。
 *
 * **三类行，各有各的前提。**
 *
 * 1. **开头几行内容各不相同** —— 面板第一行是一条普通行（有真正能搜的词）。
 * 2. **一段 5 行内容字面相同、时间戳不同** —— 这是折叠组的前提：折叠规则把
 *    连续 ≥3 行**签名相同**的行并成一组，而签名只取内容（不含时间戳）。
 *    所以同一组里的内容必须字面相同，而时间戳必须不同 —— 不然后端的去重
 *    会把它们吃掉，折叠组就永远只有一行。
 * 3. **其余各行内容都不同** —— 让面板有足够高度可滚。
 *
 * **所有行的时间戳都固定。** 真实 apiserver 在 `timestamps=True` 时给每行加
 * RFC3339 戳，后端靠它区分「这一行」和「那一行」—— 它的流式去重键是
 * `hash((ts, container, line))`。没有戳时后端回退到「现在」，于是同一段内容
 * 每轮都算新行，**去重形同虚设**，面板无限增长。
 *
 * 那个增长不是「更真实的实时流」，而是一个 bug 的症状：读者看到的是同一
 * 几行反复堆叠，而「相邻两行内容相同」那条断言本来就是为了抓它。
 */

// 一屏约 30 行，而「按 j 往下走一行」需要日志**比一屏高**才滚得动。
// 所以这里给足一屏多的量 —— 不是 3 行，是 120 行。
const LOG_LINES_PER_RESPONSE = 120

// 折叠组的那一段：5 行同样的内容，各自不同的时间戳。
const REPEAT_BODY = 'INFO healthcheck ok'
const REPEAT_COUNT = 5

// 其余各行的内容池。带 ANSI 的两行让「着色渲染」有真东西可测；
// 「serving on :8080」这类带词的行让搜索有真东西可命中。
const UNIQUE_BODIES = [
  '\u001b[31mERROR\u001b[0m upstream unreachable',
  '\u001b[33mWARN\u001b[0m slow response 1200ms',
  'INFO serving on :8080',
  'INFO request completed status=200',
  'INFO connected to database',
  '\u001b[31mERROR\u001b[0m connection refused',
  'INFO retrying in 1s',
  'INFO cache warmed',
]

/** 第 i 行的时间戳：每一行都不同，且跨轮次不变。 */
function logTimestamp(i) {
  const mm = String(Math.floor(i / 60)).padStart(2, '0')
  const ss = String(i % 60).padStart(2, '0')
  return `2026-01-01T00:${mm}:${ss}.000Z`
}

function logBody() {
  const out = []
  for (let i = 0; i < LOG_LINES_PER_RESPONSE; i++) {
    let body
    if (i < 4) {
      // 开头几行各不相同。
      body = UNIQUE_BODIES[i]
    } else if (i < 4 + REPEAT_COUNT) {
      // 折叠组：内容相同、时间戳不同。
      body = REPEAT_BODY
    } else {
      const k = i - 4 - REPEAT_COUNT
      const base = UNIQUE_BODIES[k % UNIQUE_BODIES.length]
      // 同一个池子里的内容会重复出现，于是加个序号把它们区分开 ——
      // 否则整段里到处是「看起来一样」的行，搜索结果会全是噪声。
      const n = Math.floor(k / UNIQUE_BODIES.length)
      body = n > 0 ? `${base} #${n}` : base
    }
    out.push(`${logTimestamp(i)} ${body}`)
  }
  return out.join('\n') + '\n'
}

const ROUTES = [
  {
    // 资源用量（metrics.k8s.io）—— **必须排在最前面**。
    //
    // metrics.k8s.io 是 CustomObjects：路径是
    // `/apis/metrics.k8s.io/v1beta1/nodes`（与 core 的 `/api/v1/nodes`
    // 同样以 `/nodes` 结尾）。路由表用 `find` 取**第一个**匹配的，而
    // core 的节点路由是 `p.endsWith('/nodes')` —— 放在后面，metrics 的
    // 节点用量会被 core 的节点列表吃掉，返回一个没有 `usage` 的 NodeList，
    // 后端于是说「这个节点没有上报用量」而不是「读到了 1.2 核」。
    //
    // 所以这里用精确前缀匹配 `/apis/metrics.k8s.io/`，并排在表首。
    match: (p) => p.startsWith('/apis/metrics.k8s.io/'),
    send: (res, p) => {
      if (p.endsWith('/nodes')) {
        return send(res, 200, {
          apiVersion: 'metrics.k8s.io/v1beta1',
          kind: 'NodeMetricsList',
          metadata: { resourceVersion: '1' },
          items: [{
            metadata: { name: NODE_NAME },
            timestamp: '2026-01-01T00:00:00Z',
            window: '30s',
            // 1.2 核 / 2.5 GiB —— 与节点的 allocatable（3800m / 7Gi）比出
            // 一个能看出百分比的量。
            usage: { cpu: '1200000000n', memory: '2684354560' },
          }],
        })
      }
      // Pod 用量：namespaced（`/namespaces/<ns>/pods`）与集群级（`/pods`）
      // 两条路径，后端按有没有命名空间选。
      if (p.endsWith('/pods')) {
        const items = PODS.map((pod, i) => ({
          metadata: { name: pod.metadata.name, namespace: pod.metadata.namespace },
          spec: { nodeName: pod.spec.nodeName },
          timestamp: '2026-01-01T00:00:00Z',
          window: '30s',
          containers: [{
            name: 'app',
            usage: { cpu: `${(i + 1) * 100000000}n`, memory: `${(i + 1) * 128 * 1024 * 1024}` },
          }],
        }))
        return send(res, 200, {
          apiVersion: 'metrics.k8s.io/v1beta1',
          kind: 'PodMetricsList',
          metadata: { resourceVersion: '1' },
          items,
        })
      }
      return send(res, 404, {
        kind: 'Status', apiVersion: 'v1', status: 'Failure',
        message: `no such path ${p}`, reason: 'NotFound', code: 404,
      })
    },
  },
  {
    // 带 ANSI 的多行日志：严重度词在 ANSI 之后（后端的 level 正则允许
    // ANSI 前缀），于是「着色」「只看错误」「去重」「下载」这些功能点
    // 在 CI 里也有真东西可测。
    //
    // 每行带 RFC3339 时间戳（真实 apiserver 在 timestamps=True 时就是
    // 这样），后端靠它去重 —— 见上面 LOG_LINES 的注释。
    //
    // 行的**数量**给足一屏多：面板一屏约 30 行，「按 j 往下走一行」要
    // 日志比视口高才滚得动 —— 内容只有半屏时 scrollTop 恒为 0，于是那条
    // 断言测的其实是「这个 Pod 的日志不够滚」。
    match: (p) => p.endsWith('/log'),
    send: (res) => send(res, 200, logBody(), 'text/plain'),
  },
  {
    match: (p) => p.endsWith('/namespaces'),
    send: (res) => send(res, 200, list('NamespaceList', [PRIMARY_NS, SHARED_NS].map((name) => ({
      apiVersion: 'v1',
      kind: 'Namespace',
      metadata: { name, uid: `uid-${name}`, creationTimestamp: '2026-01-01T00:00:00Z' },
      status: { phase: 'Active' },
    })))),
  },
  { match: (p) => p.endsWith('/pods'), send: (res) => send(res, 200, list('PodList', PODS)) },
  {
    // 单个 Pod：/api/v1/namespaces/<ns>/pods/<name>。
    // 详情页、Pod 日志都走这条路径 —— 没有它，详情页一律 404。
    match: (p) => /\/pods\/[^/]+$/.test(p),
    send: (res, p) => {
      const name = decodeURIComponent(String(p).split('/').pop() || '')
      const found = PODS.find((pod) => pod.metadata.name === name)
      if (!found) return send(res, 404, JSON.stringify({ kind: 'Status', status: 'Failure', code: 404, message: 'pods "' + name + '" not found' }), 'application/json')
      return send(res, 200, JSON.stringify(found), 'application/json')
    },
  },
  {
    match: (p) => p.endsWith('/nodes'),
    send: (res) => send(res, 200, list('NodeList', [{
      apiVersion: 'v1',
      kind: 'Node',
      metadata: { name: NODE_NAME, uid: `uid-${NODE_NAME}`, creationTimestamp: '2026-01-01T00:00:00Z' },
      status: {
        conditions: [{ type: 'Ready', status: 'True' }],
        capacity: { cpu: '4', memory: '8Gi', pods: '110' },
        allocatable: { cpu: '3800m', memory: '7Gi', pods: '110' },
      },
    }])),
  },
  { match: (p) => p.endsWith('/events'), send: (res) => send(res, 200, list('EventList', EVENTS)) },
  {
    // 工作负载（Deployment）—— 聚合日志页要它。
    //
    // 聚合那条路是「按 selector 找 Pod」：`list_workloads` 拿到 Deployment
    // 的 selector，再拿 selector 去列 Pod。没有这条路由，聚合端点会
    // 404（`apps/v1` 组整个不存在），于是聚合页在 e2e 里根本走不到
    // 「按查询筛」那一步。
    //
    // selector 与 `pod()` 贴的标签一致（`app: <pod 名>`），所以这个
    // Deployment 选中的是 PRIMARY_NS 里那个 pod。
    match: (p) => p.endsWith('/deployments'),
    send: (res) => send(res, 200, list('DeploymentList', [{
      apiVersion: 'apps/v1',
      kind: 'Deployment',
      metadata: {
        name: `${shortName}-app`,
        namespace: PRIMARY_NS,
        uid: `uid-${shortName}-app`,
        resourceVersion: '1',
        creationTimestamp: '2026-01-01T00:00:00Z',
        labels: { app: `${shortName}-app` },
      },
      spec: {
        replicas: 1,
        selector: { matchLabels: { app: `${shortName}-pod-a` } },
        template: {
          metadata: { labels: { app: `${shortName}-pod-a` } },
          spec: { containers: [{ name: 'app', image: 'app:1' }] },
        },
      },
      status: { replicas: 1, readyReplicas: 1, availableReplicas: 1 },
    }])),
  },
]

function send(res, code, payload, contentType = 'application/json') {
  const body = typeof payload === 'string' ? payload : JSON.stringify(payload)
  res.writeHead(code, {
    'Content-Type': contentType,
    'Content-Length': Buffer.byteLength(body),
  })
  res.end(body)
}

const server = http.createServer((req, res) => {
  const path = (req.url ?? '').split('?')[0]
  const route = ROUTES.find((r) => r.match(path))
  // path 也传给 send：单个 Pod 的路由要从路径里取 Pod 名。
  if (route) return route.send(res, path)
  // A real Kubernetes 404, so an unmapped path surfaces as an error rather
  // than an empty success.
  send(res, 404, {
    kind: 'Status',
    apiVersion: 'v1',
    status: 'Failure',
    message: `${shortName}: no such path ${req.url}`,
    reason: 'NotFound',
    code: 404,
  })
})

server.listen(port, '127.0.0.1', () => {
  console.log(`fake apiserver '${shortName}' on 127.0.0.1:${port}`)
})
