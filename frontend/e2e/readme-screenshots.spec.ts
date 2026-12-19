/**
 * Capture the README screenshots.
 *
 * Runs against the dev server with the SAME `page.route()` fixtures the e2e
 * suite uses (`_fixtures.ts`), so the pages render the fixture cluster the
 * audit was written against (287 pods, 25 warnings, 21,320 restarts).
 *
 * Why fixtures and not a live cluster: these images are committed to a public
 * repo. A real capture publishes the operator's namespace names, node
 * hostnames, pod IPs and model endpoint — the first version of these
 * screenshots did exactly that, and it is not reversible once pushed.
 *
 * The one thing that is NOT a fixture is the answer text: it is written here
 * rather than fetched, because the model's wording changes every run and a
 * README screenshot has to stay true to what the product renders.
 *
 * Both languages are captured (`SHOT_LOCALES=zh-CN,en-US`). The Chinese
 * images are not a translation of the English ones in this part of the
 * product: the sidebar labels are Chinese, so they fall back to Songti SC
 * instead of the didone, and the unified naming reads 容器组 / 入口 / 变更
 * rather than Pods / Ingress / Changes. That difference is the whole reason
 * the Chinese interface exists, and the English shots cannot show it.
 *
 *   node_modules/.bin/playwright test --config=playwright.shot.config.ts
 *
 * Then convert to JPEG (GitHub serves them fine either way, but the PNGs are
 * ~3× the size for no visible gain at README width):
 *
 *   for f in /tmp/readme-shots/*.png; do
 *     sips -Z 1440 -s format jpeg -s formatOptions 80 "$f" \
 *       --out "../assets/screenshots/$(basename "${f%.png}").jpeg"
 *   done
 */
import { chromium, test, type Page } from '@playwright/test'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { installApiMocks } from './_fixtures'

const OUT = resolve(process.env.SHOT_OUT ?? '/tmp/readme-shots')
const BASE = process.env.SHOOT_BASE ?? 'http://127.0.0.1:7003'
mkdirSync(OUT, { recursive: true })

/**
 * The locales to capture, and the suffix each one's files carry.
 *
 * The English shots keep their bare names (`dashboard-dark.jpeg`) because
 * they are the ones the README has always linked to; the Chinese ones are
 * suffixed so the two sets can live side by side in one directory.
 */
const LOCALES = (process.env.SHOT_LOCALES ?? 'en-US,zh-CN')
  .split(',')
  .map((l) => l.trim())
  .filter(Boolean)
  .map((l) => ({ locale: l, suffix: l === 'en-US' ? '' : '-zh' }))


/**
 * An answer in the shape the backend returns, quoting lines the fixture log
 * panel actually holds — which is what lets the citation badges resolve to
 * real line numbers instead of rendering as plain text.
 */
const ANSWER = [
  '## Root cause', '',
  'The container is being **OOMKilled**. RSS reached the 512 MiB limit at',
  '17:42:08, the kernel sent SIGKILL (exit 137), and Kubernetes restarted it',
  '21,320 times in the last five minutes. The pod still reports `Running`',
  'because that is the phase of the *last* container state.',
  '', '## Evidence', '', '```text',
  'connection refused', 'retry failed', 'giving up', '```',
  '', '## Suggested fix', '',
  '1. Raise `memory.limit` to 768 MiB in the Helm values, or',
  '2. Drop WAL retention from 24h to 6h in the ingester config, or',
  '3. Shard the tenant across 3 replicas.',
].join('\n')

/**
 * The same answer in Chinese.
 *
 * A Chinese-UI screenshot with an English answer body would show a panel that
 * says 「AI 日志分析」 and then answers in English — a product that does not
 * exist. The cited lines stay in English because they are literal lines of
 * the fixture log, and a Chinese rewrite of `connection refused` would not
 * match the log the citation badges point into.
 */
const ANSWER_ZH = [
  '## 根因', '',
  '容器被 **OOMKilled**。RSS 在 17:42:08 达到 512 MiB 上限，内核发出 SIGKILL',
  '（退出码 137），Kubernetes 在最近五分钟内重启了它 21,320 次。Pod 仍然显示',
  '`Running`，因为那是**最后一次**容器状态所处的阶段。',
  '', '## 证据', '', '```text',
  'connection refused', 'retry failed', 'giving up', '```',
  '', '## 建议的修复', '',
  '1. 把 Helm values 里的 `memory.limit` 提高到 768 MiB，或者',
  '2. 把 ingester 配置里的 WAL 保留时间从 24 小时降到 6 小时，或者',
  '3. 把这个租户分片到 3 个副本上。',
].join('\n')

const browser = await chromium.launch()

async function open(url: string, scheme: 'dark' | 'light', locale: string) {
  const ctx = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 2,
    colorScheme: scheme,
    locale,
  })
  const page = await ctx.newPage()
  await installApiMocks(page)
  // The shared fixture answers the SSE stream with an empty body, which the
  // browser reads as EOF, so every mocked page shows "Log stream disconnected".
  // A README screenshot has to show the product as it runs: the stream answers
  // with the heartbeat the backend sends (`event: ping`, routes/logs.py) and
  // the log panel reports itself live.
  await page.route(/\/api\/v1\/pods\/.*\/logs\/stream/, (route) =>
    route.fulfill({
      status: 200,
      headers: { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache' },
      body: 'event: ping\ndata: \n\n',
    }),
  )
  await page.addInitScript(
    ({ t, l }) => {
      localStorage.setItem('culprit.theme-mode', t)
      // `resolveInitialLocale()` reads the browser locale first, and only
      // falls back to this key. Setting both means the shot does not depend
      // on which one the app happens to consult first.
      localStorage.setItem('culprit.locale', l)
    },
    { t: scheme, l: locale },
  )
  await page.goto(BASE + url, { waitUntil: 'networkidle', timeout: 45_000 })
  await page.waitForTimeout(1500)
  return { ctx, page }
}

async function shot(
  name: string, url: string, scheme: 'dark' | 'light' = 'dark',
  locale = 'en-US',
  prep?: (page: Page) => Promise<void>,
) {
  const { ctx, page } = await open(url, scheme, locale)
  if (prep) await prep(page)
  // Park the pointer mid-content: the rail hover-expands over the page, and a
  // screenshot taken with it open hides the thing being shown.
  await page.mouse.move(720, 450)
  await page.waitForTimeout(700)
  await page.screenshot({ path: `${OUT}/${name}.png` })
  await ctx.close()
  console.log('shot', name)
}

/**
 * The strings the pod-detail shots have to click, per locale.
 *
 * The English shots select by English text; the Chinese ones select by the
 * Chinese text. The aria-label of the AI button is "AI analysis" in English
 * and "AI 分析" in Chinese, so the `*="naly"` substring that works for the
 * first matches nothing in the second.
 */
const UI = {
  'en-US': { analyze: /Analyze/, newQuestion: 'New question', answer: ANSWER },
  'zh-CN': { analyze: /分析/, newQuestion: '新问题', answer: ANSWER_ZH },
} as const

test('readme screenshots', async () => {
  test.setTimeout(240_000)

  for (const { locale, suffix } of LOCALES) {
    const ui = UI[locale as keyof typeof UI]
    if (!ui) continue

    await shot(`dashboard${suffix}-dark`, '/dashboard', 'dark', locale)
    await shot(`dashboard${suffix}-light`, '/dashboard', 'light', locale)
    await shot(`checks${suffix}-dark`, '/checks', 'dark', locale)
    await shot(`timeline${suffix}-dark`, '/timeline', 'dark', locale)
    await shot(
      `aggregate-logs${suffix}-dark`,
      '/logs/aggregate?kind=Deployment&namespace=default&name=webapp',
      'dark',
      locale,
    )

    await shot(`palette${suffix}-dark`, '/dashboard', 'dark', locale, async (page) => {
      await page.keyboard.press('Meta+k')
      await page.waitForTimeout(700)
    })

    // Pod detail: the log-first stage, with the AI panel docked beside the logs.
    // That pairing IS the product, so the screenshot has to show both at once.
    // `disclosure-dark` is the panel before anything is sent (it shows the exact
    // excerpt and where it goes); `diagnosis-dark` is the answer that comes back.
    await shot(
      `disclosure${suffix}-dark`,
      '/pods/default/webapp-001',
      'dark',
      locale,
      async (page) => {
        await page.locator('main button[aria-label*="AI"]').first().click({ force: true })
        await page.waitForTimeout(1500)
      },
    )

    await shot(
      `diagnosis${suffix}-dark`,
      '/pods/default/webapp-001',
      'dark',
      locale,
      async (page) => {
        await page.route(/\/api\/v1\/ai\/analyze\/.*/, (route) =>
          route.fulfill({
            status: 200,
            // 分析现在走 SSE（analyzeStream）：mock 必须说同一种语言，否则
            // 读不到 done 帧，loading 永远不结束。
            contentType: 'text/event-stream',
            body: [
              ...ui.answer.split('\n').map((line) =>
                `event: delta\ndata: ${JSON.stringify({ text: line + '\n' })}\n\n`),
              'event: done\ndata: [DONE]\n\n',
            ].join(''),
          }))
        await page.locator('main button[aria-label*="AI"]').first().click({ force: true })
        await page.waitForTimeout(1200)
        await page.getByRole('button', { name: ui.analyze }).last().click()
        // "New question" only renders once the answer has finished.
        await page.getByRole('button', { name: ui.newQuestion }).waitFor({ timeout: 30_000 })
        await page.waitForTimeout(800)
        await page.locator('div[aria-live="polite"][aria-busy]').scrollIntoViewIfNeeded()
        await page.waitForTimeout(500)
      },
    )
  }

  await browser.close()
})
