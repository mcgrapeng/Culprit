/**
 * 服务端取证 —— 真实后端 + 真实假集群 + 真实假模型。
 *
 * ## 为什么这条必须在真实栈里
 *
 * 服务端取证的全部要点都在**后端**：后端自己去集群取、取回来的行走同一条
 * 净化链路、然后作为一段独立的证据进 prompt。用 `page.route()` mock 掉
 * `/api/v1/ai/analyze` 的话，这些一律测不到 —— mock 只会把请求原样回给
 * 浏览器。
 *
 * 所以这条走完整的栈：
 *
 * - **假 apiserver**（`fake-apiserver.js`）—— 真的有 Pod、真的有日志；
 * - **真后端** —— 真的去读集群、真的净化、真的造 prompt；
 * - **假模型**（`fake-model.js`）—— 真的收到那段 prompt。
 *
 * ## 断言的对象
 *
 * **到达模型的那份 payload**，不是浏览器「以为自己发了什么」。取证的价值
 * 全在「后端自己取」这件事上 —— 只有模型收到的那一段能证明它。
 */
import { test, expect } from '@playwright/test'
import { FAKE_MODEL_PORT } from './_cluster-env'

/** 到达模型的请求（假模型把它记下来了）。 */
async function receivedRequests(): Promise<{ path: string; body: string }[]> {
  const res = await fetch(`http://127.0.0.1:${FAKE_MODEL_PORT}/v1/received`)
  const json = await res.json()
  return json.received ?? []
}

/** 最近一次真正发给模型的 chat 请求里的 user 消息。 */
async function lastUserMessage(): Promise<string> {
  const all = await receivedRequests()
  const chats = all.filter((r) => r.path.endsWith('/chat/completions'))
  if (!chats.length) throw new Error('the model server received no chat request')
  const parsed = JSON.parse(chats[chats.length - 1].body)
  const user = (parsed.messages ?? []).find((m: { role: string }) => m.role === 'user')
  return String(user?.content ?? '')
}

/**
 * 找一个有日志的 Pod，并打开它的日志面板。
 *
 * **Pod 名不写死**：假集群的 Pod 名带集群前缀（`prod-pod-a`），而它随
 * 集群变 —— 写死就是一条会随环境漂移的测试。
 */
async function openLogPanel(page: import('@playwright/test').Page, request: any) {
  const pods = await (await request.get('/api/v1/pods?namespace=_all')).json() as any
  const candidates = (pods.items as any[]).filter((p: any) => (p.containers ?? []).length > 0)
  for (const p of candidates.slice(0, 6)) {
    await page.goto(`/pods/${p.namespace}/${p.name}`)
    await page.waitForTimeout(2500)
    const tab = page.getByRole('tab', { name: '日志' })
    if (await tab.count()) {
      await tab.click()
      await page.waitForTimeout(1500)
      return p
    }
  }
  throw new Error('no pod with a log tab was found')
}

test.describe('AI 服务端取证', () => {
  test('后端自己去集群取证据，那段证据真的到了模型', async ({ page, request }) => {
    const pod = await openLogPanel(page, request)
    expect(pod).toBeTruthy()

    await page.getByRole('button', { name: /AI 分析|AI Analyze/ }).click()
    await expect(page.locator('#ai-analyze-question')).toBeVisible()

    // 打开取证，给一个条件。
    await page.getByRole('button', { name: /服务端取证|Server-side retrieval/ }).click()
    await page.locator('#ai-retrieval-query').fill('level:err')

    await page.getByRole('button', { name: '分析', exact: true }).click()

    // 等答案出来。
    await expect(page.getByText(/Fake model answer/)).toBeVisible({ timeout: 30_000 })

    // 模型收到的那一段里，有取证的证据头。
    const prompt = await lastUserMessage()
    expect(prompt).toContain('# Retrieved evidence')
    // 而取回的日志行真的在里面 —— 后端自己去集群读了。
    expect(prompt).toContain('## Retrieved logs')

    // 面板上看到的答案里也回显了它（假模型把那段回显出来）。
    await expect(page.getByText(/retrieval-seen/)).toBeVisible()
  })

  test('默认不取证 —— 请求里没有那段', async ({ page, request }) => {
    await openLogPanel(page, request)

    await page.getByRole('button', { name: /AI 分析|AI Analyze/ }).click()
    await expect(page.locator('#ai-analyze-question')).toBeVisible()
    await page.getByRole('button', { name: '分析', exact: true }).click()

    await expect(page.getByText(/Fake model answer/)).toBeVisible({ timeout: 30_000 })

    const prompt = await lastUserMessage()
    expect(prompt).not.toContain('# Retrieved evidence')
  })

  test('取证的证据与屏幕上的那段是分开的两个坐标系', async ({ page, request }) => {
    await openLogPanel(page, request)

    await page.getByRole('button', { name: /AI 分析|AI Analyze/ }).click()
    await expect(page.locator('#ai-analyze-question')).toBeVisible()

    await page.getByRole('button', { name: /服务端取证|Server-side retrieval/ }).click()
    await page.locator('#ai-retrieval-query').fill('level:err')
    await page.getByRole('button', { name: '分析', exact: true }).click()

    await expect(page.getByText(/Fake model answer/)).toBeVisible({ timeout: 30_000 })

    const prompt = await lastUserMessage()
    // 取证的那段自己说明了「行号与角标不是一套」—— 混排会让角标指错行。
    expect(prompt).toContain('do not match the citation markers')
  })
})
