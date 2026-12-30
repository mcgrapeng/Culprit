import { test, expect } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'
import { installApiMocks } from './_fixtures'

/**
 * 全页可访问性扫描 —— 比既有 `a11y.spec.ts` 覆盖更广。
 *
 * 既有的门禁只扫 8 页。这一组扫**主导航上的每一页**（含设置、收藏夹、
 * 检查器、时间线、聚合日志、工作负载、服务、入口与容量），因为「没进过
 * 门禁的页面」正是最容易藏着 ARIA 与对比度问题的地方。
 *
 * 严重级别：critical / serious 直接失败；moderate / minor 记录下来但不挡 CI
 *（与既有门禁同一策略）。
 */
const PAGES = [
  { path: '/dashboard', name: '总览' },
  { path: '/pods', name: '容器组' },
  { path: '/pods/default/webapp-001', name: '容器组详情' },
  { path: '/logs/aggregate', name: '聚合日志' },
  { path: '/nodes', name: '节点' },
  { path: '/services', name: '服务' },
  { path: '/workloads', name: '工作负载' },
  { path: '/access', name: '入口与容量' },
  { path: '/checks', name: '检查器' },
  { path: '/timeline', name: '变更时间线' },
  { path: '/events', name: '事件' },
  { path: '/favorites', name: '收藏夹' },
  { path: '/ai', name: 'AI 模型' },
  { path: '/settings', name: '设置' },
] as const

test.describe('全页可访问性', () => {
  for (const scheme of ['dark', 'light'] as const) {
    for (const p of PAGES) {
      test(`${scheme} / ${p.name}`, async ({ page }) => {
        await page.addInitScript((s) => {
          window.localStorage.setItem('culprit.theme-mode', s)
        }, scheme)
        await installApiMocks(page)
        await page.goto(p.path)
        await page.waitForTimeout(700)

        const result = await new AxeBuilder({ page })
          .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
          .analyze()

        const blocking = result.violations.filter(
          (v) => v.impact === 'critical' || v.impact === 'serious',
        )
        const minor = result.violations.filter(
          (v) => v.impact !== 'critical' && v.impact !== 'serious',
        )

        if (minor.length) {
          const lines = minor.map(
            (v) => `[${v.impact}] ${v.id} ×${v.nodes.length} — ${v.help}`,
          )
          // eslint-disable-next-line no-console
          console.log(`\n[${scheme}/${p.name}] 次要问题:\n` + lines.join('\n'))
        }

        // 违规元素的**完整信息**（选择器 + 实际颜色 + 期望对比度）。
        // 只报 id 不够 —— 「color-contrast」不告诉你是哪个元素、差多少。
        for (const v of result.violations) {
          for (const n of v.nodes) {
            // eslint-disable-next-line no-console
            console.log(
              `\n[${scheme}/${p.name}] ${v.id} (${v.impact})\n  target: ${n.target.join(' ')}\n  html: ${n.html.slice(0, 200)}\n  why: ${(n.failureSummary ?? '').slice(0, 400)}`,
            )
          }
        }

        expect(
          blocking.map((v) => `${v.id} ×${v.nodes.length}`),
          `[${scheme}/${p.name}] 阻断级 a11y 违规`,
        ).toEqual([])
      })
    }
  }
})
