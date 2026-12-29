/**
 * 窗口上界（`until`）进 AI 范围声明 —— 端到端。
 *
 * 单测钉住了 `buildLogScope` 这个纯函数，也钉住了 `LogViewer` 会把
 * `until` prop 交给它。但中间还有一段：Pod 详情页把 `LogViewer` 发出的
 * scope 拼进 AI 请求的 body。这段路以前是断的 —— `until` 在 `LogViewer`
 * 那一层就没了。
 *
 * **为什么这条要有一个端到端的用例**：这个缺陷的形态是「少说一句」。
 * 面板照常打开、照常能提问、答案照常有引用角标 —— 每一处单看都是绿的。
 * 唯一的症状是模型把一个几小时前就结束的窗口当成一直延续到此刻的
 * 窗口，而**没有任何一条断言会红**，除非有一条断言直接看请求 body 里的
 * `scope`。
 *
 * 所以这里不测「面板能打开」，而是**截获真实发出的那个请求**，看它的
 * `scope` 里有没有那个上界。
 */
import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { installApiMocks } from './_fixtures'

async function openLogs(page: Page) {
  await installApiMocks(page)
  await page.goto('/pods/default/webapp-001')
  await expect(page.getByText('service ready')).toBeVisible({ timeout: 10_000 })
}

/** 打开 AI 面板并提交一次，返回那次请求的 body。 */
async function submittedScope(page: Page): Promise<string> {
  await page.route(/\/api\/v1\/ai\/analyze\/.*/, (route) =>
    route.fulfill({
      status: 200,
      contentType: 'text/event-stream',
      body: 'event: delta\ndata: {"text":"ok"}\n\nevent: done\ndata: [DONE]\n\n',
    }),
  )
  await page.getByRole('button', { name: /AI 分析|AI Analyze/ }).click()
  await expect(page.locator('#ai-analyze-question')).toBeVisible()

  // 等待器必须在点击**之前**注册 —— 请求在点击那一刻就发出去了。
  const sent = page.waitForRequest(
    (r) => r.url().includes('/api/v1/ai/analyze/'),
    { timeout: 10_000 },
  )
  await page.getByRole('button', { name: '分析', exact: true }).click()
  const body = JSON.parse((await sent).postData() ?? '{}')
  return String(body.scope ?? '')
}

test.describe('窗口上界进 AI 范围声明', () => {
  test('读者设了截止时间，那次请求的 scope 里就有 until=', async ({ page }) => {
    await openLogs(page)

    // 打开「截止时间」弹层，填一个时刻，应用。
    //
    // 弹层是 `datetime-local` 输入，收的是**本地时间**（`toLocalInput`
    // 的形状 `YYYY-MM-DDTHH:mm`），应用时按本地时间解析再转成 ISO ——
    // 所以期望值得在测试里用同一个算法算出来，不能写死一个 UTC 串。
    const local = '2024-01-01T00:00'
    const expectedIso = new Date(local).toISOString()

    await page.getByRole('button', { name: '截止时间' }).click()
    await page.getByLabel('截止时间（本地时间）').fill(local)
    await page.getByRole('button', { name: '应用' }).click()

    // 按钮上的文字从「至今」变成那个时刻 —— 上界真的生效了。
    await expect(page.getByRole('button', { name: /截止时间/ })).not.toHaveText(/至今/)

    const scope = await submittedScope(page)
    expect(scope, 'scope 里没有窗口上界').toContain(`until=${expectedIso}`)
    // 上界必须是完整的时间戳，不能是被截断的半个。
    expect(scope).not.toMatch(/until=2024-01(?!-01T)/)
  })

  test('没设截止时间时，scope 里没有 until=（读到最新不是一个上界事实）', async ({ page }) => {
    await openLogs(page)
    const scope = await submittedScope(page)
    expect(scope).not.toContain('until=')
  })

  test('面板上读到的范围与发给模型的范围是同一句', async ({ page }) => {
    await openLogs(page)

    const local = '2024-01-01T00:00'
    const expectedIso = new Date(local).toISOString()

    await page.getByRole('button', { name: '截止时间' }).click()
    await page.getByLabel('截止时间（本地时间）').fill(local)
    await page.getByRole('button', { name: '应用' }).click()

    // 打开面板**一次** —— 面板开着的时候改过滤会刷新片段，但这里改的是
    // 窗口，片段照旧，面板里显示的范围声明应该跟着变。
    await page.route(/\/api\/v1\/ai\/analyze\/.*/, (route) =>
      route.fulfill({
        status: 200,
        contentType: 'text/event-stream',
        body: 'event: delta\ndata: {"text":"ok"}\n\nevent: done\ndata: [DONE]\n\n',
      }),
    )
    await page.getByRole('button', { name: /AI 分析|AI Analyze/ }).click()
    await expect(page.locator('#ai-analyze-question')).toBeVisible()

    // 面板把范围声明显示给读者（`ai.scopeLabel`）。读者看到的和模型收到的
    // 必须是同一句 —— 那是 PRODUCT.md 的原则 2：不说清范围就是把子集当成
    // 整体。
    const scopeText = page.getByText(/范围/).first()
    await expect(scopeText).toContainText(`until=${expectedIso}`)

    // 而模型收到的那一句，就是读者看到的这一句。
    const sent = page.waitForRequest(
      (r) => r.url().includes('/api/v1/ai/analyze/'),
      { timeout: 10_000 },
    )
    await page.getByRole('button', { name: '分析', exact: true }).click()
    const body = JSON.parse((await sent).postData() ?? '{}')
    expect(String(body.scope)).toContain(`until=${expectedIso}`)
  })
})
