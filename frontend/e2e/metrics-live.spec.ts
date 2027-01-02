/**
 * 资源用量的**真实后端**路径 —— 真实后端 + 真实假集群。
 *
 * ## 为什么这条必须在真实栈里
 *
 * 另一条 metrics 的 e2e 把 `/api/v1/metrics/*` mock 掉了 —— 那只能证明
 * **前端**把数据画出来了。而这条要证明的是另一段：
 *
 * ```
 * 后端 → CustomObjectsApi → metrics.k8s.io/v1beta1 → 假 apiserver
 * ```
 *
 * mock 掉 metrics 端点的话，这一段完全测不到：units 的换算（纳核 → 核）、
 * 限额从 Pod 对象读（metrics API 不给限额）、可分配量从 Node 对象读，
 * 全都是 mock 盖住的。
 *
 * 假 apiserver 的 `metrics.k8s.io` 路由**排在路由表最前面** —— 因为
 * metrics 的节点路径（`/apis/metrics.k8s.io/v1beta1/nodes`）与 core 的
 * 节点路径（`/api/v1/nodes`）同样以 `/nodes` 结尾，路由表取第一个匹配。
 *
 * ## 断言的对象
 *
 * **后端返回的那份响应** —— 不是浏览器「以为自己收到了什么」。
 */
import { test, expect } from '@playwright/test'
import { PROD_CONTEXT, PROD_POD, PROD_SHORT } from './_cluster-env'

test.describe('资源用量（真实后端）', () => {
  test('后端从 metrics.k8s.io 读到了节点用量', async ({ request }) => {
    const res = await request.get('/api/v1/metrics/cluster', {
      params: { context: PROD_CONTEXT },
    })
    expect(res.status()).toBe(200)
    const body = await res.json() as {
      readable: boolean
      reason: string | null
      nodes: {
        node_name: string
        readable: boolean
        usage: {
          cpu_cores: number | null
          memory_bytes: number | null
          cpu_limit_cores: number | null
          cpu_usage_pct: number | null
        }
      }[]
      summary: {
        nodes_reporting: number | null
        nodes_total: number | null
        cpu_usage_pct: number | null
      } | null
    }

    // 假 apiserver 提供了 metrics.k8s.io，所以读得到。
    expect(body.readable, body.reason ?? '').toBe(true)
    expect(body.nodes.length).toBeGreaterThan(0)

    const node = body.nodes[0]
    expect(node.readable).toBe(true)
    // 假 apiserver 上报的是 1200000000n = 1.2 核 —— 纳核换算成核。
    expect(node.usage.cpu_cores).toBeCloseTo(1.2, 6)
    // 内存是 2684354560 字节 = 2.5 GiB。
    expect(node.usage.memory_bytes).toBe(2684354560)
    // **限额不来自 metrics API**（它只给 usage）—— 从 Node 对象的
    // allocatable 读：假集群的节点是 3800m / 7Gi。
    expect(node.usage.cpu_limit_cores).toBeCloseTo(3.8, 6)
    // 百分比是算出来的：1.2 / 3.8。
    expect(node.usage.cpu_usage_pct).toBeCloseTo(31.6, 1)

    expect(body.summary?.nodes_reporting).toBeGreaterThan(0)
  })

  test('Pod 的容器用量带着它自己的限额', async ({ request }) => {
    // 假集群里那个 Pod（名字带集群前缀，随集群变 —— 写死就是一条会随环境
    // 漂移的测试）。
    const namespace = `${PROD_SHORT}-ns`
    const res = await request.get(
      `/api/v1/metrics/pods/${namespace}/${PROD_POD}`,
      { params: { context: PROD_CONTEXT } },
    )
    expect(res.status()).toBe(200)
    const body = await res.json() as {
      readable: boolean
      reason: string | null
      containers: { name: string; usage: { cpu_cores: number | null } }[]
    }
    expect(body.readable, body.reason ?? '').toBe(true)
    expect(body.containers.length).toBeGreaterThan(0)
    // 假 apiserver 给的容器用量是 100000000n 起 = 0.1 核起。
    expect(body.containers[0].usage.cpu_cores).toBeGreaterThan(0)
  })

  test('读不到的节点不是 0 —— 它带着原因', async ({ request }) => {
    const res = await request.get('/api/v1/metrics/nodes/no-such-node', {
      params: { context: PROD_CONTEXT },
    })
    // **200 而不是 404**：metrics API 读不到是常态，不是请求失败。
    expect(res.status()).toBe(200)
    const body = await res.json() as {
      readable: boolean
      reason: string | null
      usage: { cpu_cores: number | null; cpu_usage_pct: number | null }
    }
    expect(body.readable).toBe(false)
    expect(body.reason).toBeTruthy()
    // 读不到不是 0。
    expect(body.usage.cpu_cores).toBeNull()
    expect(body.usage.cpu_usage_pct).toBeNull()
  })
})
