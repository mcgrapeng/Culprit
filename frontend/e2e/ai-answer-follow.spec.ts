/**
 * 答案流式长出来时，视线跟着走 —— 真实浏览器里的验证。
 *
 * ## 为什么这条必须在真实浏览器里
 *
 * 单测（`AIPanelFollow.spec.ts`）用 happy-dom，而 happy-dom **没有布局**
 * —— `scrollHeight` 与 `clientHeight` 都要靠 `Object.defineProperty` 造出来。
 * 而这个缺陷的全部要害就在布局上：
 *
 *   - 「离底部多远」要真的尺寸才有意义；
 *   - 「内容长高时浏览器把 `scrollTop` 留在原处」这个行为，happy-dom 根本
 *     不模拟（真实浏览器会）。
 *
 * 所以单测能锁住**逻辑**，锁不住**这个缺陷本身**。这条在真浏览器里量。
 *
 * ## 缺陷的活体
 *
 * AI 面板那块滚动区原来**完全没有跟随逻辑** —— `scrollTop` 一动不动。答案
 * 是一段几十秒里不断变长的文本，于是模型写出来的每一段都堆在折线以下：读
 * 者盯着一个不动的屏幕，直到流结束才发现下面已经有一整篇答案。而答案常常
 * 比面板高好几倍 —— **不滚到底就等于没读**。
 *
 * ## 为什么 mock 必须是真的分批的
 *
 * `route.fulfill()` 是一次性响应：浏览器把整个 body 读完，SSE 帧在几毫秒内
 * 全部到达 —— 于是「答案在断言之间变长」这件事**根本没有发生**，测到的是
 * 「答案存在」，不是「答案长出来的时候视线跟着走」。
 *
 * 所以这条起一个真实的 HTTP 服务器，分批写 SSE 帧（真 socket、真分块）。
 * 面板的 `analyzeStream` 走的是 fetch + ReadableStream，分块的 body 会被
 * 逐块消费 —— 于是答案真的在请求还在飞的时候长出来。
 */
import { test, expect } from '@playwright/test'
import http from 'node:http'
import type { AddressInfo } from 'node:net'
import { installApiMocks } from './_fixtures'

/**
 * 一个分批吐 SSE 的本地服务器。
 *
 * 每一帧之间隔一段时间，让「答案在长」这件事有观察窗口。
 */
function startSlowStream(chunks: string[], delayMs = 120): Promise<{ url: string; close: () => void }> {
  const server = http.createServer((req, res) => {
    res.writeHead(200, {
      'Content-Type': 'text/event-stream',
      'Cache-Control': 'no-cache',
      Connection: 'keep-alive',
    })
    let i = 0
    const timer = setInterval(() => {
      if (i >= chunks.length) {
        clearInterval(timer)
        res.write('event: done\ndata: [DONE]\n\n')
        res.end()
        return
      }
      res.write(`event: delta\ndata: ${JSON.stringify({ text: chunks[i] })}\n\n`)
      i++
    }, delayMs)
    res.on('close', () => clearInterval(timer))
  })
  return new Promise((resolve) => {
    server.listen(0, '127.0.0.1', () => {
      const port = (server.address() as AddressInfo).port
      resolve({
        url: `http://127.0.0.1:${port}/stream`,
        close: () => server.close(),
      })
    })
  })
}

/** 一份比面板高好几倍的答案。 */
function longAnswerChunks(count = 40): string[] {
  return Array.from({ length: count }, (_, i) =>
    `## Section ${i + 1}\n\n` +
    `Paragraph ${i + 1} with enough words to take real vertical space on screen. ` +
    `More words here so the block is not a single line.\n\n- bullet one\n- bullet two\n\n`,
  )
}

test.describe('AI 答案的滚动跟随', () => {
  test('答案流式长出来时，视线跟着走（读者不用手动拖到底）', async ({ page }) => {
    await installApiMocks(page)

    const chunks = longAnswerChunks()
    chunks.push('\n\nTHE FINAL LINE OF THE ANSWER.')
    const server = await startSlowStream(chunks)
    try {
      await page.route(/\/api\/v1\/ai\/analyze\/.*/, (route) =>
        route.continue({ url: server.url }),
      )

      await page.goto('/pods/default/webapp-001')
      await expect(page.getByText('service ready')).toBeVisible({ timeout: 10_000 })

      await page.getByRole('button', { name: /AI 分析|AI Analyze/ }).click()
      await expect(page.locator('#ai-analyze-question')).toBeVisible()
      await page.getByRole('button', { name: '分析', exact: true }).click()

      const scroller = page.locator('[role="dialog"] .flex-1.overflow-auto')
      await expect(scroller).toBeVisible()

      // 前提：答案确实超出一屏（否则「跟着走」这句话是空的）。
      await expect
        .poll(async () => scroller.evaluate((el) => el.scrollHeight > el.clientHeight * 2), { timeout: 20_000 })
        .toBe(true)

      // **核心断言**：答案在长，而滚动位置跟到底 —— 读者看到的是正在写的
      // 那一段，而不是停在最上面。
      await expect
        .poll(
          async () =>
            scroller.evaluate(
              (el) => el.scrollTop + el.clientHeight >= el.scrollHeight - 20,
            ),
          { timeout: 20_000 },
        )
        .toBe(true)

      // 最后一句话在视口里 —— 读者读到了答案的末尾。
      await expect(scroller.getByText('THE FINAL LINE OF THE ANSWER.')).toBeInViewport()
    } finally {
      server.close()
    }
  })

  test('读者自己往上滚之后，跟随断开 —— 内容继续长但不抢他的位置', async ({ page }) => {
    await installApiMocks(page)

    const server = await startSlowStream(longAnswerChunks(60))
    try {
      await page.route(/\/api\/v1\/ai\/analyze\/.*/, (route) =>
        route.continue({ url: server.url }),
      )

      await page.goto('/pods/default/webapp-001')
      await expect(page.getByText('service ready')).toBeVisible({ timeout: 10_000 })

      await page.getByRole('button', { name: /AI 分析|AI Analyze/ }).click()
      await expect(page.locator('#ai-analyze-question')).toBeVisible()
      await page.getByRole('button', { name: '分析', exact: true }).click()

      const scroller = page.locator('[role="dialog"] .flex-1.overflow-auto')
      await expect(scroller).toBeVisible()

      // 等答案长到足够长（读者滚得动）。
      await expect
        .poll(async () => scroller.evaluate((el) => el.scrollHeight > el.clientHeight * 3), { timeout: 25_000 })
        .toBe(true)

      // 读者滚回上面去读某一段。
      await scroller.evaluate((el) => { el.scrollTop = 0 })
      await page.waitForTimeout(400)

      // 断开的信号要给出来 —— 读者需要一个回到正在写的那一段的出口。
      await expect(page.getByRole('button', { name: '跳到最新' })).toBeVisible({ timeout: 10_000 })

      // 位置留着：他读的是上面那一段，不该被拽到底下。
      await page.waitForTimeout(600)
      const top = await scroller.evaluate((el) => el.scrollTop)
      expect(top).toBeLessThan(50)
    } finally {
      server.close()
    }
  })

  test('「跳到最新」把读者带回正在写的那一段', async ({ page }) => {
    await installApiMocks(page)

    const server = await startSlowStream(longAnswerChunks(60))
    try {
      await page.route(/\/api\/v1\/ai\/analyze\/.*/, (route) =>
        route.continue({ url: server.url }),
      )

      await page.goto('/pods/default/webapp-001')
      await expect(page.getByText('service ready')).toBeVisible({ timeout: 10_000 })

      await page.getByRole('button', { name: /AI 分析|AI Analyze/ }).click()
      await expect(page.locator('#ai-analyze-question')).toBeVisible()
      await page.getByRole('button', { name: '分析', exact: true }).click()

      const scroller = page.locator('[role="dialog"] .flex-1.overflow-auto')
      await expect(scroller).toBeVisible()
      await expect
        .poll(async () => scroller.evaluate((el) => el.scrollHeight > el.clientHeight * 3), { timeout: 25_000 })
        .toBe(true)

      // 读者滚回上面。
      await scroller.evaluate((el) => { el.scrollTop = 0 })
      await expect(page.getByRole('button', { name: '跳到最新' })).toBeVisible({ timeout: 10_000 })

      // 点它：回到正在写的那一段。
      await page.getByRole('button', { name: '跳到最新' }).click()
      await expect
        .poll(
          async () =>
            scroller.evaluate(
              (el) => el.scrollTop + el.clientHeight >= el.scrollHeight - 20,
            ),
          { timeout: 10_000 },
        )
        .toBe(true)
    } finally {
      server.close()
    }
  })
})
