import { test, expect } from '@playwright/test'
import { installApiMocks } from './_fixtures'

/**
 * Smoke test — every page in the SPA must render without throwing JS errors.
 *
 * Run the same way the happy-path suite does: `npm run test:e2e -- e2e/smoke.spec.ts`.
 * The `webServer` block in `playwright.config.ts` boots `vite preview` on :4173,
 * and `installApiMocks` returns canned JSON for `/api/v1/*` so the UI never
 * hits the real backend.
 *
 * What this catches: any uncaught throw, broken import, missing route, or
 * runtime exception during first paint of a view. It's a sanity net, not a
 * behavioral check — the deeper assertions live in `happy-path.spec.ts`.
 */

/**
 * Per-page expected title regex. Matches the first `.page-title` or `h1`.
 * - Dashboard renders `cluster.activeCluster` (defaults to '总览' when empty).
 * - Page titles are Chinese since round 3 (容器组 / 节点 / 事件) — and since
 *   the sidebar's terminology was unified, the titles follow the sidebar:
 *   one resource, one name (容器组 / 服务), not "Pod" / "Service".
 * - LoginView uses a plain `<h1>` (no PageHeader) — title text is "Culprit".
 */
const pages = [
  { path: '/', name: '总览', expectTitle: /demo-cluster|总览/ },
  { path: '/pods', name: '容器组', expectTitle: /^容器组$/ },
  { path: '/pods/default/webapp-001', name: '容器组详情', expectTitle: /webapp-001/ },
  { path: '/nodes', name: '节点', expectTitle: /^节点$/ },
  // 2026-12 补的四个只读页：服务、工作负载、入口与容量、检查器。
  // 它们各在不同的 API 组上读，路由/权限/渲染任一处坏了这里都红。
  { path: '/services', name: '服务', expectTitle: /^服务$/ },
  { path: '/workloads', name: '工作负载', expectTitle: /^工作负载$/ },
  { path: '/access', name: '入口与容量', expectTitle: /^入口与容量$/ },
  { path: '/checks', name: '检查器', expectTitle: /^检查器$/ },
  { path: '/timeline', name: '变更时间线', expectTitle: /^变更时间线$/ },
  { path: '/logs/aggregate?kind=Deployment&namespace=default&name=webapp', name: '聚合日志', expectTitle: /聚合日志/ },
  { path: '/events', name: '事件', expectTitle: /^事件$/ },
  { path: '/favorites', name: '收藏夹', expectTitle: /^收藏夹$/ },
  { path: '/ai', name: 'AI 模型', expectTitle: /^AI 模型$/ },
  { path: '/settings', name: '设置', expectTitle: /^设置$/ },
  { path: '/login', name: '登录', expectTitle: /^Culprit$/ },
] as const

for (const p of pages) {
  test(`renders ${p.name} page (${p.path}) without JS errors`, async ({ page }) => {
    await installApiMocks(page)
    // NodesView calls /api/v1/nodes — _fixtures doesn't cover it. Empty array
    // is enough; the page shows the empty state instead of crashing.
    await page.route('**/api/v1/nodes**', (route) =>
      route.fulfill({ status: 200, contentType: 'application/json', body: '[]' }),
    )

    const errors: string[] = []
    page.on('pageerror', (err) => errors.push(err.message))
    page.on('console', (msg) => {
      if (msg.type() === 'error') errors.push(msg.text())
    })

    await page.goto(p.path, { waitUntil: 'networkidle', timeout: 15_000 })

    // Sanity: every page has a page-title or h1 element visible with the
    // expected text. The dashboard URL is `/` but it renders `/dashboard`,
    // so we don't assert on URL here — title check is enough.
    const title = page.locator('.page-title, h1').first()
    await expect(title).toBeVisible({ timeout: 5_000 })
    await expect(title).toHaveText(p.expectTitle)

    const criticalErrors = errors.filter(
      (e) => !e.includes('favicon') && !e.includes('Failed to load resource'),
    )
    expect(
      criticalErrors,
      `JS errors on ${p.path}: ${criticalErrors.join(' | ')}`,
    ).toHaveLength(0)
  })
}

test('⌘K opens the command palette', async ({ page }) => {
  await installApiMocks(page)
  await page.goto('/')
  await page.waitForLoadState('networkidle')

  // The CommandDialog is mounted but invisible until ⌘K. The input has the
  // placeholder "输入命令、页面或操作…" — wait for it to appear.
  await page.keyboard.press('Meta+K')
  await expect(page.getByPlaceholder('输入命令、页面或操作…')).toBeVisible({ timeout: 3_000 })
})
test('the evidence export button downloads a file', async ({ page }) => {
  /**
   * 证据包导出：点一下 → 浏览器收到下载 → 文件名带 Pod 名。
   *
   * 这一层守的是「按钮连着真正的导出请求」—— 它上面的单元测试用 mock
   * 验了逻辑，这里验的是它在真实页面里存在且真的触发了一次下载。
   */
  await installApiMocks(page)
  await page.route('**/api/v1/nodes**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: '[]' }),
  )

  const errors: string[] = []
  page.on('pageerror', (err) => errors.push(err.message))

  await page.goto('/pods/default/webapp-001', { waitUntil: 'networkidle' })
  const button = page.locator('[aria-label="导出证据包"]')
  await expect(button).toBeVisible({ timeout: 5_000 })

  const [download] = await Promise.all([
    page.waitForEvent('download', { timeout: 10_000 }),
    button.click(),
  ])
  expect(download.suggestedFilename()).toMatch(/culprit-evidence-default-webapp-001\.html/)
  expect(errors.filter((e) => !e.includes('favicon'))).toHaveLength(0)
})
