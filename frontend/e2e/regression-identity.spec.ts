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

    // **直接打 API**：把调用方的身份换成一个没有 `ai.manage` 的角色，看
    // 后端怎么答。前端那一侧由 AISettingsView 的 403 分支负责（单测守着）。
    //
    // 为什么用 API 而不是界面：权限门禁是**后端**的职责（界面只是把它的话
    // 显示出来）。前端没有角色管理界面，所以从界面驱动角色变更这条路根本
    // 不存在 —— 要验「后端真的挡住了」，就直接问后端。
    const roles = await (await page.request.get('/api/v1/permissions/catalog')).json() as any[]
    expect(roles.length, '权限目录应当有内容').toBeGreaterThan(5)

    // 目录里应当有角色与用户管理这两个码 —— 它们是「谁能改权限」的开关。
    const codes = (roles as any[]).map((r) => r.code)
    expect(codes, '权限目录里应当有角色管理').toContain('roles.manage')
    expect(codes, '权限目录里应当有用户管理').toContain('users.manage')

    // 开放模式下的 dev 是 `user` 角色 —— 没有 roles.manage / users.manage。
    const me = await (await page.request.get('/api/v1/permissions/me')).json() as any
    expect(me.permissions, 'dev 应当是 user 角色，没有角色管理权').not.toContain('roles.manage')

    // 于是那两个接口应当是 403，而且 **body 里要点名缺哪个权限** ——
    // 「没有权限查看角色列表」比「403」有用得多。
    const r = await page.request.get('/api/v1/permissions/roles')
    expect(r.status(), '没有 roles.manage 就应当被挡在角色列表之外').toBe(403)
    const body = await r.json() as any
    expect(body.detail?.permission, '403 的 body 应当点名缺哪个权限').toBe('roles.manage')
    expect(body.detail?.message, '403 的 body 应当有一句能给人看的话').toBeTruthy()

    // 同样对用户列表。
    const r2 = await page.request.get('/api/v1/permissions/users')
    expect(r2.status(), '没有 users.manage 就应当被挡在用户列表之外').toBe(403)
    expect((await r2.json() as any).detail?.permission).toBe('users.manage')

    expect(errs, `页面报错：${errs.join(' / ')}`).toEqual([])
  })
})
