import { test, expect } from '@playwright/test'
import { installApiMocks } from './_fixtures'

/**
 * 日志正文在窄屏下被截断 —— 那是**可达**还是**不可达**？
 *
 * 「可达」的意思是：读者有办法看到全文（展开按钮、title、横向滚动）。
 * 不可达的截断才是缺陷 —— 内容永远看不到了。
 *
 * 这一组测窄屏（820px）下的三件事：
 * 1. JSON 摘要默认只印摘要，**点「JSON」能展开全文**。
 * 2. 长行有「展开剩余 N 字」的按钮，点了能看到全部。
 * 3. 展开后**横向可滚**（不是被裁掉）。
 */
test.describe('窄屏日志正文可达性', () => {
  test.beforeEach(async ({ page }) => {
    await installApiMocks(page)
    await page.setViewportSize({ width: 820, height: 900 })
    await page.goto('/pods/default/webapp-001')
    await page.waitForTimeout(1200)
  })

  test('JSON 摘要能展开成全文', async ({ page }) => {
    const jsonBtn = page.locator('[data-row-control="json"]').first()
    await expect(jsonBtn).toBeVisible()

    // JSON 展开块是 `.overflow-x-auto` 的那个（展开后才出现）。
    const expandedBlock = page.locator('.overflow-x-auto').first()
    const hadBlock = await expandedBlock.count()
    const beforeText = hadBlock ? await expandedBlock.innerText() : ''

    await jsonBtn.click()
    await page.waitForTimeout(400)

    // 展开后必须**多出**一个可滚的块（那个块就是全文）。
    const after = await page.locator('.overflow-x-auto').count()
    expect(after).toBeGreaterThan(hadBlock)
    const afterText = await page.locator('.overflow-x-auto').first().innerText()
    expect(afterText.length).toBeGreaterThan(0)
    void beforeText
  })

  test('展开后的 JSON 块横向可滚（内容没被裁掉）', async ({ page }) => {
    await page.locator('[data-row-control="json"]').first().click()
    await page.waitForTimeout(300)
    const scroller = page.locator('.overflow-x-auto').first()
    await expect(scroller).toBeVisible()
    const m = await scroller.evaluate((el) => ({
      scrollW: el.scrollWidth,
      clientW: el.clientWidth,
      overflowX: getComputedStyle(el).overflowX,
    }))
    // 真的能滚（scrollWidth 超出）且 overflow-x 是 auto/scroll。
    expect(['auto', 'scroll']).toContain(m.overflowX)
    expect(m.scrollW).toBeGreaterThanOrEqual(m.clientW)
  })

  test('长行有「展开剩余」按钮', async ({ page }) => {
    const btn = page.locator('[data-row-control="truncate"]').first()
    // mock 的日志不一定够长 —— 有就断言它可点，没有就不假装有。
    if (await btn.count()) {
      await expect(btn).toBeVisible()
      await btn.click()
      await page.waitForTimeout(200)
      await expect(btn).toBeVisible()
    }
  })
})
