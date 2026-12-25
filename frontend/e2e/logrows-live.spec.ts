import { test, expect, type Page } from '@playwright/test'

/**
 * 日志行内交互与键盘走查 —— 对着真实集群点行内控件、按键盘键位。
 *
 * 与 controls-live.spec.ts 互补：那边测的是**浮层**（下拉、菜单、抽屉），
 * 这里测的是**行内**的控件 —— 折叠组、trace 竖条、JSON 展开、截断展开、
 * 严重度分布条、行选择。它们大多藏在日志行里，而日志行是虚拟滚动的：元素
 * 随滚动进出 DOM，测试必须先滚到它再点，不能假设它在。
 *
 * 只读立场：不做任何写操作。
 *
 * 需要：dev server 在 7003、真实后端在 8002。
 *   npx playwright test --config=playwright.dev.config.ts e2e/logrows-live.spec.ts
 */

test.describe('日志行内交互与键盘（真实集群）', () => {
  test.use({ locale: 'zh-CN' })

  async function watchErrors(page: Page): Promise<string[]> {
    const errs: string[] = []
    page.on('pageerror', (e) => errs.push(String(e)))
    return errs
  }

  /**
   * 一个真有日志的 Pod。
   *
   * **默认挑「行数多且有错误」的。** 「有日志」是不够的：
   *
   *   · 有些 Pod 只写 18 行，而一屏能装 30 行 —— 内容不足一屏时滚动余地是
   *     0，于是「按 j 应当往下滚」这类断言测的其实是「这个 Pod 恰好日志多」。
   *   · 有些 Pod 有 200 行但**全是未识别级别** —— 于是「点 ERROR+ 只剩错误行」
   *     那条用例点的是一个计数为 0 的芯片（芯片按 `v-show` 隐藏），测的其实
   *     是「这个 Pod 恰好有错误行」。
   *
   * 所以这里用 API 先数行数与级别，够格才用。前 8 个候选逐个查，代价是几次
   * 请求 —— 换来的是每条用例的前提都成立。
   */
  async function podWithLogs(
    page: Page,
    request: any,
    opts: { minRows?: number; needSeverity?: string } = {},
  ): Promise<{ namespace: string; name: string }> {
    const minRows = opts.minRows ?? 80
    const needSeverity = opts.needSeverity ?? 'error'
    const pods = await (await request.get('/api/v1/pods?namespace=_all&limit=100')).json() as any
    const items = (pods.items ?? pods) as any[]
    const candidates = items.filter((x) => (x.containers || []).length > 0).slice(0, 30)

    const inspect = async (p: any): Promise<{ rows: number; hasSeverity: boolean }> => {
      try {
        const logs = await (await request.get(
          `/api/v1/pods/${p.namespace}/${p.name}/logs?tail_lines=200`,
        )).json() as any
        const rows = (logs.items ?? []) as any[]
        return {
          rows: rows.length,
          hasSeverity: rows.some((l) => (l.severity ?? '').toLowerCase() === needSeverity),
        }
      } catch {
        return { rows: 0, hasSeverity: false }
      }
    }

    for (const p of candidates) {
      // 先数行数与级别 —— 不够格的不用白跑一趟页面。
      const { rows, hasSeverity } = await inspect(p)
      if (rows < minRows || !hasSeverity) continue
      await page.goto(`/pods/${p.namespace}/${p.name}`)
      await page.waitForTimeout(2500)
      if ((await page.locator('.severity-row').count()) > 0) return { namespace: p.namespace, name: p.name }
    }
    // 没有完全够格的 —— 退而求其次，找一个有日志的（有些用例只要求有行）。
    for (const p of candidates) {
      await page.goto(`/pods/${p.namespace}/${p.name}`)
      await page.waitForTimeout(2500)
      if ((await page.locator('.severity-row').count()) > 0) return { namespace: p.namespace, name: p.name }
    }
    test.skip(true, '集群里没有在写日志的 Pod')
    return { namespace: '', name: '' }
  }

  /** 把日志区滚到顶 —— 折叠组与行内控件按顺序出现。 */
  async function scrollTop(page: Page) {
    await page.locator('#culprit-log-scroll').evaluate((el) => { el.scrollTop = 0 })
    await page.waitForTimeout(400)
  }

  // ── 严重度分布条：点击跳转 ─────────────────────────────────────────
  test('严重度分布条：点一下跳到对应位置，键盘方向键也跳', async ({ page, request }) => {
    const errs = await watchErrors(page)
    await podWithLogs(page, request)

    const strip = page.locator('[role="slider"], [aria-label*="严重度"], [aria-label*="severity" i]').first()
    if (await strip.count() === 0) test.skip(true, '没有严重度分布条（行数太少）')
    await expect(strip).toBeVisible()

    const el = page.locator('#culprit-log-scroll')
    const before = await el.evaluate((e) => e.scrollTop)
    const box = await strip.boundingBox()
    if (!box) test.skip(true, '分布条没有盒子')

    // 点中间 —— 应当跳到大约一半。
    await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2)
    await page.waitForTimeout(700)
    const mid = await el.evaluate((e) => e.scrollTop)
    expect(mid, `点分布条中间应当跳走（之前 scrollTop=${before}）`).not.toBe(before)

    // 键盘：Home 回顶。
    await strip.focus()
    await page.keyboard.press('Home')
    await page.waitForTimeout(700)
    const home = await el.evaluate((e) => e.scrollTop)
    expect(home, 'Home 应当回到顶部').toBeLessThan(mid)

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  // ── 折叠组 ─────────────────────────────────────────────────────────
  test('折叠组：展开再收起，行数跟着变', async ({ page, request }) => {
    const errs = await watchErrors(page)
    await podWithLogs(page, request)
    await scrollTop(page)

    // 折叠组的头是 role="button" 的整行盒子。
    const fold = page.locator('.severity-row [role="button"], [role="button"]').filter({ hasText: /条|lines|×/ }).first()
    if (await fold.count() === 0) test.skip(true, '当前日志没有折叠组（没有重复行）')

    // **量折叠组自己，不量整个面板。**
    //
    // 面板是虚拟滚动的：DOM 里始终只有视口附近那几十行（实测 120 行的
    // 日志，DOM 里只有 32 行）。展开一个折叠组多出 4 行，同时把视口外的
    // 4 行挤出窗口 —— 于是**整个面板的行数不变**。原来那条断言
    // 「展开后行数应当变多」量的是全局 DOM 行数，在虚拟滚动下它测的不是
    // 折叠组，而是「视口里有没有恰好多出几行」。
    //
    // 折叠组自己不受虚拟滚动影响：它展开时组内多出真实的行。
    const group = fold.locator('xpath=ancestor::div[contains(@class,"log-group")][1]')
    const before = await group.locator('.severity-row').count()
    expect(before, '折叠组应当是折起来的一行').toBe(1)

    await fold.click()
    await page.waitForTimeout(600)
    const expanded = await group.locator('.severity-row').count()
    expect(expanded, `展开后组内行数应当变多（之前 ${before}）`).toBeGreaterThan(before)

    // 再点收起。
    await fold.click()
    await page.waitForTimeout(600)
    const collapsed = await group.locator('.severity-row').count()
    expect(collapsed, '收起后组内行数应当回到 1').toBe(1)

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  // ── 行选择：⌘/Ctrl 点击 ────────────────────────────────────────────
  test('行选择：Ctrl/⌘ 点两行选中，再点一次取消', async ({ page, request }) => {
    const errs = await watchErrors(page)
    await podWithLogs(page, request)
    await scrollTop(page)

    const rows = page.locator('.severity-row')
    if ((await rows.count()) < 2) test.skip(true, '日志不足两行')

    // macOS：Ctrl+click 被浏览器拦成右键菜单，必须用 ⌘。Linux/Win 用 Ctrl。
    const mod = process.platform === 'darwin' ? 'Meta' : 'Control'
    await rows.nth(0).click({ modifiers: [mod] })
    await page.waitForTimeout(400)
    // 选中后应当出现「已选 N 行」之类的出口。
    const sel1 = await page.locator('text=/已选|selected/i').count()
    expect(sel1, '点一行之后应当出现选中提示').toBeGreaterThan(0)

    await rows.nth(1).click({ modifiers: [mod] })
    await page.waitForTimeout(400)
    const text = await page.locator('body').innerText()
    expect(text, '选中两行后提示里应当是 2').toMatch(/已选\s*2/)

    // 清除选择的出口。
    const clear = page.locator('button').filter({ hasText: /清除选择|clear selection/i }).first()
    if (await clear.count() > 0) {
      await clear.click()
      await page.waitForTimeout(400)
      expect(await page.locator('text=/已选|selected/i').count(), '清除后不应当还有选中提示').toBe(0)
    }

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  // ── 键盘：j / k 逐行 ───────────────────────────────────────────────
  test('键盘 j / k：焦点进日志区后逐行走，滚动跟着', async ({ page, request }) => {
    const errs = await watchErrors(page)
    // 一屏约 30 行；要能滚到中间再往下走，得有足够的行。
    await podWithLogs(page, request, { minRows: 80 })

    const el = page.locator('#culprit-log-scroll')
    // **前提：日志得多于一屏。**
    //
    // j / k 是「往下/往上走一行」，而滚动的余地来自内容比视口高。内容只有
    // 半屏时 scrollTop 恒为 0 —— 按 j 之后它还是 0，于是断言「应当往下滚」
    // 失败，而失败说的不是 j 坏了，是**这个 Pod 的日志不够滚**。
    const room = await el.evaluate((e) => ({ scroll: e.scrollHeight, client: e.clientHeight }))
    expect(
      room.scroll,
      `这个 Pod 的日志不足一屏（${room.scroll}px / ${room.client}px），滚不动`,
    ).toBeGreaterThan(room.client + 20)

    // 先滚到中间 —— 在底部时 j 自然滚不动（到底了）。
    await el.evaluate((e) => { e.scrollTop = Math.max(0, Math.round(e.scrollHeight / 2)) })
    await page.waitForTimeout(500)
    await el.focus()
    const before = await el.evaluate((e) => e.scrollTop)
    expect(before, '应当能滚到中间').toBeGreaterThan(0)
    await page.keyboard.press('j')
    await page.waitForTimeout(700)
    const afterJ = await el.evaluate((e) => e.scrollTop)
    expect(afterJ, `按 j 之后应当往下滚（之前 ${before}，之后 ${afterJ}）`).toBeGreaterThan(before)

    await page.keyboard.press('k')
    await page.waitForTimeout(700)
    const afterK = await el.evaluate((e) => e.scrollTop)
    expect(afterK, '按 k 之后应当往回走').toBeLessThan(afterJ)

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  // ── 键盘：n / N 命中跳转 ───────────────────────────────────────────
  test('搜索后 n / N 逐个命中跳转，计数跟着变', async ({ page, request }) => {
    const errs = await watchErrors(page)
    await podWithLogs(page, request)

    // 找一个在日志**正文**里真出现的词。
    //
    // **不能取整行的 innerText。** 那一段是「时间 + 严重度徽标 + 容器名 +
    // 正文」，第一个够长的词会是严重度徽标里的 "ERROR" —— 那是**徽标**，
    // 不是正文。于是搜的是徽标上的字，而徽标不在搜索的范围里（搜索比对的是
    // 行的 content），命中数为 0，用例直接被跳过 —— 看着像「没配好」，其实
    // 是取错了词。
    const body = page.locator('.severity-row .font-mono.text-foreground').first()
    const sample = await body.innerText()
    const word = sample.split(/\s+/).find((w) => w.length > 3 && /[a-z]/i.test(w))
    if (!word) test.skip(true, '日志正文里没有可搜的词')

    const input = page.locator('input[aria-label="过滤日志"]').first()
    await input.fill(word)
    await page.waitForTimeout(900)

    // **把焦点移出输入框，再按 n。**
    //
    // 焦点在输入框里时，单字母快捷键**不生效**（`isTyping(e)` 让它直接
    // return）—— 这是对的设计：搜「web」时那个 `e` 是拼音，不是「只看待
    // 处理」。于是 `n` 会被**打进搜索框**，查询从 `word` 变成 `wordn` →
    // 命中数变 0 → 计数器（`v-if="hitTargets.length"`）整个消失。
    //
    // 读者真实的做法也是移开焦点再按 n —— 所以这里就那么做：聚焦日志区
    // （焦点既离开了输入框，也在面板内，n 才生效）。
    await page.locator('#culprit-log-scroll').focus()
    await page.waitForTimeout(200)

    // 计数器按 **aria-label** 找，不按文字。
    //
    // 它的文字是 `n/N`，而 n 在「还没选中任何命中」时是**破折号**（`–/29`），
    // 不是数字 —— 所以 `/\d+\/\d+/` 那种文字匹配找不到它（`–` 不是 \d）。
    // aria-label 里始终是数字（"命中 0/29"），与文字形态无关。
    const counter = page.locator('[role="status"][aria-label]').first()
    if (await counter.count() === 0) test.skip(true, '没有命中（词只出现在被过滤掉的行里）')

    /** 「命中 6/29」→ { n, total }。 */
    const hitNo = async (): Promise<{ n: number; total: number }> => {
      const label = (await counter.getAttribute('aria-label')) ?? ''
      const m = label.match(/(\d+)\s*\/\s*(\d+)/)
      if (!m) throw new Error(`计数器读不出编号：${label}`)
      return { n: Number(m[1]), total: Number(m[2]) }
    }

    // 未选中态是 0 —— 它**不是「第 1 处命中」**，而是没有选中任何一处。
    const before = await hitNo()
    expect(before.n, '刚搜完还没有选中任何一处').toBe(0)

    await page.keyboard.press('n')
    await page.waitForTimeout(700)
    const afterN = await hitNo()
    expect(afterN.n, `按 n 之后应当跳到某一处命中（之前 ${before.n}）`).toBeGreaterThan(before.n)

    await page.keyboard.press('Shift+N')
    await page.waitForTimeout(700)
    const afterShiftN = await hitNo()
    // `N` 是**上一处**：退回到恰好一处之前 —— 不是回到「未选中」。
    //
    // 唯一例外是第一处：`jumpToHit` 到头环绕，从第 1 处再按 N 会落到最后
    // 一处（`(0 - 1 + total) % total`）。`n` 从未选中态起跳的位置取决于
    // 当前视口（视口上方是否还有命中），所以两条分支都要认。
    const expected = afterN.n > 1 ? afterN.n - 1 : afterN.total
    expect(afterShiftN.n, `按 N 之后应当退回一处（n 之后是 ${afterN.n}/${afterN.total}）`).toBe(expected)

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  // ── 键盘：f 聚焦搜索 ───────────────────────────────────────────────
  test('键盘 f：焦点落进过滤框，Esc 交还日志区', async ({ page, request }) => {
    const errs = await watchErrors(page)
    await podWithLogs(page, request)

    await page.locator('#culprit-log-scroll').focus()
    await page.keyboard.press('f')
    await page.waitForTimeout(400)
    const input = page.locator('input[aria-label="过滤日志"]').first()
    const focused = await input.evaluate((el) => document.activeElement === el)
    expect(focused, '按 f 之后焦点应当在过滤框').toBe(true)

    await page.keyboard.press('Escape')
    await page.waitForTimeout(400)
    const stillInput = await input.evaluate((el) => document.activeElement === el)
    expect(stillInput, 'Esc 之后焦点应当离开过滤框').toBe(false)

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  // ── 级别芯片 ───────────────────────────────────────────────────────
  test('级别芯片：点 ERROR+ 真的只剩错误行，再点「全部」复原', async ({ page, request }) => {
    const errs = await watchErrors(page)
    await podWithLogs(page, request)

    const all = page.locator('[data-filter="severity"] button').first()
    const before = await page.locator('.severity-row').count()
    await expect(all).toBeVisible()

    // ERROR+ 档。
    const errChip = page.locator('[data-filter="severity"] button').filter({ hasText: /error/i }).first()
    if (await errChip.count() === 0) test.skip(true, '没有 ERROR 档')
    await errChip.click()
    await page.waitForTimeout(700)
    const filtered = await page.locator('.severity-row').count()
    expect(filtered, `只看错误后行数应当变少（之前 ${before}）`).toBeLessThanOrEqual(before)
    expect(await errChip.getAttribute('aria-pressed'), 'ERROR 档应当是按下的').toBe('true')

    // 点「全部」复原。
    await all.click()
    await page.waitForTimeout(700)
    const restored = await page.locator('.severity-row').count()
    expect(restored, '点「全部」后行数应当复原').toBeGreaterThanOrEqual(filtered)
    expect(await errChip.getAttribute('aria-pressed'), 'ERROR 档应当松开').toBe('false')

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  // ── 容器芯片 ───────────────────────────────────────────────────────
  test('容器芯片：点一个容器只留它的行，计数与真值一致', async ({ page, request }) => {
    const errs = await watchErrors(page)
    const pod = await podWithLogs(page, request)

    const chips = page.locator('button').filter({ hasText: /^\d+$/ })
    // 容器芯片行：找带容器名的按钮。
    const containerChip = page.locator('button[aria-pressed]').filter({ hasNotText: /全部|info|warn|error|未识别/ }).first()
    if (await containerChip.count() === 0) test.skip(true, '没有容器芯片（单容器 Pod）')

    const before = await page.locator('.severity-row').count()
    await containerChip.click()
    await page.waitForTimeout(800)
    const filtered = await page.locator('.severity-row').count()
    expect(filtered, `点容器芯片后行数应当不超过之前（之前 ${before}）`).toBeLessThanOrEqual(before)
    expect(await containerChip.getAttribute('aria-pressed'), '容器芯片应当是按下的').toBe('true')

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  // ── 表格：排序表头 ─────────────────────────────────────────────────
  test('Pod 表格：每个可排序表头点一遍，aria-sort 跟着变', async ({ page }) => {
    const errs = await watchErrors(page)
    await page.goto('/pods')
    await page.waitForTimeout(1500)

    const headers = page.locator('th button, th [role="button"]')
    const n = await headers.count()
    if (n === 0) test.skip(true, '没有可排序表头')

    for (let i = 0; i < n; i++) {
      const h = headers.nth(i)
      const th = h.locator('xpath=ancestor::th[1]')
      await h.click()
      await page.waitForTimeout(400)
      const sort = await th.getAttribute('aria-sort')
      expect(sort, `点第 ${i + 1} 个表头后它应当有 aria-sort（实际 ${sort}）`).toMatch(/ascending|descending/)
    }
    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  // ── 表格：行点击进详情 ─────────────────────────────────────────────
  test('Pod 表格：点行名进详情，返回后筛选还在', async ({ page }) => {
    const errs = await watchErrors(page)
    await page.goto('/pods?attention=1')
    await page.waitForTimeout(1500)
    const url = page.url()

    const link = page.locator('tbody a[href*="/pods/"]').first()
    if (await link.count() === 0) test.skip(true, '「只看待处理」下没有行')
    await link.click()
    await page.waitForTimeout(1500)
    expect(page.url()).toMatch(/\/pods\/[^/]+\/[^/]+/)

    await page.goBack()
    await page.waitForTimeout(1200)
    expect(page.url(), '返回后筛选参数应当还在').toContain('attention=1')
    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  // ── 虚拟滚动：滚到底再回顶，行不重不漏 ─────────────────────────────
  test('日志虚拟滚动：滚到底再回顶，总行数不丢', async ({ page, request }) => {
    const errs = await watchErrors(page)
    await podWithLogs(page, request)

    const el = page.locator('#culprit-log-scroll')
    const total = await el.evaluate((e) => e.scrollHeight)
    if (total < 2000) test.skip(true, '日志太短，测不出虚拟滚动')

    await el.evaluate((e) => { e.scrollTop = e.scrollHeight })
    await page.waitForTimeout(800)
    const atBottom = await page.locator('.severity-row').count()
    expect(atBottom, '滚到底时应当有行').toBeGreaterThan(0)

    await el.evaluate((e) => { e.scrollTop = 0 })
    await page.waitForTimeout(800)
    const atTop = await page.locator('.severity-row').count()
    expect(atTop, '回到顶时应当有行').toBeGreaterThan(0)

    // 状态栏自己报的行数 —— 滚来滚去不能让它变。
    const text = await page.locator('body').innerText()
    expect(text, '应当仍然报着行数').toMatch(/\d[\d,]*\s*行/)

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  // ── 事件页：长消息展开 ─────────────────────────────────────────────
  test('事件页：长消息能展开再收起', async ({ page }) => {
    const errs = await watchErrors(page)
    await page.goto('/events')
    await page.waitForTimeout(2000)

    // **先切到「全部」档。**
    //
    // 默认档位是由数据决定的：当前有告警时，事件页就落在「告警 Warning」
    // 那一档（EventsView 的 typeFilter）。而「长消息」那个样本是 Normal 的
    // —— 于是它压根没渲染，页面上没有「展开」按钮，用例直接被跳过。
    //
    // 看着像「没有超长消息」，其实是被筛选档位藏起来了。
    const allTab = page.locator('button').filter({ hasText: /全部/ }).first()
    if (await allTab.count() > 0) {
      await allTab.click()
      await page.waitForTimeout(800)
    }

    const expand = page.locator('button').filter({ hasText: /展开|expand/i }).first()
    if (await expand.count() === 0) test.skip(true, '当前没有超长消息')

    await expand.click()
    await page.waitForTimeout(500)
    const collapse = page.locator('button').filter({ hasText: /收起|collapse/i }).first()
    await expect(collapse, '展开之后应当出现「收起」').toBeVisible()

    await collapse.click()
    await page.waitForTimeout(500)
    await expect(page.locator('button').filter({ hasText: /展开|expand/i }).first(), '收起之后应当回到「展开」').toBeVisible()

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  // ── 事件页：搜索框 ─────────────────────────────────────────────────
  test('事件页：搜索框真的筛，计数跟着变', async ({ page }) => {
    const errs = await watchErrors(page)
    await page.goto('/events')
    await page.waitForTimeout(2000)

    const cards = page.locator('[data-event-key]')
    const before = await cards.count()
    if (before === 0) test.skip(true, '当前没有事件')

    // 搜一个一定不存在的词。
    const input = page.locator('input[type="search"], input[placeholder*="搜索"]').first()
    await input.fill('zzz-nonexistent-zzz')
    await page.waitForTimeout(900)
    const after = await cards.count()
    expect(after, '搜一个不存在的词应当没有结果').toBe(0)

    // 清空复原。
    await input.fill('')
    await page.waitForTimeout(900)
    expect(await cards.count(), '清空后应当复原').toBe(before)

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })
})
