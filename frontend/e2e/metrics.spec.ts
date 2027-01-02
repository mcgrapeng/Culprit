/**
 * 资源用量（metrics.k8s.io）—— 三个页面各读一处。
 *
 * 与单测互补：单测验证组件的文案与状态，这���验证**真实浏览器里**用量
 * 真的显示出来了 —— 特别是 uPlot 那张图（canvas 在 jsdom 里画不出来，
 * 只有真浏览器能证明它渲染了）。
 *
 * 数据来自 `installApiMocks` 里的 metrics 端点：node-a 上报 1.2 核 /
 * 2.5 GiB，pod 的 app 容器上报 0.25 核。
 */
import { test, expect } from '@playwright/test'
import type { Page } from '@playwright/test'
import { installApiMocks } from './_fixtures'

/** 用量区块（Overview）—— uPlot 的容器。 */
const usageChart = (page: Page) => page.locator('.usage-chart')

test.describe('资源用量', () => {
  test('Overview 显示集群用量并画出图表', async ({ page }) => {
    await installApiMocks(page)
    await page.goto('/dashboard')

    // 区块标题出现了。
    await expect(page.getByText('集群资源用量')).toBeVisible({ timeout: 10_000 })

    // 两个维度各一张图（CPU 与内存的量纲不同，不能画在一张图上）。
    await expect(usageChart(page)).toHaveCount(2, { timeout: 10_000 })

    // canvas 真的画出来了 —— 不是空的容器。
    const canvas = page.locator('.usage-chart canvas').first()
    await expect(canvas).toBeVisible()
    const size = await canvas.evaluate((el) => ({
      w: (el as HTMLCanvasElement).width,
      h: (el as HTMLCanvasElement).height,
    }))
    expect(size.w).toBeGreaterThan(0)
    expect(size.h).toBeGreaterThan(0)

    // 「几个节点上报」—— 读者要知道这张图覆盖了多少节点。
    // mock 里有三个节点，其中 node-c 没上报。
    await expect(page.getByText('2/3 个节点上报')).toBeVisible()

    // **读不到的节点在图上被标出来** —— 不是一根 0 高度的条。
    // canvas 里的字读不到，但 aria 描述里有。
    const chart = usageChart(page).first()
    const label = await chart.getAttribute('aria-label')
    expect(label).toContain('node-c')
    expect(label).toContain('读不到')
  })

  test('节点页的卡片显示该节点自己的用量', async ({ page }) => {
    await installApiMocks(page)
    await page.goto('/nodes')

    // 「用量」在页面上出现很多次（每张卡片一处，还有 AI 面板的文案），
    // 所以按**角色 + 名字**定位那一组数字。
    const usage = page.getByRole('group', { name: '用量' }).first()
    await expect(usage).toBeVisible({ timeout: 10_000 })
    // node-a 上报的 1.2 核与 31.6%。
    await expect(usage.getByText('1.2')).toBeVisible()
    await expect(usage.getByText('32%')).toBeVisible()
  })

  test('Pod 详情显示容器用量', async ({ page }) => {
    await installApiMocks(page)
    await page.goto('/pods/default/webapp-001')

    // 用量在「详情」页签里（页签默认是日志）。
    await page.getByRole('tab', { name: '详情' }).click()
    await expect(page.getByText('容器资源用量')).toBeVisible({ timeout: 10_000 })
    // 容器名与它的用量（app 容器 0.25 核 / 25% —— CPU 与内存各一个 25%，
    // 所以取第一个）。
    const usage = page.getByRole('group', { name: '用量' }).first()
    await expect(usage.getByText('25%').first()).toBeVisible()
  })
})
