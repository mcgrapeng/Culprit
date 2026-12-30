import { test, expect } from '@playwright/test'
import { installApiMocks } from './_fixtures'

/**
 * 变更时间线的时间密度条 —— 真实浏览器里的验证。
 *
 * 这一组测两件事：
 *
 * 1. **密度条与列表并存。** 密度条回答「哪一段挤」，列表回答「那一段里发生
 *    了什么」—— 两个都要。这组用例专门盯住「密度条把列表挤掉」这个曾经
 *    真的发生过的事（`v-else-if` 让两块互斥，列表整块消失）。
 * 2. **它画的是真实的时间轴，不是装饰。** 刻度上要有跨度，柱子里要能数出
 *    事实条数。
 */

const FACTS = [
  // 三条挤在 03:00 那一分钟
  { kind: 'event', at: '2026-01-01T03:00:10Z', title: 'BackOff',
    subject_kind: 'Pod', subject_name: 'webapp-001', namespace: 'default',
    severity: 'Warning', count: 3, revision: null, detail: 'Back-off restarting' },
  { kind: 'event', at: '2026-01-01T03:00:20Z', title: 'Unhealthy',
    subject_kind: 'Pod', subject_name: 'webapp-001', namespace: 'default',
    severity: 'Warning', count: 1, revision: null, detail: 'probe failed' },
  { kind: 'container_start', at: '2026-01-01T03:00:30Z', title: 'started',
    subject_kind: 'Pod', subject_name: 'webapp-001', namespace: 'default',
    severity: null, count: null, revision: null, detail: 'restarts: 2' },
  // 一条早得多的
  { kind: 'rollout', at: '2026-01-01T01:00:00Z', title: 'webapp rev 7',
    subject_kind: 'Deployment', subject_name: 'webapp', namespace: 'default',
    severity: null, count: null, revision: 7, detail: 'nginx:1.25' },
]

test.describe('变更时间线的时间密度条', () => {
  test.beforeEach(async ({ page }) => {
    await installApiMocks(page)
    await page.route((url) => new URL(url).pathname === '/api/v1/timeline', (route) =>
      route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          total: FACTS.length, truncated: false, undated: 0, unreadable: [],
          items: FACTS,
        }),
      }),
    )
  })

  test('密度条与列表同时在页面上', async ({ page }) => {
    await page.goto('/timeline')
    await expect(page.getByText('BackOff').first()).toBeVisible({ timeout: 10_000 })

    // 密度条
    await expect(page.getByRole('img', { name: /变更时间密度/ })).toBeVisible()
    // 列表还在 —— 密度条不是列表的替代品。
    await expect(page.getByText('webapp rev 7')).toBeVisible()
    await expect(page.getByText('Back-off restarting')).toBeVisible()
  })

  test('密度条把列表挤掉时必须被发现（曾经真发生过）', async ({ page }) => {
    await page.goto('/timeline')
    await expect(page.getByText('BackOff').first()).toBeVisible({ timeout: 10_000 })

    // 列表里的**每一条**事实都要在页面上 —— 不只是第一条。
    // 密度条与列表各自占一个 `v-else-if` 分支时，列表整块消失，而
    // 「第一条还在」这种断言抓不到。
    await expect(page.getByText('probe failed')).toBeVisible()
    await expect(page.getByText('restarts: 2')).toBeVisible()
    await expect(page.getByText('nginx:1.25')).toBeVisible()
  })

  test('刻度轴标出时间跨度', async ({ page }) => {
    await page.goto('/timeline')
    const strip = page.getByRole('img', { name: /变更时间密度/ })
    await expect(strip).toBeVisible({ timeout: 10_000 })
    // 两端是**数据**的起止，不是桶起点。
    // 末尾是最后一条事实的时刻（03:00:30），不是整点 —— 桶对齐到步长
    // 之后，桶起点可能早于真实数据一整个步长。
    await expect(strip).toContainText('2026-01-01T01:00:00.000Z')
    await expect(strip).toContainText('2026-01-01T03:00:30.000Z')
  })

  test('图例给出三类事实的词（不只有色块）', async ({ page }) => {
    await page.goto('/timeline')
    const strip = page.getByRole('img', { name: /变更时间密度/ })
    await expect(strip).toBeVisible({ timeout: 10_000 })
    await expect(strip).toContainText('事件')
    await expect(strip).toContainText('发布')
    await expect(strip).toContainText('容器')
  })

  test('没有事实时不画空图', async ({ page }) => {
    await page.route((url) => new URL(url).pathname === '/api/v1/timeline', (route) =>
      route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          total: 0, truncated: false, undated: 0, unreadable: [], items: [],
        }),
      }),
    )
    await page.goto('/timeline')
    await expect(page.getByText('没有变更')).toBeVisible({ timeout: 10_000 })
    await expect(page.getByRole('img', { name: /变更时间密度/ })).toHaveCount(0)
  })

  test('截断时密度条不把「最近 N 条」说成「全部」', async ({ page }) => {
    await page.route((url) => new URL(url).pathname === '/api/v1/timeline', (route) =>
      route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          total: 392, truncated: true, undated: 3, unreadable: [],
          items: FACTS,
        }),
      }),
    )
    await page.goto('/timeline')
    // 副标题说清截断了。
    await expect(page.getByText(/只显示最近 4 条/)).toBeVisible({ timeout: 10_000 })
    // 密度条自己的名字里也带着「显示的是最近几条」。
    const strip = page.getByRole('img', { name: /变更时间密度/ })
    await expect(strip).toBeVisible()
    await expect(strip).toHaveAttribute('aria-label', /最近 4 条/)
  })
})
