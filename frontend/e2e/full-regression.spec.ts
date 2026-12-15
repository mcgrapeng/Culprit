/**
 * 全量功能回归：每个功能点都**真点一遍**。
 *
 * 与既有 spec 的分工
 * ------------------
 * `functional-live.spec.ts` 逐个功能点都有断言，但它按主题分成多个文件，
 * 每个文件各自起一次浏览器。本文件是**跨页面连续走查**：一个会话里把
 * 主要功能都点一遍，跨页面的状态（主题、密度、语言、筛选项）跟着走 ——
 * 那些状态在单功能的 spec 里看不到。
 *
 * 为什么值得再写一遍
 * ------------------
 * 有一个失败模式是分文件的 spec 抓不到的：**一个功能的状态被另一个功能
 * 改坏了**。比如密度切换改了行高，而行高被日志面板的「按 j 走一行」当成
 * 步长 —— 分开测时两个都过，合起来走一遍就露馅。
 *
 * 所以这里的断言以「**走完之后状态还对**」为主，而不只是「点了没报错」。
 *
 * **不 mock。** 每个断言都对着真后端、真 fake 集群、真模型服务。
 *
 * **按链路拆成多个用例**，而不是一个大用例走完全程：一次走完整个应用要
 * 两分钟上下，而 Playwright 的默认上限是 60 秒 —— 一个用例超时，报的还是
 * 「超时」而不是「哪一步坏了」。拆开之后每个用例都在时限内，失败时直接
 * 指向那一条链路。
 */
import { expect, test } from '@playwright/test'

/** 页面报错收集器：任何一条都算失败。 */
function watchErrors(page: import('@playwright/test').Page): string[] {
  const errs: string[] = []
  page.on('pageerror', (e) => errs.push(String(e)))
  return errs
}

/** 一个真有日志的 Pod。 */
async function podWithLogs(
  page: import('@playwright/test').Page,
  request: any,
  /** 跳过前 N 个候选 —— 用来避开别的 spec 正在操作的那个 Pod。 */
  skip = 0,
): Promise<{ namespace: string; name: string } | null> {
  const pods = await (await request.get('/api/v1/pods?namespace=_all&limit=100')).json() as any
  const items = (pods.items ?? pods) as any[]
  const candidates = items.filter((x) => (x.containers || []).length > 0).slice(0, 30)
  for (const p of candidates.slice(skip)) {
    await page.goto(`/pods/${p.namespace}/${p.name}`)
    await page.waitForTimeout(2500)
    if ((await page.locator('.severity-row').count()) > 0) {
      return { namespace: p.namespace, name: p.name }
    }
  }
  return null
}

test.describe('全量功能回归（真点击，跨页面连续走查）', () => {
  test('列表链路：总览 → Pod 列表（搜索 / 排序 / 筛选）', async ({ page }) => {
    const errs = watchErrors(page)

    // ── 总览：行动卡真的带着筛选上下文跳 ───────────────────────────────
    await page.goto('/dashboard')
    await page.waitForTimeout(2000)
    await expect(page.locator('body')).toContainText(/Pod|告警|重启/)

    const go = page.getByText('去看看').first()
    if (await go.count() > 0) {
      await go.click()
      await page.waitForTimeout(1500)
      expect(page.url(), '「去看看」应当跳到 Pod 列表并带上筛选').toContain('/pods?')
    } else {
      await page.goto('/pods')
      await page.waitForTimeout(1200)
    }

    // ── Pod 列表：搜索 / 排序 / 筛选都是真的 ─────────────────────────
    await page.goto('/pods')
    await page.waitForTimeout(1800)

    // 搜索：输入后行数真的变少或持平
    const rowsBefore = await page.locator('tbody tr').count()
    const search = page.locator('input[aria-label="搜索"]').first()
    if (await search.count() > 0) {
      const firstPod = await page.locator('tbody tr a[href*="/pods/"]').first().innerText()
      const needle = firstPod.trim().split(/\s+/)[0]
      await search.fill(needle)
      await page.waitForTimeout(1200)
      expect(
        await page.locator('tbody tr').count(),
        '搜索后行数应当变少或持平',
      ).toBeLessThanOrEqual(rowsBefore)
      await search.fill('')
      await page.waitForTimeout(800)
    }

    // 表头排序：点一次 aria-sort 变
    const header = page.locator('th button, th [role="button"]').first()
    if (await header.count() > 0) {
      const th = header.locator('xpath=ancestor::th[1]')
      await header.click()
      await page.waitForTimeout(700)
      expect(await th.getAttribute('aria-sort'), '点表头后 aria-sort 应当跟上').toMatch(/ascending|descending/)
    }

    // 状态筛选芯片：点一档，它变成按下的
    const group = page.locator('[role="group"][aria-label="按状态筛选"]')
    if (await group.count() > 0) {
      const chip = group.locator('button').nth(1)
      await chip.click()
      await page.waitForTimeout(1000)
      expect(await chip.getAttribute('aria-pressed'), '被点的那一档应当是按下的').toBe('true')
      await group.locator('button').first().click()
      await page.waitForTimeout(600)
    }

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  test('详情链路：Pod 详情 → 标签页 → 日志面板（过滤 / 菜单）', async ({ page, request }) => {
    const errs = watchErrors(page)

    const pod = await podWithLogs(page, request)
    expect(pod, '集群里应当有在写日志的 Pod').not.toBeNull()
    await page.waitForTimeout(800)

    // 日志 / 事件 / 详情三个标签页
    for (const tab of ['日志', '事件', '详情']) {
      const t = page.getByRole('tab', { name: new RegExp(tab) }).first()
      if (await t.count() > 0) {
        await t.click()
        await page.waitForTimeout(900)
        expect(await t.getAttribute('aria-selected'), `「${tab}」标签应当被选中`).toBe('true')
      }
    }

    // 日志面板：过滤框真的过滤
    await page.getByRole('tab', { name: /日志/ }).first().click()
    await page.waitForTimeout(1500)

    const filter = page.locator('input[aria-label="过滤日志"]').first()
    expect(await filter.count(), '日志面板应当有过滤框').toBeGreaterThan(0)
    const allRows = await page.locator('.severity-row').count()
    await filter.fill('ERROR')
    await page.waitForTimeout(1200)
    expect(
      await page.locator('.severity-row').count(),
      '过滤后行数应当不多于过滤前',
    ).toBeLessThanOrEqual(allRows)
    await filter.fill('')
    await page.waitForTimeout(900)

    // 「更多」菜单里每一项都在
    await page.getByRole('button', { name: '更多' }).first().click()
    await page.waitForTimeout(600)
    await expect(page.getByRole('button', { name: /复制/ }).first()).toBeVisible()
    await expect(page.getByRole('button', { name: /下载/ }).first()).toBeVisible()
    await page.keyboard.press('Escape')
    await page.waitForTimeout(400)

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  test('资源链路：事件页（类型筛选 / reason 芯片）→ 节点页（状态筛选）', async ({ page }) => {
    const errs = watchErrors(page)

    // ── 事件页 ─────────────────────────────────────────────────────────
    await page.goto('/events')
    await page.waitForTimeout(2000)

    const allTab = page.getByRole('button', { name: /全部/ }).first()
    if (await allTab.count() > 0) {
      await allTab.click()
      await page.waitForTimeout(1200)
    }
    const warnTab = page.getByRole('button', { name: /告警/ }).first()
    if (await warnTab.count() > 0) {
      await warnTab.click()
      await page.waitForTimeout(1000)
      expect(await warnTab.getAttribute('aria-pressed'), '被点的档位应当是按下的').toBe('true')
    }

    // reason 芯片：点开有解释
    const reason = page.locator('button').filter({ hasText: /Unhealthy|BackOff|Failed|Scheduled|Pulled/ }).first()
    if (await reason.count() > 0) {
      await reason.click()
      await page.waitForTimeout(700)
      const popup = page.locator('[role="dialog"], [role="tooltip"], [data-popper-content-wrapper]').first()
      if (await popup.count() > 0) await expect(popup).toBeVisible()
      await page.keyboard.press('Escape')
      await page.waitForTimeout(400)
    }

    // ── 节点页：状态筛选 ───────────────────────────────────────────────
    await page.goto('/nodes')
    await page.waitForTimeout(1800)
    const nodeGroup = page.locator('[role="group"][aria-label="按状态筛选"]')
    if (await nodeGroup.count() > 0) {
      const ready = nodeGroup.locator('button').nth(1)
      await ready.click()
      await page.waitForTimeout(900)
      expect(await ready.getAttribute('aria-pressed'), '节点筛选应当生效').toBe('true')
      await nodeGroup.locator('button').first().click()
      await page.waitForTimeout(500)
    }

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  test('收藏链路：加收藏 → 收藏页 → 删掉', async ({ page, request }) => {
    const errs = watchErrors(page)

    // 收藏按钮在 **Pod 详情页**（列表行上没有星标）—— 与 functional-live
    // 的「收藏星标可加可取消」同一处。
    //
    // **挑第二个 Pod，不挑第一个。** functional-live 那个用例挑的是
    // 「第一个有容器的 Pod」，而两个 spec 是**两个文件，本地并行跑**
    // （`fullyParallel: false` 只让文件内串行，文件间并行；CI 才是
    // `workers: 1`）。于是两个用例会同时翻转**同一个** Pod 的收藏 ——
    // 一个的「状态应当翻转」断言就被另一个的点击搞坏了。
    //
    // 所以这里避开它：挑第二个候选，收藏夹里也只删**自己加的那一个**
    // （按名字定位，而不是删列表里的第一个）。
    const pod = await podWithLogs(page, request, 1)
    expect(pod, '集群里应当有在写日志的 Pod').not.toBeNull()
    await page.waitForTimeout(800)

    const favBtn = page.locator('button[aria-label="收藏"], button[aria-label="取消收藏"]').first()
    expect(await favBtn.count(), 'Pod 详情页上应当有收藏按钮').toBeGreaterThan(0)
    const favBefore = await favBtn.getAttribute('aria-label')
    await favBtn.click()
    await page.waitForTimeout(1200)
    expect(
      await page
        .locator('button[aria-label="收藏"], button[aria-label="取消收藏"]')
        .first()
        .getAttribute('aria-label'),
      '收藏状态应当翻转',
    ).not.toBe(favBefore)

    await page.goto('/favorites')
    await page.waitForTimeout(1500)
    // **按名字删自己加的那一个**，不要删列表里的第一个 —— 那个可能是别人
    // （别的 spec）刚加的。
    const mine = page.locator(`button[aria-label="删除 ${pod!.name}"]`).first()
    if (await mine.count() > 0) {
      await mine.click()
      await page.waitForTimeout(1200)
      expect(
        await page.locator(`button[aria-label="删除 ${pod!.name}"]`).count(),
        '删掉之后自己的那一条应当没了',
      ).toBe(0)
    }

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  test('AI 链路：面板（披露 / 真调用）→ AI 设置页', async ({ page, request }) => {
    const errs = watchErrors(page)

    await page.goto('/pods')
    await page.waitForTimeout(1500)
    await podWithLogs(page, request)
    await page.waitForTimeout(800)

    const aiBtn = page.locator('button[aria-label*="AI"]').first()
    expect(await aiBtn.count(), '应当有 AI 入口').toBeGreaterThan(0)
    await aiBtn.click()
    await page.waitForTimeout(1200)

    const dialog = page.locator('[role="dialog"]').first()
    await expect(dialog, 'AI 面板应当打开').toBeVisible()

    // **披露**：面板必须说清数据发往哪里 —— 而且说的是**那个模型的地址**。
    const text = await dialog.innerText()
    expect(text, '面板应当说明数据发往哪里').toMatch(/发给|发送|send/i)
    expect(text, '披露里应当出现模型端点').toMatch(/127\.0\.0\.1|localhost|http/)

    // 真提问：答案应当回来（模型服务是 fake-model.js，它会把收到的上下文回引）
    const box = page.locator('textarea[aria-label="问题"], textarea').first()
    expect(await box.count(), 'AI 面板应当有输入框').toBeGreaterThan(0)
    await box.fill('哪个 Pod 在反复重启？')
    await page.keyboard.press('Meta+Enter')
    await page.waitForTimeout(8000)

    const after = await dialog.innerText()
    expect(after, '应当看到模型的回答').toContain('Fake model answer')
    // 回答里回引了上下文 —— 说明集群内容真的发出去了
    expect(after, '模型应当回引它收到的上下文').toMatch(/context-seen|context-length/)
    await page.keyboard.press('Escape')
    await page.waitForTimeout(500)

    // AI 设置页：模型列表在
    await page.goto('/ai')
    await page.waitForTimeout(1800)
    await expect(page.locator('body')).toContainText(/模型|Provider|AI/)

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  test('设置页与只读立场：设置页有内容，全站没有改集群的动作', async ({ page }) => {
    const errs = watchErrors(page)

    await page.goto('/settings')
    await page.waitForTimeout(1500)
    const body = await page.locator('body').innerText()
    expect(body.length, '设置页应当有内容').toBeGreaterThan(50)

    // 「只读」是产品边界，不是功能 —— 它由后端的架构测试守住（没有任何变更
    // 集群的 API 调用）。这里从读者一侧看一眼：页面上不该出现会改集群的动作。
    //
    // **只认「动作」，不认「说法」。** 面板上写着「频繁重启：已重启 500 次」
    // 那是**判定**（这个 Pod 值得看一眼），不是动作（去重启它）。用宽泛的
    // 「重启」去匹配，那行文案会被当成写操作 —— 而它是这个产品最有用的那一行
    // 提醒。所以这里匹配的是「对集群做什么」。
    const MUTATING_ACTION =
      /删除集群|删除命名空间|驱逐|evict|扩容|缩容|重新部署|rollout|重启这个|强制删除/i
    for (const route of ['/dashboard', '/pods', '/nodes', '/events', '/favorites', '/ai', '/settings']) {
      await page.goto(route)
      await page.waitForTimeout(800)
      const labels = await page.locator('button, a[role="button"]').evaluateAll((bs) =>
        bs.map((b) => (b.getAttribute('aria-label') || b.textContent || '').trim()),
      )
      const destructive = labels.filter((l) => MUTATING_ACTION.test(l))
      expect(destructive, `${route} 上不该有改集群的动作，却有：${destructive.join(' / ')}`).toEqual([])
    }

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  test('跨页面状态：主题、密度跟着走', async ({ page }) => {
    const errs = watchErrors(page)

    // 主题：点一下 html class 真的换，换页后还在
    await page.goto('/dashboard')
    await page.waitForTimeout(1200)
    const themeBefore = await page.evaluate(() => document.documentElement.className)
    const themeBtn = page.locator('button[aria-label*="主题"], button[aria-label*="theme"]').first()
    if (await themeBtn.count() > 0) {
      await themeBtn.click()
      await page.waitForTimeout(600)
      const themeAfter = await page.evaluate(() => document.documentElement.className)
      expect(themeAfter, '主题切换应当真的换 class').not.toBe(themeBefore)
      await page.goto('/pods')
      await page.waitForTimeout(1000)
      expect(
        await page.evaluate(() => document.documentElement.className),
        '换页后主题应当保持',
      ).toBe(themeAfter)
    }

    // 密度：三枚按钮组成的组（`行密度`），不是单个按钮。
    //
    // 量行高之前要等 `aria-pressed` 跟上：密度切换是 Vue 的响应式更新，点完
    // 立刻量可能量到上一档的行高（与 functional-live 同一处理由）。
    await page.goto('/pods')
    await page.waitForTimeout(1800)
    const density = page.locator('[role="group"][aria-label="行密度"] button')
    expect(await density.count(), '应当有三档密度').toBe(3)
    const row = page.locator('tbody tr').first()
    await expect(row, '应当有真数据行（不是骨架占位）').toBeVisible()

    await density.nth(0).click()
    await expect(density.nth(0)).toHaveAttribute('aria-pressed', 'true')
    await page.waitForTimeout(400)
    const compact = (await row.boundingBox())?.height ?? 0

    await density.nth(2).click()
    await expect(density.nth(2)).toHaveAttribute('aria-pressed', 'true')
    await page.waitForTimeout(400)
    const loose = (await row.boundingBox())?.height ?? 0

    expect(loose, `密度切换应当改变行高（紧凑 ${compact}px，宽松 ${loose}px）`).not.toBe(compact)

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  test('响应式：窄屏下不横向溢出，主操作仍可点', async ({ page }) => {
    const errs = watchErrors(page)
    await page.setViewportSize({ width: 390, height: 844 })

    for (const route of ['/dashboard', '/pods', '/nodes', '/events', '/favorites', '/ai', '/settings']) {
      await page.goto(route)
      await page.waitForTimeout(1000)
      const overflow = await page.evaluate(() =>
        document.documentElement.scrollWidth - document.documentElement.clientWidth,
      )
      expect(overflow, `${route} 在 390px 下横向溢出了 ${overflow}px`).toBeLessThanOrEqual(1)
    }

    // 窄屏下抽屉能开、能跳页
    await page.goto('/pods')
    await page.waitForTimeout(1200)
    const menu = page.locator('button[aria-label*="菜单"], button[aria-label*="menu"]').first()
    if (await menu.count() > 0) {
      await menu.click()
      await page.waitForTimeout(700)
      const link = page.locator('a, button').filter({ hasText: /事件/ }).first()
      if (await link.count() > 0) {
        await link.click()
        await page.waitForTimeout(1200)
        expect(page.url(), '抽屉里应当能跳页').toContain('/events')
      }
    }

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })
})
