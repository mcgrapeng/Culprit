import type { Page } from '@playwright/test'
import { expect } from '@playwright/test'

/**
 * Install `page.route()` intercepts for every `/api/v1/*` endpoint.
 *
 * Tests should call this in `beforeEach` to avoid leaking mocks between
 * runs. The intercepts return canned data — the goal is to exercise the UI
 * navigation/filter paths end-to-end, not to validate the backend.
 *
 * Stream (SSE) endpoints deliberately return a 200 with an empty event stream;
 * the UI shows the empty state without crashing.
 *
 * Route specificity matters: Playwright uses the LATEST registered match.
 * We therefore register the more specific paths (`/pods/{ns}/{name}`,
 * `/pods/stats`) AFTER the broad wildcard (`/pods`) so the concrete handler
 * wins.
 */
export async function installApiMocks(page: Page) {
  // ── Auth ─────────────────────────────────────────────────────────────────
  // T7 plugin contract: status returns the active provider's form fields +
  // a `client_session` flag (true = this browser already holds a dev cookie).
  // Default shape: token plugin described but no auth required (gate stays
  // open), so the dashboard renders without bouncing to /login.
  await page.route('**/api/v1/auth/status', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        configured: false,
        provider: {
          id: 'token',
          label: '访问令牌',
          fields: [{ name: 'token', label: '访问令牌', type: 'password', required: true }],
        },
        auth_required: false,
        open_mode: true,
        client_session: true,
        session: { username: 'dev' },
      }),
    }),
  )

  // ── Cluster + namespaces ─────────────────────────────────────────────────
  await page.route((url) => new URL(url).pathname === '/api/v1/clusters', (route) =>
    route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify([
        { name: 'demo-cluster', cluster: 'demo', user: 'admin',
          namespace: 'default', is_current: true },
      ]),
    }),
  )
  await page.route((url) => new URL(url).pathname === '/api/v1/clusters/current', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ name: 'demo-cluster' }) }),
  )
  await page.route((url) => new URL(url).pathname === '/api/v1/namespaces', (route) =>
    route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify([
        { name: 'default', status: 'Active', labels: {}, age: null },
        { name: 'kube-system', status: 'Active', labels: {}, age: null },
        { name: 'monitoring', status: 'Active', labels: {}, age: null },
      ]),
    }),
  )

  // ── Pods LIST (exact: /api/v1/pods, not /pods/stats or /pods/{ns}/{name}) ──
  // The frontend sends to /api/v1/pods for listing. We pin this to the exact
  // path so it doesn't shadow /pods/stats or /pods/{ns}/{name}.
  //
  // **`scope_total` 与 `facets` 不是可选的。** 后端把这两个字段加进契约
  // （`PodListOut`）之后，`PodListView` 的副标题直接读
  // `data.scope_total.toLocaleString()` —— 少一个字段就是一次渲染崩溃，
  // 而整个 Pods 页（连同它的行）就没了。
  //
  // 这里的数字按后端的 `_facets` 口径：两个 Pod 都健康（重启 3 次 < 提的
  // 门槛 10），所以 `ok: 2`、其余 0、attention 0。
  await page.route(/\/api\/v1\/pods(\?.*)?$/, (route) =>
    route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({
        total: 2,
        scope_total: 2,
        facets: {
          status: { all: 2, error: 0, warning: 0, ok: 2 },
          attention: 0,
        },
        items: [
          { name: 'webapp-001', namespace: 'default', node: 'node-a',
            pod_ip: '10.0.0.1', phase: 'Running', reason: null, message: null,
            restart_count: 0, age: '5d', created_at: null, labels: { app: 'web' },
            containers: [{ name: 'web', image: 'nginx:1.27', ready: true, state: 'running',
                           restart_count: 0, reason: null, message: null, started_at: null }],
            owner_kind: 'ReplicaSet', owner_name: 'webapp-001-abc' },
          { name: 'cache-001', namespace: 'default', node: 'node-b',
            pod_ip: '10.0.0.2', phase: 'Running', reason: null, message: null,
            restart_count: 3, age: '12d', created_at: null, labels: { app: 'cache' },
            containers: [{ name: 'redis', image: 'redis:7', ready: true, state: 'running',
                           restart_count: 3, reason: null, message: null, started_at: null }],
            owner_kind: 'StatefulSet', owner_name: 'cache' },
        ],
      }),
    }),
  )

  // ── Dashboard stats ──────────────────────────────────────────────────────
  await page.route((url) => {
    const u = new URL(url)
    return u.pathname === '/api/v1/pods/stats'
  }, (route) =>
    route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({
        total_pods: 287, running: 258, pending: 17, failed: 0, succeeded: 12,
        warning_events: 25, nodes_total: 3, nodes_ready: 3, namespaces_count: 44,
        restart_top: [
          { pod: 'monitoring/tempo-distributed-query-658f6bc8b9-5jdr6', restarts: 21302 },
          { pod: 'monitoring/tempo-distributed-query-658f6bc8b9-fp78w', restarts: 21320 },
          { pod: 'monitoring/loki-write-0', restarts: 21320 },
        ],
      }),
    }),
  )

  // ── AI cluster context ────────────────────────────────────────────────────
  // The snapshot an AI question is grounded in is assembled by the BACKEND
  // now (`/ai/context`), from the same verdict service the dashboard reads.
  // It used to be assembled by the browser out of `/pods/stats` — which put
  // the permission check off this path entirely and gave the model raw
  // `phase` counts while the reader saw verdict buckets.
  await page.route((url) => {
    const u = new URL(url)
    return u.pathname === '/api/v1/ai/context'
  }, (route) =>
    route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({
        cluster: 'demo-cluster', namespace: 'default', view: 'dashboard',
        total_pods: 287, running: 258, pending: 17, failed: 0, succeeded: 12,
        error_pods: 3, warning_pods: 9,
        warning_events: 25, nodes_total: 3, nodes_ready: 3,
        pods: ['monitoring/loki-write-0 restarts=21320 (restarts)'],
        unavailable: [],
        prompt: [
          '# Cluster: demo-cluster',
          '# Namespace: default',
          '# View: dashboard',
          '',
          '## Pod phases',
          'total=287 running=258 pending=17 failed=0 succeeded=12',
          '',
          '## Pod health (verdict buckets)',
          'broken=3 needs_attention=9 ok=275',
          '',
          '## Nodes',
          'ready=3/3',
          '',
          '## Warning events',
          '25',
        ].join('\n'),
      }),
    }),
  )

  // ── Node list ───────────────────────────────────────────────────────────
  // The verdict fields are the BACKEND's (slice 3): the node page reads them
  // instead of computing its own. The fixture carries the same shape the API
  // returns.
  await page.route((url) => {
    const u = new URL(url)
    return u.pathname === '/api/v1/nodes'
  }, (route) =>
    route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify([
        {
          name: 'node-a', status: 'Ready', roles: ['worker'],
          os_image: 'Ubuntu 22.04', kubelet_version: 'v1.29.9', age: '10d',
          cpu_capacity: '4', memory_capacity: '8Gi',
          cpu_allocatable: '3800m', memory_allocatable: '7Gi',
          pod_count: 12, allocatable_pods: 110,
          not_ready_reason: null, not_ready_message: null,
          memory_pressure: null, disk_pressure: null, pid_pressure: null,
          network_unavailable: null, not_ready_pod_count: 0,
          verdict_tone: 'success', verdict_issue: null,
          verdict_unknown_dimensions: ['memory_pressure', 'disk_pressure', 'pid_pressure'],
          cpu_headroom_pct: 5, memory_headroom_pct: 12, pod_capacity_pct: 11,
        },
        {
          name: 'node-b', status: 'NotReady', roles: ['worker'],
          os_image: 'Ubuntu 22.04', kubelet_version: 'v1.29.9', age: '10d',
          cpu_capacity: '4', memory_capacity: '8Gi',
          cpu_allocatable: '3800m', memory_allocatable: '7Gi',
          pod_count: 8, allocatable_pods: 110,
          not_ready_reason: 'KubeletNotReady',
          not_ready_message: 'container runtime network not ready',
          memory_pressure: null, disk_pressure: null, pid_pressure: null,
          network_unavailable: null, not_ready_pod_count: 2,
          verdict_tone: 'error', verdict_issue: 'not_ready',
          verdict_unknown_dimensions: ['memory_pressure', 'disk_pressure', 'pid_pressure'],
          cpu_headroom_pct: 5, memory_headroom_pct: 12, pod_capacity_pct: 7,
        },
      ]),
    }),
  )

  // ── 资源用量（metrics.k8s.io）──────────────────────────────────────────
  // 三个端点各给一份答案。**读不到时也要 200** —— metrics-server 没装是
  // 常态，那是一个关于集群的事实，不是请求失败。
  //
  // 节点用量与上面那份节点列表对应（node-a / node-b），这样节点卡片上的
  // 「用量」与它的规格表说的是同一台机器。
  await page.route((url) => {
    const u = new URL(url)
    return u.pathname === '/api/v1/metrics/cluster'
  }, (route) =>
    route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({
        readable: true,
        reason: null,
        nodes: [
          {
            node_name: 'node-a', readable: true, reason: null,
            usage: {
              cpu_cores: 1.2, memory_bytes: 2684354560,
              cpu_limit_cores: 3.8, memory_limit_bytes: 7516192768,
              cpu_usage_pct: 31.6, memory_usage_pct: 35.7,
            },
          },
          {
            node_name: 'node-b', readable: true, reason: null,
            usage: {
              cpu_cores: 0.4, memory_bytes: 536870912,
              cpu_limit_cores: 3.8, memory_limit_bytes: 7516192768,
              cpu_usage_pct: 10.5, memory_usage_pct: 7.1,
            },
          },
          {
            // node-c **没上报** —— 它的用量读不到。
            //
            // 这是 A4 的核心契约：读不到不能被画成「用了 0」。图上它的类目名
            // 后面带着「读不到」的标记，而���是一根 0 高度的条。
            node_name: 'node-c', readable: false, reason: '该节点没有上报资源用量',
            usage: {
              cpu_cores: null, memory_bytes: null,
              cpu_limit_cores: 3.8, memory_limit_bytes: 7516192768,
              cpu_usage_pct: null, memory_usage_pct: null,
            },
          },
        ],
        summary: {
          nodes_reporting: 2, nodes_total: 3,
          cpu_usage_cores: 1.6, memory_usage_bytes: 3221225472,
          cpu_allocatable_cores: 7.6, memory_allocatable_bytes: 15032385536,
          cpu_usage_pct: 21.1, memory_usage_pct: 21.4,
          readable: true, reason: null,
        },
      }),
    }),
  )

  await page.route((url) => {
    const u = new URL(url)
    return u.pathname.startsWith('/api/v1/metrics/nodes/')
  }, (route) =>
    route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({
        node_name: 'node-a', readable: true, reason: null,
        usage: {
          cpu_cores: 1.2, memory_bytes: 2684354560,
          cpu_limit_cores: 3.8, memory_limit_bytes: 7516192768,
          cpu_usage_pct: 31.6, memory_usage_pct: 35.7,
        },
      }),
    }),
  )

  await page.route((url) => {
    const u = new URL(url)
    return u.pathname.startsWith('/api/v1/metrics/pods/')
  }, (route) =>
    route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({
        name: 'webapp-001', namespace: 'default', node_name: 'node-a',
        readable: true, reason: null,
        containers: [
          {
            name: 'app',
            usage: {
              cpu_cores: 0.25, memory_bytes: 268435456,
              cpu_limit_cores: 1.0, memory_limit_bytes: 1073741824,
              cpu_usage_pct: 25.0, memory_usage_pct: 25.0,
            },
          },
        ],
      }),
    }),
  )

  // ── Node facts for AI ────────────────────────────────────────────────────
  // The backend assembles it (slice 3) — the browser does not. The prompt is
  // exactly what goes to the model.
  await page.route((url) => {
    const u = new URL(url)
    return u.pathname === '/api/v1/ai/nodes/context'
  }, (route) =>
    route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({
        cluster: 'demo-cluster',
        total_nodes: 2, ready_nodes: 1, not_ready_nodes: 1,
        nodes: ['node-b', 'node-a'],
        unavailable: { 'node-b': ['memory_pressure'] },
        unavailable_summary: [],
        prompt: [
          '# Cluster: demo-cluster',
          '# Nodes: 2',
          '# Ready nodes: 1',
          '# NotReady nodes: 1',
          '## Nodes',
          '- node-b',
          '  status: NotReady',
          '  not_ready_reason: KubeletNotReady',
          '  not_ready_message: container runtime network not ready',
          '  memory_pressure: unreadable',
          '  verdict: error / not_ready (reason=KubeletNotReady)',
          '- node-a',
          '  status: Ready',
          '  memory_pressure: unreadable',
          '  verdict: success / none',
        ].join('\n'),
      }),
    }),
  )

  // ── Node AI question ─────────────────────────────────────────────────────
  //
  // The pattern must NOT match `/ai/nodes/context` — that one is the
  // facts list, a GET. `[^/]+` would match "context" too, and Playwright
  // gives the **last** matching route priority, so this one would swallow
  // the facts request and answer it with an analysis.
  //
  // A function filter, not a regex: Playwright matches a regex against the
  // **whole URL including the query string**, so `context$` never matches
  // `context?context=demo-cluster` and the exclusion silently fails.
  //
  // 节点提问现在走**流式**端点（`/ai/nodes/{name}/stream`），而它的路径
  // 以前缀 `/api/v1/ai/nodes/` 开头 —— 同一个过滤器会把它一起吃掉。
  // mock 必须说同一种语言：流式端点回 SSE，非流式端点回 JSON。
  await page.route((url) => {
    const u = new URL(url)
    return u.pathname.startsWith('/api/v1/ai/nodes/')
      && u.pathname !== '/api/v1/ai/nodes/context'
  }, (route) =>
    // 节点提问现在是流式（`/ai/nodes/{name}/stream`，与 Pod 事实同一条
    // 协议）—— mock 必须说同一种语言：非流式 JSON 会让 `consumeAnalyzeStream`
    // 读不到 done 帧，答案永远不落到界面上。
    route.fulfill({
      status: 200, contentType: 'text/event-stream',
      body:
        'event: delta\ndata: {"text":"node-b 的 kubelet 网络没就绪。"}\n\n' +
        'event: done\ndata: [DONE]\n\n',
    }),
  )

  // ── Pod detail (more specific than /pods) ──────────────────────────────────────────
  // Match any query string — the frontend always sends `?context=<cluster>`.
  await page.route(/\/api\/v1\/pods\/default\/webapp-001(\?|$)/, (route) =>
    route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({
        name: 'webapp-001', namespace: 'default', node: 'node-a',
        pod_ip: '10.0.0.1', phase: 'Running', reason: null, message: null,
        restart_count: 0, age: '5d', created_at: null, labels: { app: 'web' },
        containers: [{ name: 'web', image: 'nginx:1.27', ready: true, state: 'running',
                       restart_count: 0, reason: null, message: null, started_at: null }],
        owner_kind: 'ReplicaSet', owner_name: 'webapp-001-abc',
      }),
    }),
  )

  // ── Pod events (involved_name= filter) ──────────────────────────────────────
  await page.route(/\/api\/v1\/events(\?.*)?$/, (route) =>
    route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify([
        { name: 'e1', namespace: 'default', type: 'Warning', reason: 'BackOff',
          message: 'back-off restarting failed container', involved_kind: 'Pod',
          // involved_name 必须与被查看的 Pod 一致：后端按它过滤，不一致就
          // 没有事件，事件页签的 AI 入口不渲染。
          involved_name: 'webapp-001', count: 4, first_seen: null,
          last_seen: '2024-01-01T00:00:05Z' },
      ]),
    }),
  )

  // ── Evidence pack export ────────────────────────────────────────────────
  // 导出证据包：服务端回一份 HTML 文件（text/html，不是 JSON）。这里给一份
  // 最小但结构完整的，按钮点下去能看到「下载」发生。
  await page.route((url) => {
    const u = new URL(url)
    return u.pathname === '/api/v1/pods/default/webapp-001/evidence'
  }, (route) =>
    route.fulfill({
      status: 200,
      contentType: 'text/html; charset=utf-8',
      body: '<!DOCTYPE html><html><head><meta charset="utf-8">'
        + '<title>Culprit evidence — Pod default/webapp-001</title></head>'
        + '<body><h1>Culprit evidence</h1></body></html>',
    }),
  )

  // ── Pod history logs ────────────────────────────────────────────────────
  // Match by URL pathname + accept any query string. Playwright regex anchors
  // are subtle; using a function filter is unambiguous.
  await page.route((url) => {
    const u = new URL(url)
    return u.pathname === '/api/v1/pods/default/webapp-001/logs'
  }, (route) =>
    route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({
        total: 6,
        items: [
          { timestamp: '2024-01-01T00:00:00Z', content: 'service ready',
            container: 'web', severity: 'info' },
          { timestamp: '2024-01-01T00:00:01Z', content: 'cache miss',
            container: 'web', severity: 'debug' },
          { timestamp: '2024-01-01T00:00:02Z', content: 'connection refused',
            container: 'web', severity: 'error' },
          { timestamp: '2024-01-01T00:00:03Z', content: 'retry failed',
            container: 'web', severity: 'error' },
          { timestamp: '2024-01-01T00:00:04Z', content: 'giving up',
            container: 'web', severity: 'error' },
          { timestamp: '2024-01-01T00:00:05Z', content: 'recovered',
            container: 'web', severity: 'info' },
          // trace_id 竖条和 JSON 字段芯片都是「命中区只有 4px / 22px」那批
          // 修复的对象，而它们只在数据里真的有 trace_id / JSON 时才渲染。
          // 没有这两行的话，a11y 门禁里的 target-size 对它们就是空转 ——
          // 实测过：故意把竖条改回 w-1，门禁照样全绿。
          { timestamp: '2024-01-01T00:00:06Z',
            content: 'span=7943b18c-03b1-4d5e-9a4c-2f1e8c7d6b05 done',
            container: 'web', severity: 'info' },
          { timestamp: '2024-01-01T00:00:07Z',
            content: '{"event":"tick","at":"2024-01-01T00:00:07Z","requestId":"r-1","actor":"cron","status":"ok","elapsedMs":12,"tools":[],"toolFailures":0}',
            container: 'web', severity: 'info' },
        ],
      }),
    }),
  )

  // ── SSE stream: 200 + minimal keepalive so EventSource opens & ends cleanly ─
  await page.route(/\/api\/v1\/pods\/.*\/logs\/stream/, (route) =>
    route.fulfill({
      status: 200,
      headers: { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache' },
      body: ': keepalive\n\n',
    }),
  )

  // ── Favorites ───────────────────────────────────────────────────────────
  await page.route(/\/api\/v1\/favorites(\?.*)?$/, (route) => {
    if (route.request().method() === 'POST') {
      return route.fulfill({
        status: 201, contentType: 'application/json',
        body: JSON.stringify({
          id: 1, resource_type: 'pod', name: 'webapp-001', namespace: 'default',
          cluster: 'demo-cluster', note: '', created_at: '2024-01-01T00:00:00Z',
        }),
      })
    }
    return route.fulfill({ status: 200, contentType: 'application/json', body: '[]' })
  })

  // ── AI providers ────────────────────────────────────────────────────────
  await page.route(/\/api\/v1\/ai\/providers(\?.*)?$/, (route) => {
    if (route.request().method() === 'POST') {
      return route.fulfill({
        status: 201, contentType: 'application/json',
        body: JSON.stringify({
          id: 1, name: 'OpenAI', provider: 'openai', model: 'gpt-4o-mini',
          api_base: null, temperature: 0.2, max_tokens: 1024,
          is_default: true, enabled: true, extra: {}, api_key_masked: 'sk-***',
        }),
      })
    }
    return route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify([
        { id: 1, name: 'OpenAI', provider: 'openai', model: 'gpt-4o-mini',
          api_base: null, temperature: 0.2, max_tokens: 1024,
          is_default: true, enabled: true, extra: {}, api_key_masked: 'sk-***' },
      ]),
    })
  })

  // ── 历史日志检索（可选能力） ──────────────────────────────────────────
  //
  // 默认没配历史后端，所以这个 mock 返回的是**不可用** —— 那正是默认安装
  // 的样子。界面上必须显示「不可用」而不是一个空表格。
  await page.route(/\/api\/v1\/logs\/history(\?.*)?$/, (route) =>
    route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({
        backend: '',
        available: false,
        unavailable_reason: '没有配置历史日志后端 —— 只能读当前实例的日志和上一个实例。',
        total: 0,
        items: [],
      }),
    }),
  )

  // ── Services / Workloads / Access / Checks ─────────────────────────────
  //
  // 这四页是 2026-12 补的只读资源与检查器。形状与后端 DTO 一致（含
  // `verdict_*` 与 `scope_total`）—— 页面只读字段，mock 里缺字段就会
  // 变成「读不到」，那正好会让 smoke 看不到真的渲染问题。
  const svcList = {
    total: 2, scope_total: 2,
    facets: { all: 2, error: 1, warning: 0, ok: 1 },
    items: [
      { name: 'webapp', namespace: 'default', type: 'ClusterIP',
        cluster_ip: '10.96.0.10', external_ips: [],
        ports: [{ name: 'http', port: 80, target_port: '8080', protocol: 'TCP', node_port: null }],
        selector: { app: 'webapp' }, age: '3d', age_seconds: 259200,
        labels: {}, endpoint_count: 2, not_ready_endpoint_count: 0,
        endpoints_error: null, verdict_tone: 'success', verdict_issue: null,
        verdict_unknown_dimensions: [] },
      { name: 'ghost', namespace: 'default', type: 'ClusterIP',
        cluster_ip: '10.96.0.11', external_ips: [], ports: [],
        selector: {}, age: '1d', age_seconds: 86400, labels: {},
        endpoint_count: 0, not_ready_endpoint_count: 0,
        endpoints_error: null, verdict_tone: 'error', verdict_issue: 'no_endpoints',
        verdict_unknown_dimensions: [] },
    ],
  }
  await page.route((url) => new URL(url).pathname === '/api/v1/services', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(svcList) }),
  )

  const workloadItem = (kind: string, name: string, tone: string, issue: string | null) => ({
    kind, name, namespace: 'default',
    desired_replicas: 2, ready_replicas: issue ? 0 : 2,
    available_replicas: issue ? 0 : 2, updated_replicas: 2,
    conditions: [], images: ['nginx:1.25'], age: '3d', age_seconds: 259200,
    labels: {}, verdict_tone: tone, verdict_issue: issue,
    verdict_unknown_dimensions: [],
  })
  await page.route((url) => new URL(url).pathname === '/api/v1/workloads', (route) => {
    const kind = new URL(route.request().url()).searchParams.get('kind') || 'Deployment'
    const items = [
      workloadItem(kind, 'webapp', 'success', null),
      workloadItem(kind, 'broken', 'error', 'none_ready'),
    ]
    return route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({
        total: 2, items, scope_total: 2,
        facets: { all: 2, error: 1, warning: 0, ok: 1 },
      }),
    })
  })

  const accessList = (items: unknown[]) => JSON.stringify({
    total: items.length, scope_total: items.length,
    facets: { all: items.length, error: 0, warning: 0, ok: items.length },
    items,
  })
  await page.route((url) => new URL(url).pathname === '/api/v1/ingresses', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: accessList([
      { name: 'webapp', namespace: 'default', class_name: 'nginx',
        load_balancer_ips: ['203.0.113.5'], load_balancer_readable: true,
        hosts: ['webapp.example.com'], tls_count: 1, backend_services: ['webapp'],
        age: '3d', age_seconds: 259200, labels: {},
        verdict_tone: 'success', verdict_issue: null, verdict_unknown_dimensions: [] },
    ]) }),
  )
  await page.route((url) => new URL(url).pathname === '/api/v1/pvcs', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: accessList([
      { name: 'data', namespace: 'default', phase: 'Bound', capacity: '10Gi',
        access_modes: ['ReadWriteOnce'], storage_class_name: 'standard',
        volume_name: 'pv-1', age: '3d', age_seconds: 259200, labels: {},
        verdict_tone: 'success', verdict_issue: null, verdict_unknown_dimensions: [] },
    ]) }),
  )
  await page.route((url) => new URL(url).pathname === '/api/v1/hpas', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: accessList([
      { name: 'webapp', namespace: 'default', target_kind: 'Deployment',
        target_name: 'webapp', min_replicas: 1, max_replicas: 10,
        current_replicas: 2, desired_replicas: 2, metrics_unavailable: false,
        age: '3d', age_seconds: 259200, labels: {},
        verdict_tone: 'success', verdict_issue: null, verdict_unknown_dimensions: [] },
    ]) }),
  )

  await page.route((url) => new URL(url).pathname === '/api/v1/checks', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      total: 1, scope_total: 12,
      facets: { all: 1, error: 0, warning: 1, info: 0 },
      rules_total: 38,
      rules: [
        { id: 'workload.image_latest_tag', severity: 'warning',
          category: 'workload', title: 'Image tag is latest or missing' },
      ],
      items: [{
        rule_id: 'workload.image_latest_tag', severity: 'warning',
        category: 'workload', title: 'Image tag is latest or missing',
        kind: 'Deployment', name: 'webapp', namespace: 'default',
        message: 'container app: image nginx:latest has no pinned tag',
        detail: {},
      }],
    }) }),
  )

  await page.route((url) => new URL(url).pathname === '/api/v1/timeline', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      total: 3, truncated: false, undated: 0, unreadable: [],
      items: [
        { kind: 'event', at: '2026-01-01T03:00:00Z', title: 'BackOff',
          subject_kind: 'Pod', subject_name: 'webapp-001', namespace: 'default',
          severity: 'Warning', count: 3, revision: null,
          detail: 'Back-off restarting failed container' },
        { kind: 'rollout', at: '2026-01-01T02:00:00Z', title: 'webapp rev 7',
          subject_kind: 'Deployment', subject_name: 'webapp', namespace: 'default',
          severity: null, count: null, revision: 7,
          detail: 'nginx:1.25' },
        { kind: 'container_start', at: '2026-01-01T01:00:00Z',
          title: 'webapp-001/app started',
          subject_kind: 'Pod', subject_name: 'webapp-001', namespace: 'default',
          severity: null, count: null, revision: null,
          detail: 'restarts: 2' },
      ],
    }) }),
  )

  // ── 聚合日志 ─────────────────────────────────────────────────────
  await page.route((url) => new URL(url).pathname === '/api/v1/logs/aggregate',
    (route) =>
      route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
        total: 2, truncated: false, selector_readable: true,
        pods_total: 2, pods_read: 2,
        unreadable_pods: [], skipped_pods: [],
        items: [
          { timestamp: '2026-01-01T00:00:01Z', content: 'error from replica two',
            pod: 'webapp-002', container: 'app', severity: 'error' },
          { timestamp: '2026-01-01T00:00:02Z', content: 'ok from replica one',
            pod: 'webapp-001', container: 'app', severity: 'info' },
        ],
      }) }),
  )

  // ── AI analyze (streamed) ───────────────────────────────────────────────
  // analyze 现在走 SSE（analyzeStream）：mock 必须说同一种语言，否则
  // 读不到 done 帧，loading 永远不结束（同截图流程踩过的坑）。
  await page.route(/\/api\/v1\/ai\/analyze\/.*/, (route) =>
    route.fulfill({
      status: 200, contentType: 'text/event-stream',
      body:
        'event: delta\ndata: {"text":"检测到 3 次连接重试后放弃，可能存在上游服务不可用。建议增加超时与健康检查。"}\n\n' +
        'event: done\ndata: [DONE]\n\n',
    }),
  )
}

/** Convenience: assert the page navigated to a specific title in the header. */
export async function expectPageHeader(page: Page, text: string | RegExp) {
  await page.locator('.page-title, h1').first().waitFor({ state: 'visible' })
  await expect(page.locator('.page-title, h1').first()).toContainText(text)
}