import { test, expect } from '@playwright/test'
import { installApiMocks } from './_fixtures'

test.describe('Happy path — login → dashboard → pods → log filter → AI', () => {
  test.beforeEach(async ({ page }) => {
    await installApiMocks(page)
  })

  test('auth is not required (server reports unconfigured) so we land on /dashboard', async ({ page }) => {
    await page.goto('/')
    await expect(page).toHaveURL(/\/dashboard$/)
    await expect(page.locator('h1').first()).toContainText('总览')
  })

  test('dashboard renders the action hero + restart leaderboard', async ({ page }) => {
    const statsResponse = page.waitForResponse(/api\/v1\/pods\/stats/, { timeout: 10_000 })
    await page.goto('/dashboard')
    const statsRes = await statsResponse
    expect(statsRes.status()).toBe(200)

    // Wait for the stats response body to be parsed and rendered. The mock
    // returns total_pods=287, so 287 must appear after Vue's render cycle.
    await expect(page.getByText('287').first()).toBeVisible({ timeout: 10_000 })
    // 首屏主位是分诊板的第一行「下一个动作」（被灯照亮 + 左缘光标），不是
    // 健康分 —— 旧 hero 的眉标「最该管的一件事」已经并进这一行。
    await expect(page.locator('.lamp-row').first()).toBeVisible()
    await expect(page.getByRole('heading', { name: '频繁重启', exact: true })).toBeVisible()
  })
test('navigate to Pods → Pod detail → log history loads', async ({ page }) => {
    const podDetailReqs: string[] = []
    page.on('request', (req) => {
      if (req.url().includes('/api/v1/pods/')) podDetailReqs.push(req.url())
    })

    await page.goto('/pods')
    await expect(page.locator('h1').first()).toContainText('容器组')

    const webappLink = page.getByRole('link', { name: '查看 webapp-001 详情' })
    await expect(webappLink).toBeVisible()
    await webappLink.click()

    await expect(page).toHaveURL(/\/pods\/default\/webapp-001$/)
    await expect(page.getByText('default · node-a')).toBeVisible()

    // The LogViewer renders its toolbar inside the default-selected "logs" tab.
    await expect(page.getByLabel('过滤日志')).toBeVisible({ timeout: 10_000 })

    // History backfills automatically on mount (no manual "load" button).
    await expect(page.getByText('service ready')).toBeVisible({ timeout: 10_000 })
    await expect(page.getByText('recovered')).toBeVisible()
    // Sanity: the mock saw at least one pod-detail request.
    expect(podDetailReqs.some((u) => /\/pods\/default\/webapp-001(\?|$)/.test(u))).toBe(true)
  })

  test('log severity quick-pick filters to ERROR+', async ({ page }) => {
    await page.goto('/pods/default/webapp-001')
    await expect(page.getByText('service ready')).toBeVisible({ timeout: 10_000 })
    await expect(page.getByText('recovered')).toBeVisible()

    // Click the ERROR severity chip in the toolbar.
    const errorChip = page.locator('button').filter({ hasText: 'ERROR' }).first()
    await errorChip.click()

    // "service ready" is INFO → should disappear.
    await expect(page.getByText('service ready')).toHaveCount(0)
    // "recovered" is also INFO → should disappear.
    await expect(page.getByText('recovered')).toHaveCount(0)
    // An error line stays.
    await expect(page.getByText('connection refused')).toBeVisible()
  })

  test('keyword filter narrows the view', async ({ page }) => {
    await page.goto('/pods/default/webapp-001')
    await expect(page.getByText('service ready')).toBeVisible({ timeout: 10_000 })

    const filterInput = page.getByPlaceholder(/过滤/)
    await filterInput.fill('retry')
    // Only "retry failed" should remain visible (case-insensitive by default).
    await expect(page.getByText('retry failed')).toBeVisible()
    await expect(page.getByText('service ready')).toHaveCount(0)
  })

  test('AI analysis drawer shows the mocked LLM answer', async ({ page }) => {
    await page.goto('/pods/default/webapp-001')
    await expect(page.getByText('service ready')).toBeVisible({ timeout: 10_000 })

    // Open AI drawer via the logs toolbar button.
    await page.getByRole('button', { name: 'AI 分析' }).click()
    await expect(page.getByRole('dialog')).toBeVisible()
    await expect(page.getByText(/AI 日志分析/)).toBeVisible()

    // Click "分析".
    await page.getByRole('button', { name: '分析', exact: true }).click()
    // The mocked answer includes this Chinese phrase.
    await expect(page.getByText('检测到 3 次连接重试')).toBeVisible({ timeout: 10_000 })
  })

  test('the global AI panel is gone — cluster-level asking is not reachable', async ({ page }) => {
    await page.goto('/dashboard')
    // ⌘J 不再打开 AI 面板：集群级提问下线了。
    await page.keyboard.press('Meta+j')
    await expect(page.getByRole('dialog')).toHaveCount(0)

    // 侧栏、抽屉、命令面板里也没有那个入口了。
    await expect(page.getByRole('button', { name: '问 AI', exact: true })).toHaveCount(0)
  })

  test('AI Settings page surfaces the single-active constraint', async ({ page }) => {
    await page.goto('/ai')
    await expect(page.locator('h1').first()).toContainText('AI 模型')
    // **配置多个、启用一个** —— 断言语义（「同时只启用一个」），不逐字。
    // 以前这句是「系统限制同时只能启用一个模型：启用新的 Provider 前需先
    // 禁用当前启用的」—— 那句话描述的是一个**限制**，而产品给的是**能力**：
    // 可以配好多个，需要时切一个。
    await expect(page.getByText(/同时只启用一个/)).toBeVisible()
    // Fixture provider is enabled — the card shows the 已启用 chip.
    await expect(page.getByText('已启用').first()).toBeVisible()
    // 启用的那行给「停用」—— 启用是单选，但配置不是，所以两边都得有入口。
    await expect(page.getByRole('button', { name: '停用' }).first()).toBeVisible()
  })

  test('Events page renders the warning row', async ({ page }) => {
    await page.goto('/events')
    await expect(page.locator('h1').first()).toContainText('事件')
    await expect(page.getByText('BackOff')).toBeVisible()
    await expect(page.getByText('webapp-001')).toBeVisible()
  })
})