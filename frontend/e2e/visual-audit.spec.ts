import { test, expect, type Page } from '@playwright/test'
import { installApiMocks } from './_fixtures'

/**
 * 视觉与交互自检 —— 逐页走查的**断言部分**。
 *
 * 这个 spec 把每一页在每一套主题 / 每一档宽度下渲染出来，然后断言三件事：
 *
 * 1. **控制台干净** —— 渲染期的报错与 Vue 的警告。
 * 2. **没有横向溢出** —— 面板被挤出屏幕是最常见的视觉事故。
 * 3. **主题真的切过来了** —— 这一条是**为了防止这个 spec 自己失效**：
 *    最初只改系统偏好，而这个产品默认暗色且不跟系统，于是「亮色」那一组
 *    截出来的还是暗色，而断言全绿。截图看着不对，闸门却说是好的。
 *
 * 截图是**可选的**：`AUDIT_OUT` 给了就写出来（给人看），没给就不写
 * —— CI 里不需要 84 张 PNG。
 *
 * 覆盖的页面是主导航上的每一项 + Pod 详情（产品的主工作面）。
 */

const PAGES = [
  { name: 'dashboard', url: '/dashboard' },
  { name: 'pods', url: '/pods' },
  { name: 'pods-detail', url: '/pods/default/webapp-001' },
  { name: 'aggregate-logs', url: '/logs/aggregate?kind=Deployment&namespace=default&name=webapp' },
  { name: 'nodes', url: '/nodes' },
  { name: 'services', url: '/services' },
  { name: 'workloads', url: '/workloads' },
  { name: 'access', url: '/access' },
  { name: 'checks', url: '/checks' },
  { name: 'timeline', url: '/timeline' },
  { name: 'events', url: '/events' },
  { name: 'favorites', url: '/favorites' },
  { name: 'ai', url: '/ai' },
  { name: 'settings', url: '/settings' },
] as const

const SCHEMES = ['dark', 'light'] as const
const WIDTHS = [
  { name: 'desktop', width: 1440, height: 900 },
  { name: 'laptop', width: 1180, height: 800 },
  { name: 'narrow', width: 820, height: 900 },
] as const

/** 截图输出目录。给了就写，不给就只跑断言。 */
const OUT = process.env.AUDIT_OUT

/**
 * 切主题**必须写 localStorage**，不能只 `emulateMedia`。
 *
 * `useTheme.ts:22` 的 `readStored()` 在没有存过时返回 `'dark'` —— 这个产品
 * **默认暗色且不跟系统**（PRODUCT.md：暗色是主场景）。所以系统偏好改不
 * 起作用，主题得由 `culprit.theme-mode` 决定。
 */
async function setTheme(page: Page, scheme: 'dark' | 'light') {
  await page.addInitScript((s) => {
    window.localStorage.setItem('culprit.theme-mode', s)
  }, scheme)
}

/** 控制台里的噪声：与视觉无关，且已被别处覆盖。 */
const IGNORE = [
  /favicon/i,
  /Download the Vue Devtools/i,
  /\[vite\] connect/i,
  /\[vite\] hot updated/i,
]

async function collectConsole(page: Page): Promise<string[]> {
  const problems: string[] = []
  page.on('console', (m) => {
    if (m.type() !== 'error' && m.type() !== 'warning') return
    const text = m.text()
    if (IGNORE.some((re) => re.test(text))) return
    problems.push(`[${m.type()}] ${text}`)
  })
  page.on('pageerror', (e) => problems.push(`[pageerror] ${e.message}`))
  return problems
}

test.describe('视觉与交互自检', () => {
  test.setTimeout(600_000)

  for (const scheme of SCHEMES) {
    for (const width of WIDTHS) {
      test(`${scheme} / ${width.name} — 全部页面`, async ({ page }) => {
        const problems = await collectConsole(page)
        await setTheme(page, scheme)
        await installApiMocks(page)

        for (const p of PAGES) {
          await page.emulateMedia({ colorScheme: scheme })
          await page.setViewportSize({ width: width.width, height: width.height })
          await page.goto(p.url)
          // 等页面真的画完（字体与动效落定），而不是刚拿到 HTML。
          await page.waitForTimeout(700)
          if (OUT) {
            await page.screenshot({ path: `${OUT}/${width.name}-${scheme}-${p.name}.png` })
          }
          // 横向溢出：面板被挤出屏幕是最常见的视觉事故。
          const overflow = await page.evaluate(() => {
            const de = document.documentElement
            return { scrollW: de.scrollWidth, clientW: de.clientWidth }
          })
          if (overflow.scrollW > overflow.clientW + 2) {
            problems.push(
              `[overflow] ${p.name}（${width.name}/${scheme}）横向溢出 ${overflow.scrollW} > ${overflow.clientW}`,
            )
          }
        }

        // **主题必须真的切过来了。** 少了这一条，这个 spec 会在「亮色」
        // 那一组里截出暗色图，而所有断言照样全绿。
        const isDark = await page.evaluate(() =>
          document.documentElement.classList.contains('dark'),
        )
        if (isDark !== (scheme === 'dark')) {
          problems.push(`[theme] 期望 ${scheme}，实际 ${isDark ? 'dark' : 'light'}`)
        }

        // eslint-disable-next-line no-console
        console.log(`\n=== ${scheme}/${width.name} 控制台与溢出 ===\n` + (problems.join('\n') || '（干净）'))
        expect(problems, `[${scheme}/${width.name}] 视觉自检发现的问题`).toEqual([])
      })
    }
  }
})
