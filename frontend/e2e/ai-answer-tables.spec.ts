import http from 'node:http'
import type { AddressInfo } from 'node:net'
import { test, expect } from '@playwright/test'
import { installApiMocks } from './_fixtures'

/**
 * AI 回答里的 Markdown 表格渲染成真表格 —— 真实浏览器里的验证。
 *
 * 这一组测两件事：
 *
 * 1. **表格真的是表格。** 模型写 `| Pod | 重启 |`，读者要看到的是一张有表头、
 *    有行列对齐的表，不是一坨竖线字符（在支持之前，屏幕上就是后者）。
 * 2. **「没有 HTML 字符串」这条安全契约没有被破坏。** 表格是新加的块类型，
 *    若为了省事走 `innerHTML` / `v-html`，就会把模型输出里的 `<img onerror>`
 *    变成真实元素 —— 这里是拿真 DOM 验，不是只看源码里没有 `v-html` 字样。
 */
function startStream(text: string): Promise<{ url: string; close: () => void }> {
  const server = http.createServer((_req, res) => {
    res.writeHead(200, {
      'Content-Type': 'text/event-stream',
      'Cache-Control': 'no-cache',
      Connection: 'keep-alive',
    })
    res.write(`event: delta\ndata: ${JSON.stringify({ text })}\n\n`)
    res.write('event: done\ndata: [DONE]\n\n')
    res.end()
  })
  const { promise, resolve } = Promise.withResolvers<{ url: string; close: () => void }>()
  server.listen(0, '127.0.0.1', () => {
    const port = (server.address() as AddressInfo).port
    resolve({
      url: `http://127.0.0.1:${port}/stream`,
      close: () => server.close(),
    })
  })
  return promise
}

async function askForAnswer(page: import('@playwright/test').Page, text: string) {
  await installApiMocks(page)
  const server = await startStream(text)
  try {
    await page.route(/\/api\/v1\/ai\/analyze\/.*/, (route) =>
      route.continue({ url: server.url }),
    )
    await page.goto('/pods/default/webapp-001')
    await expect(page.getByText('service ready')).toBeVisible({ timeout: 10_000 })
    await page.getByRole('button', { name: /AI 分析|AI Analyze/ }).click()
    await expect(page.locator('#ai-analyze-question')).toBeVisible()
    await page.getByRole('button', { name: '分析', exact: true }).click()
    await page.unroute(/\/api\/v1\/ai\/analyze\/.*/)
    await server.close()
  } catch (e) {
    server.close()
    throw e
  }
}

const TABLE_ANSWER = [
  '以下是当前 Pod 的状态：',
  '',
  '| Pod | 重启 | 状态 |',
  '| :--- | ---: | :---: |',
  '| webapp-001 | 3 | **Running** |',
  '| `webapp-002` | 0 | Pending |',
  '',
  '结论如上。',
].join('\n')

test.describe('AI 答案里的表格', () => {
  test('模型写的表格渲染成真正的 <table>，而不是一坨竖线', async ({ page }) => {
    await askForAnswer(page, TABLE_ANSWER)

    const table = page.locator('[role="dialog"] table').last()
    await expect(table).toBeVisible({ timeout: 15_000 })

    await expect(table.locator('thead th')).toHaveText(['Pod', '重启', '状态'])
    const rows = table.locator('tbody tr')
    await expect(rows).toHaveCount(2)
    await expect(rows.nth(0).locator('td').nth(1)).toContainText('3')
    await expect(rows.nth(0).locator('td').nth(2).locator('strong')).toHaveText('Running')
    await expect(rows.nth(1).locator('td').nth(0).locator('code')).toHaveText('webapp-002')

    // 表里不该再出现没解析掉的管道符拼成的段落。
    const dialog = page.locator('[role="dialog"]')
    await expect(dialog).not.toContainText('| :--- |')
  })

  test('表格单元格里的恶意标签不会变成真实元素（零 v-html）', async ({ page }) => {
    await askForAnswer(
      page,
      '| 日志 |\n|---|\n| <img src=x onerror="window.__pwned=1"> |\n| [点](javascript:window.__pwned=1) |',
    )

    const table = page.locator('[role="dialog"] table').last()
    await expect(table).toBeVisible({ timeout: 15_000 })
    await expect(table.locator('td').first()).toContainText('<img src=x')

    expect(await table.locator('img').count()).toBe(0)
    expect(await table.locator('a').count()).toBe(0)
    expect(await page.evaluate(() => (window as unknown as { __pwned?: number }).__pwned)).toBeUndefined()
  })
})
