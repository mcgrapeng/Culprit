import { test, expect } from '@playwright/test'
import { installApiMocks } from './_fixtures'

/**
 * WCAG 2.4.11 focus-not-obscured：焦点不能被 sticky 表头盖住。
 *
 * 为什么单独一个 spec：axe-core 4.13 的 `wcag22aa` 标签里**没有**这条规则，
 * a11y.spec 的 axe 扫描对它完全空转（那里的注释曾写「wcag22aa 带 2.4.11」，
 * 那是假的）。这里用真实浏览器里「聚焦导致滚动」的行为来验证。
 *
 * 复现原来的 bug：容器滚到底，再把焦点放回第一行的链接 —— 浏览器把焦点
 * 滚进视口，目标贴着滚动容器顶边，正好落在 sticky thead 后面。CSS 给
 * `[data-scroll-contain]` 加了 `scroll-padding-top` 之后，浏览器把目标滚到
 * 表头下方。
 */

// 60 条 pod，撑出可滚动的表体。夹具里 2 条时 scrollHeight == clientHeight。
function manyPods() {
  return Array.from({ length: 60 }, (_, i) => ({
    name: `webapp-${String(i).padStart(3, '0')}`,
    namespace: 'default',
    node: 'node-a',
    pod_ip: `10.0.0.${i + 1}`,
    phase: 'Running',
    reason: null,
    message: null,
    restart_count: i % 3,
    age: '5d',
    created_at: null,
    labels: { app: 'web' },
    containers: [{
      name: 'web', image: 'nginx:1.27', ready: true, state: 'running',
      restart_count: 0, reason: null, message: null, started_at: null,
    }],
    owner_kind: 'ReplicaSet',
    owner_name: `webapp-${String(i).padStart(3, '0')}-abc`,
  }))
}

test('focus scrolled into view stays below the sticky table head (2.4.11)', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 })
  await installApiMocks(page)
  // 先注册的夹具路由是 2 条 pod；后注册的同模式路由生效。
  await page.route(/\/api\/v1\/pods(\?.*)?$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        total: 60,
        scope_total: 60,
        facets: { status: { all: 60, error: 0, warning: 0, ok: 60 }, attention: 0 },
        items: manyPods(),
      }),
    }),
  )

  await page.goto('/pods', { waitUntil: 'networkidle', timeout: 15_000 })
  const wrap = page.locator('.scroll-x-hint[data-scroll-contain]')
  await expect(wrap).toBeVisible({ timeout: 5_000 })

  // 滚到底，确保确实滚动过（否则下面的「滚回来」不会发生）。滚完了在屏幕上方
  // 的那些行，聚焦时必须被浏览器滚回视口 —— 焦点落在哪由 scroll-padding 决定。
  const scrollable = await wrap.evaluate((el) => {
    el.scrollTop = el.scrollHeight
    return { scrollTop: el.scrollTop, scrollHeight: el.scrollHeight, clientHeight: el.clientHeight }
  })
  expect(scrollable.scrollTop, 'the table body did not scroll — fixture has too few rows').toBeGreaterThan(50)

  // 聚焦中段的一行（在屏幕上方很远处）：浏览器把它滚回视口时，若无
  // scroll-padding，目标会停在容器顶边 = 藏在 sticky 表头后面（实测：无 padding
  // 的构建上 focusTop 为 -1169，有 padding 的为 +486）。
  const midLink = page.locator('tbody a[href]').nth(30)
  await midLink.focus()
  await page.waitForTimeout(100)

  const geom = await page.evaluate(() => {
    const el = document.activeElement as HTMLElement
    const table = el.closest('table')!
    const thead = table.querySelector('thead') as HTMLElement
    const wrapEl = el.closest('[data-scroll-contain]') as HTMLElement
    return {
      focusTop: el.getBoundingClientRect().top,
      theadBottom: thead.getBoundingClientRect().bottom,
      scrollPaddingTop: getComputedStyle(wrapEl).scrollPaddingTop,
      scrollTop: wrapEl.scrollTop,
      scrollHeight: wrapEl.scrollHeight,
      clientHeight: wrapEl.clientHeight,
    }
  })

  expect(
    geom.scrollPaddingTop,
    'the scroll container has no scroll-padding-top — the browser scrolls focus flush to the edge, under the sticky head',
  ).not.toBe('auto')
  expect(parseFloat(geom.scrollPaddingTop)).toBeGreaterThanOrEqual(40)
  expect(
    geom.focusTop,
    `focused row link top ${Math.round(geom.focusTop)} is above the sticky thead bottom ` +
      `${Math.round(geom.theadBottom)} (scrollTop ${Math.round(geom.scrollTop)} / ` +
      `${geom.scrollHeight} - ${geom.clientHeight})`,
  ).toBeGreaterThanOrEqual(geom.theadBottom - 1)

  // 键盘路径：从第一行链接开始按 Tab，落到下一个可聚焦控件；若它仍在表体里，
  // 焦点也必须在表头下方（表头挡住时浏览器同样不再滚动）。
  await page.keyboard.press('Tab')
  const afterTab = await page.evaluate(() => {
    const el = document.activeElement as HTMLElement
    const table = el.closest('table')
    if (!table) return { inTable: false as const, label: el.textContent?.trim().slice(0, 30) ?? '' }
    const thead = table.querySelector('thead') as HTMLElement
    const wrapEl = el.closest('[data-scroll-contain]') as HTMLElement
    return {
      inTable: true as const,
      focusTop: el.getBoundingClientRect().top,
      theadBottom: thead.getBoundingClientRect().bottom,
      scrollPaddingTop: getComputedStyle(wrapEl).scrollPaddingTop,
    }
  })
  expect(
    afterTab.inTable,
    `Tab left the table body after one press (landed on "${afterTab.label}") — cannot check 2.4.11`,
  ).toBe(true)
  if (afterTab.inTable) {
    expect(
      afterTab.focusTop,
      `after Tab, focus top ${Math.round(afterTab.focusTop)} is above thead bottom ` +
        `${Math.round(afterTab.theadBottom)}`,
    ).toBeGreaterThanOrEqual(afterTab.theadBottom - 1)
  }
})
