/**
 * 聚合日志的服务端查询 —— 真实后端 + 真实假集群。
 *
 * ## 为什么这条必须在真实栈里
 *
 * 这一条改动的全部要点都在**契约**：浏览器把查询词发给后端，后端按查询
 * **语法**筛（不是字面子串），分母变成「符合条件且读到的行数」。
 *
 * mock 掉 `/api/v1/logs/aggregate` 的话，浏览器发什么、后端怎么处理、
 * 分母是什么，全都测不到 —— mock 只会把固定的一份响应回给浏览器。
 *
 * 所以这条走完整的栈：**假 apiserver**（真的有 Pod、真的有日志）→ **真
 * 后端**（真的解析查询、真的筛、真的算分母）。
 *
 * ## 断言的对象
 *
 * **后端返回的那份响应** —— 不是浏览器「以为自己发了什么」。
 */
import { test, expect } from '@playwright/test'
import { PROD_CONTEXT } from './_cluster-env'

/**
 * 打开聚合日志页（针对假集群里那个 Deployment）。
 *
 * **不写死名字**：假集群的 Pod/Deployment 名带集群前缀（`prod-pod-a`），
 * 而它随集群变 —— 写死就是一条会随环境漂移的测试。
 */
async function openAggregatePage(page: import('@playwright/test').Page, request: any) {
  // `context` = 集群名（后端用它选 kubeconfig）—— 不带它就没有集群可读。
  const res = await request.get('/api/v1/workloads?kind=Deployment&namespace=_all', {
    params: { context: PROD_CONTEXT },
  })
  const body = await res.json() as any
  const workloads = body.items ?? body ?? []
  for (const wl of workloads.slice(0, 6)) {
    const url = `/logs/aggregate?kind=Deployment&namespace=${wl.namespace}&name=${wl.name}`
    await page.goto(url)
    await page.waitForTimeout(2000)
    const input = page.locator('input[aria-label="过滤聚合日志"]')
    if (await input.count()) {
      await input.waitFor({ state: 'visible' })
      return wl
    }
  }
  throw new Error(
    `no workload with a log filter was found (workloads: ${JSON.stringify(workloads)})`,
  )
}

/** 读后端此刻返回的那份聚合响应（同一个请求，条件不变）。 */
async function aggregateResponse(
  request: any, cluster: string, namespace: string, name: string, query?: string,
): Promise<any> {
  const params = new URLSearchParams({ kind: 'Deployment', namespace, name })
  if (query) params.set('query', query)
  const res = await request.get(`/api/v1/logs/aggregate?${params.toString()}`, {
    params: { context: cluster },
  })
  return res.json()
}

test.describe('聚合日志的服务端查询', () => {
  test('query 按查询语法筛，而不是当字面子串', async ({ page, request }) => {
    const pod = await openAggregatePage(page, request)

    // **判别式**：把「语法级别条件」与「同名的字面串」放在一起比。
    //
    // 假集群的日志有 ERROR 行，而**没有**一行写着 "level:err" 这几个字。
    // 所以：
    // - 语法实现 → `level:err` 命中那些 ERROR 行（> 0）；
    // - 字面实现 → `level:err` 命中 0 行（没有一行写着这几个字）。
    //
    // 两条查询**在浏览器里看起来一样**，但只有语法实现能让第一条非零。
    const byLevel = await aggregateResponse(
      request, PROD_CONTEXT, pod.namespace, pod.name, 'level:err',
    )
    expect(byLevel.total).toBeGreaterThan(0)

    // 带引号的那条是**字面短语**（引号完整包裹 → 短语语法），它找的是
    // 内容里真的写着 level:err 的行 → 0 行。
    const literalLevelErr = await aggregateResponse(
      request, PROD_CONTEXT, pod.namespace, pod.name, '"level:err"',
    )
    expect(literalLevelErr.total).toBe(0)

    // 一条内容里真的没有的查询：两种实现都是 0（钉住「不匹配就是 0 行」）。
    const nothing = await aggregateResponse(
      request, PROD_CONTEXT, pod.namespace, pod.name, 'this-string-is-not-in-any-log-line',
    )
    expect(nothing.total).toBe(0)
  })

  test('分母是「符合条件且读到的行数」', async ({ page, request }) => {
    const pod = await openAggregatePage(page, request)

    const all = await aggregateResponse(request, PROD_CONTEXT, pod.namespace, pod.name)
    const filtered = await aggregateResponse(
      request, PROD_CONTEXT, pod.namespace, pod.name, 'level:err',
    )
    expect(filtered.total).toBeLessThanOrEqual(all.total)
    // 命中数与返回的条目数一致 —— 分母说的就是这些行。
    expect(filtered.total).toBe(filtered.items.length)
  })

  test('浏览器把查询词发给后端', async ({ page, request }) => {
    await openAggregatePage(page, request)

    // 抓真实发出的请求（走真后端，不 mock）。
    const seen: string[] = []
    page.on('request', (req) => {
      const url = new URL(req.url())
      if (url.pathname === '/api/v1/logs/aggregate') {
        seen.push(url.searchParams.get('query') ?? '')
      }
    })

    await page.locator('input[aria-label="过滤聚合日志"]').fill('level:err')
    await page.waitForTimeout(1500)

    expect(seen.some((q) => q === 'level:err')).toBe(true)
  })
})
