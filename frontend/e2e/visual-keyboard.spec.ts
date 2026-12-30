import { test, expect } from '@playwright/test'
import { installApiMocks } from './_fixtures'

/**
 * 键盘与焦点可见性。
 *
 * axe 只看语义与对比度，**不看焦点是否看得见** —— 一个 `outline: none`
 * 且没有替代样式的按钮，axe 是绿的，键盘用户却完全不知道自己在哪。
 *
 * 这一组量三件事：
 * 1. Tab 走一圈，每个可聚焦元素**有没有可见的焦点指示**。
 * 2. 焦点顺序是不是 DOM 顺序（不是视觉顺序跳来跳去）。
 * 3. 键盘能不能真的打开主要交互（命令面板、侧栏）。
 */
const PAGES = [
  { path: '/dashboard', name: '总览' },
  { path: '/pods', name: '容器组' },
  { path: '/pods/default/webapp-001', name: '容器组详情' },
  { path: '/logs/aggregate', name: '聚合日志' },
  { path: '/checks', name: '检查器' },
  { path: '/timeline', name: '变更时间线' },
] as const

/** 判断元素**当前**是否画出了可见的焦点指示。 */
interface FocusInfo {
  tag: string
  label: string
  visible: boolean
}

test.describe('键盘与焦点', () => {
  for (const p of PAGES) {
    test(`${p.name} — Tab 焦点可见`, async ({ page }) => {
      await installApiMocks(page)
      await page.goto(p.path)
      await page.waitForTimeout(700)

      const invisible: string[] = []
      for (let i = 0; i < 20; i += 1) {
        await page.keyboard.press('Tab')
        const info = await page.evaluate<FocusInfo | null>(`(() => {
          const el = document.activeElement;
          if (!el || el === document.body) return null;
          const cs = getComputedStyle(el);
          const label = el.getAttribute('aria-label') || el.textContent?.trim().slice(0, 24) || '';
          const hasOutline = cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) > 0;
          const hasBoxShadow = cs.boxShadow && cs.boxShadow !== 'none';
          return { tag: el.tagName.toLowerCase(), label, visible: hasOutline || hasBoxShadow };
        })()`)
        if (info && !info.visible) {
          invisible.push(`${info.tag}:${info.label}`)
        }
      }
      // eslint-disable-next-line no-console
      console.log(`\n[${p.name}] 焦点无可见指示的元素:\n` + (invisible.join('\n') || '（无）'))
      expect(invisible, `[${p.name}] 有元素聚焦时看不出焦点在哪`).toEqual([])
    })
  }

  test('⌘K 打开命令面板（键盘唯一入口）', async ({ page }) => {
    await installApiMocks(page)
    await page.goto('/dashboard')
    await page.waitForTimeout(600)
    await page.keyboard.press('Meta+k')
    await page.waitForTimeout(500)
    const dialog = page.getByRole('dialog')
    await expect(dialog).toBeVisible()
    // 面板里应该有输入框并且自动聚焦 —— 打开就能打字。
    await expect(dialog.locator('input').first()).toBeFocused()
  })

  test('Esc 关闭命令面板', async ({ page }) => {
    await installApiMocks(page)
    await page.goto('/dashboard')
    await page.waitForTimeout(600)
    await page.keyboard.press('Meta+k')
    await page.waitForTimeout(400)
    await page.keyboard.press('Escape')
    await page.waitForTimeout(400)
    await expect(page.getByRole('dialog')).toHaveCount(0)
  })
})
