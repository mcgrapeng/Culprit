/**
 * 历史检索面板 —— 筛选条件真的发给了后端。
 *
 * 「筛选在后端做」这件事，单元测试看得见参数、e2e 看得见**请求**。
 * 两者都要有：单元测试挡不住「组件调了 API 但参数没带上」，e2e 挡不住
 * 「参数带上了但发错了地方」。
 */
import { test, expect } from '@playwright/test'
import { installApiMocks } from './_fixtures'

/** 一页带级别与 JSON 字段的行。 */
const ROWS = [
  {
    timestamp: '2026-12-30T10:00:00Z', content: 'ERROR boom',
    container: 'app', severity: 'error', pod: 'web-0',
  },
  {
    timestamp: '2026-12-30T10:00:01Z', content: '{"result":"ok","status":200}',
    container: 'app', severity: 'info', pod: 'web-1',
  },
  {
    timestamp: '2026-12-30T10:00:02Z', content: '{"result":"fail","status":500}',
    container: 'app', severity: 'warn', pod: 'web-1',
  },
]

test.describe('历史检索 —— 筛选条件发给了后端', () => {
  test('级别芯片 → 请求带 level 参数', async ({ page }) => {
    await installApiMocks(page)
    const requests: string[] = []
    await page.route(/\/api\/v1\/logs\/history(\?.*)?$/, (route) => {
      requests.push(route.request().url())
      return route.fulfill({
        status: 200, contentType: 'application/json',
        body: JSON.stringify({
          backend: 'victorialogs', available: true, unavailable_reason: '',
          total: ROWS.length, offset: 0, narrowed_from: '',
          has_more: false, trace_match: '', items: ROWS,
        }),
      })
    })

    await page.goto('/pods/default/webapp-001')
    await page.getByRole('tab', { name: /历史/ }).click()

    // 先搜一次，拿到结果行（芯片的计数来自这一页）。
    await page.locator('#history-query').press('Enter')
    await expect(page.getByText('ERROR boom')).toBeVisible()

    // 点 ERROR+ 那枚芯片 —— 按文字找，不按位置：档位顺序是「从轻到重」
    // （与另两页一样），按索引点会点到别的档位。
    const errChip = page.locator('[data-filter="severity"] button').filter({ hasText: /error/i }).first()
    await errChip.click()

    await expect.poll(() => {
      const last = requests[requests.length - 1] ?? ''
      return last.includes('level=err')
    }).toBe(true)
  })

  test('正则与大小写开关 → 请求带 regex / case_sensitive', async ({ page }) => {
    await installApiMocks(page)
    const requests: string[] = []
    await page.route(/\/api\/v1\/logs\/history(\?.*)?$/, (route) => {
      requests.push(route.request().url())
      return route.fulfill({
        status: 200, contentType: 'application/json',
        body: JSON.stringify({
          backend: 'victorialogs', available: true, unavailable_reason: '',
          total: ROWS.length, offset: 0, narrowed_from: '',
          has_more: false, trace_match: '', items: ROWS,
        }),
      })
    })

    await page.goto('/pods/default/webapp-001')
    await page.getByRole('tab', { name: /历史/ }).click()
    await page.locator('#history-query').press('Enter')
    await expect(page.getByText('ERROR boom')).toBeVisible()

    await page.getByRole('button', { name: '.*', exact: true }).click()
    await page.getByRole('button', { name: 'Aa', exact: true }).click()

    // 等**两个开关都在**的那次请求 —— 逐个开关各触发一次重查，
    // 所以中途会有一次只带 regex 的请求。
    await expect.poll(() => {
      const last = requests[requests.length - 1] ?? ''
      return last.includes('regex=true') && last.includes('case_sensitive=true')
    }).toBe(true)
  })

  test('字段值芯片 → 查询里带上 key=value', async ({ page }) => {
    await installApiMocks(page)
    const requests: string[] = []
    await page.route(/\/api\/v1\/logs\/history(\?.*)?$/, (route) => {
      requests.push(route.request().url())
      return route.fulfill({
        status: 200, contentType: 'application/json',
        body: JSON.stringify({
          backend: 'victorialogs', available: true, unavailable_reason: '',
          total: ROWS.length, offset: 0, narrowed_from: '',
          has_more: false, trace_match: '', items: ROWS,
        }),
      })
    })

    await page.goto('/pods/default/webapp-001')
    await page.getByRole('tab', { name: /历史/ }).click()
    await page.locator('#history-query').press('Enter')
    await expect(page.getByText('ERROR boom')).toBeVisible()

    // 打开「result」字段 → 点取值「fail」。
    await page.locator('[data-field-chip="result"]').click()
    await page.getByRole('button', { name: /^fail/ }).click()

    await expect.poll(() => {
      const last = requests[requests.length - 1] ?? ''
      return decodeURIComponent(last).includes('query=result=fail')
    }).toBe(true)
  })

  test('「未识别」芯片 → 请求带 level=unknown', async ({ page }) => {
    await installApiMocks(page)
    const requests: string[] = []
    // 一行级别认不出来（真实日志里常见：分类器认不出的格式）。
    const rows = [
      ...ROWS,
      {
        timestamp: '2026-12-30T10:00:03Z', content: 'plain line, no level',
        container: 'app', severity: 'unknown', pod: 'web-1',
      },
    ]
    await page.route(/\/api\/v1\/logs\/history(\?.*)?$/, (route) => {
      requests.push(route.request().url())
      return route.fulfill({
        status: 200, contentType: 'application/json',
        body: JSON.stringify({
          backend: 'victorialogs', available: true, unavailable_reason: '',
          total: rows.length, offset: 0, narrowed_from: '',
          has_more: false, trace_match: '', items: rows,
        }),
      })
    })

    await page.goto('/pods/default/webapp-001')
    await page.getByRole('tab', { name: /历史/ }).click()
    await page.locator('#history-query').press('Enter')
    await expect(page.getByText('ERROR boom')).toBeVisible()

    // 「未识别」是单独一个筛选（不是第四个档位）—— 后端认 `level=unknown`。
    const unknownChip = page.locator('[data-filter="severity"] button')
      .filter({ hasText: /未识别|Unclassified/i }).first()
    await expect(unknownChip).toBeVisible()
    await unknownChip.click()

    await expect.poll(() => {
      const last = requests[requests.length - 1] ?? ''
      return last.includes('level=unknown')
    }).toBe(true)
  })

  test('带级别条件时，直方图旁边说清这张图是近似口径', async ({ page }) => {
    await installApiMocks(page)
    await page.route(/\/api\/v1\/logs\/history(\?.*)?$/, (route) =>
      route.fulfill({
        status: 200, contentType: 'application/json',
        body: JSON.stringify({
          backend: 'victorialogs', available: true, unavailable_reason: '',
          total: ROWS.length, offset: 0, narrowed_from: '',
          has_more: false, trace_match: '', items: ROWS,
        }),
      }),
    )
    // 直方图：带级别条件时后端说自己是近似口径。
    await page.route(/\/api\/v1\/logs\/history\/hits(\?.*)?$/, (route) =>
      route.fulfill({
        status: 200, contentType: 'application/json',
        body: JSON.stringify({
          backend: 'victorialogs', available: true, unavailable_reason: '',
          narrowed_from: '', step_ms: 60_000, window_floor: '', total: 9999,
          buckets: [{ start: 1000, end: 61000, count: 9999, errors: 1 }],
          level_exact: false, level_approximate: true,
        }),
      }),
    )

    await page.goto('/pods/default/webapp-001')
    await page.getByRole('tab', { name: /历史/ }).click()
    await page.locator('#history-query').press('Enter')
    await expect(page.getByText('ERROR boom')).toBeVisible()

    // 图与列表的口径可能不同 —— 不说出来的话，读者拿图上的峰与列表里的
    // 行数对账，对不上却不知道差在哪。
    await expect(page.getByText(/近似口径/)).toBeVisible()
  })

  test('级别芯片说清它的数字数的是这一页', async ({ page }) => {
    await installApiMocks(page)
    await page.route(/\/api\/v1\/logs\/history(\?.*)?$/, (route) =>
      route.fulfill({
        status: 200, contentType: 'application/json',
        body: JSON.stringify({
          backend: 'victorialogs', available: true, unavailable_reason: '',
          total: ROWS.length, offset: 0, narrowed_from: '',
          has_more: false, trace_match: '', items: ROWS,
        }),
      }),
    )

    await page.goto('/pods/default/webapp-001')
    await page.getByRole('tab', { name: /历史/ }).click()
    await page.locator('#history-query').press('Enter')
    await expect(page.getByText('ERROR boom')).toBeVisible()

    // 筛选是在整个范围上做的（后端条件），芯片上的数字数的是这一页 ——
    // 「全部 500」被读成「整个范围就 500 行」是最容易发生的误解。
    await expect(page.getByText('芯片上的数字是这一页的计数')).toBeVisible()
    const chips = page.locator('[data-filter="severity"] button')
    await expect(chips.first()).toHaveAttribute('title', /这一页/)
  })
})
