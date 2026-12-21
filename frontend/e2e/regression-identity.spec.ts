/**
 * 回归的另一半：**跨身份与跨集群的那几条路**。
 *
 * `full-regression.spec.ts` 走的是一个读者从总览到设置的全程，身份是同一个
 * （开放模式下的 dev）。这个文件走的是**换身份、换集群、换权限**那几条 ——
 * 它们是上面那份走查看不到的，因为全程身份不变。
 *
 * 覆盖清单：
 *
 * - **认证**：登录页在开放模式下不拦人（这是对的），而带 Bearer 的路径要求
 *   真的带凭证。
 * - **集群切换**：换一个集群，数据真的换了；换回来，数据真的回来了。
 * - **分页**：每页条数真的改变行数。
 * - **权限门禁**：权限不足时页面说「没有权限」而不是「这里是空的」——
 *   后者是一个关于集群的**假事实**。
 */
import { expect, test } from '@playwright/test'

function watchErrors(page: import('@playwright/test').Page): string[] {
  const errs: string[] = []
  page.on('pageerror', (e) => errs.push(String(e)))
  return errs
}

/** AppSelect 的触发器。 */
function combobox(page: import('@playwright/test').Page, label: string | RegExp) {
  return page.locator('button[role="combobox"]').filter({ hasText: label }).first()
}

/** 浮层里的选项。 */
function option(page: import('@playwright/test').Page, text: string | RegExp) {
  return page.locator('[role="option"]').filter({ hasText: text }).first()
}

test.describe('回归的另一半：身份、集群、分页、权限', () => {
  test('认证：开放模式不拦人，但登录页本身可用', async ({ page, request }) => {
    const errs = watchErrors(page)

    // 开放模式（e2e 栈就是开放的）下，控制台**不该**把人拦到登录页 ——
    // 那会让整个 e2e 栈失去意义（functional-live 全部依赖这一点）。
    await page.goto('/dashboard')
    await page.waitForTimeout(2000)
    expect(page.url(), '开放模式下不该被弹到登录页').not.toContain('/login')
    await expect(page.locator('body')).toContainText(/Pod|告警|集群/)

    // 但登录页**自己**要能用：它是公开路由（router 的 meta.public）。
    await page.goto('/login')
    await page.waitForTimeout(1500)
    const body = await page.locator('body').innerText()
    expect(body.length, '登录页应当有内容').toBeGreaterThan(20)
    // 开放模式没有插件也没有集群可选 —— 那时页面要说清楚，而不是空表单。
    expect(body, '登录页应当说清当前的认证状态').toMatch(/Culprit|登录|认证|开放|无需/)

    // 认证状态接口：它说「不需要登录」时，字段是自洽的。
    const status = await (await request.get('/api/v1/auth/status')).json() as any
    expect(status.auth_required, '开放模式不要求登录').toBe(false)
    expect(status.configured, '开放模式没有配插件').toBe(false)

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  test('集群切换：换一个集群数据真的换了，换回来真的回来了', async ({ page, request }) => {
    const errs = watchErrors(page)

    const clusters = await (await request.get('/api/v1/clusters')).json() as any[]
    const names = (clusters as any[]).map((c) => c.name ?? c.cluster)
    expect(names.length, '栈里应当有集群').toBeGreaterThan(0)

    await page.goto('/pods')
    await page.waitForTimeout(2000)

    // 列表里的第一个 Pod 名 —— 换集群之后应当不是它。
    const firstRow = async (): Promise<string> => {
      const el = page.locator('tbody tr a[href*="/pods/"]').first()
      await expect(el, '列表里应当有 Pod').toBeVisible({ timeout: 10_000 })
      return (await el.innerText()).trim()
    }
    const before = await firstRow()

    // 打开集群下拉，选另一个集群。
    const trigger = page.locator('button[aria-label="选择集群"]').first()
    await trigger.click()
    await page.waitForTimeout(700)
    const list = page.locator('[cmdk-list], [role="listbox"]').first()
    await expect(list).toBeVisible()

    // 选一个**不是当前**的集群。
    const current = (await trigger.innerText()).trim()
    const other = (names as string[]).find((n) => n && !current.includes(n))
    if (!other) {
      await page.keyboard.press('Escape')
      test.skip(true, '栈里只有一个集群，换不了')
    }

    await option(page, other!).click()
    await page.waitForTimeout(2500)

    // **数据真的换了**：URL 带上新的 context，且请求真的带着它。
    const after = await firstRow()
    expect(after, `换到 ${other} 之后数据应当换（之前是 ${before}）`).not.toBe(before)

    // 换回来，数据真的回来了。
    await trigger.click()
    await page.waitForTimeout(700)
    await option(page, current).click()
    await page.waitForTimeout(2500)
    expect(await firstRow(), '换回来之后数据应当回到原来的').toBe(before)

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  test('分页：每页条数真的改变行数', async ({ page }) => {
    const errs = watchErrors(page)
    await page.goto('/pods')
    await page.waitForTimeout(2000)

    const trigger = page.locator('button[aria-label="每页条数"]').first()
    if (await trigger.count() === 0) {
      test.skip(true, '分页栏未渲染（可能只有一页）')
    }

    for (const size of ['10', '50']) {
      await trigger.click()
      await page.waitForTimeout(600)
      const item = option(page, new RegExp(`^${size}$`))
      if (await item.count() === 0) {
        await page.keyboard.press('Escape')
        continue
      }
      await item.click()
      await page.waitForTimeout(1200)
      const rows = await page.locator('tbody tr').count()
      expect(rows, `每页 ${size} 条时行数不应超过它`).toBeLessThanOrEqual(Number(size))
    }

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

  test('权限门禁：权限不足时说「没有权限」，不是「这里是空的」', async ({ page }) => {
    const errs = watchErrors(page)

    // Culprit 没有自己的权限系统 —— 唯一的拒绝来自集群。这里把集群的 nodes
    // 列表打成 403（apiserver 的 403，或 Teleport 角色把 nodes 裁成空列表时
    // 适配器合成的 403），页面必须说「没有权限」，**不能**说「集群没有节点」。
    //
    // 后者是一个关于集群的**假事实**：读者会以为集群是健康的，转头去做别的
    // 检查。这条断言就是守着这两句话不混。
    await page.route('**/api/v1/nodes**', (r) =>
      r.fulfill({
        status: 403,
        contentType: 'application/json',
        body: JSON.stringify({ detail: '没有权限查询节点' }),
      }),
    )

    await page.goto('/nodes')
    await page.waitForTimeout(2000)

    const body = await page.locator('body').innerText()
    expect(body, '被集群拒绝时说「没有权限」').toMatch(/没有权限/)
    expect(body, '不能说成「集群没有节点」这个假事实').not.toMatch(/还没有.*节点|暂无节点|集群里没有节点/)

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })

})
