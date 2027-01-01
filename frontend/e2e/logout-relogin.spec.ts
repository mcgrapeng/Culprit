/**
 * 登出之后再登录，集群信息必须还在。
 *
 * 这个 bug 活下来的原因很简单：**没有任何一条 e2e 走过登出**。
 * `auth.spec.ts` 测的是「没登录时进不去」；`cluster-switch.spec.ts` 测的是
 * 「切换集群读到的是不是那个集群」；两条都不碰登出。于是下面这条链子上的
 * 每一环都可以坏着，而 CI 全绿：
 *
 *   1. 集群范围（集群列表 + 命名空间）只在 `App.vue` 的 `onMounted` 里载入
 *      —— 也就是**应用启动时一次**。
 *   2. 登出时 `reset()` 把范围清空。
 *   3. 重新登录是一次 `router.replace`，应用外壳**不会重新挂载** → 第 1 步
 *      不会再来一次。
 *   4. 于是顶栏的集群选择器是空的，命名空间是空的，Pod 数是 0 ——
 *      而那个 0 是关于集群的一句**假事实**（集群里明明有 Pod）。
 *
 * 这条 spec 把整条链子走一遍：登出 → 重新登录 → 断言集群列表**真的**又去
 * 取了一次、并且选择器里有选项。
 *
 * 断言的是**取数发生了**，而不是「界面上看起来有东西」：一个把上一次的
 * 列表留在内存里的实现也能让选择器看起来是对的 —— 而那正是这个 bug 的
 * 形状（读的是上一个会话的集群）。
 */
import { test, expect } from '@playwright/test'
import type { Page } from '@playwright/test'

const CLUSTER_A = 'prod-cluster'
const CLUSTER_B = 'staging-cluster'

/** The cluster list this browser is allowed to see. */
function clusterPayload() {
  return [
    { name: CLUSTER_A, cluster: 'c1', user: 'u1', namespace: 'default', is_current: true, server: '' },
    { name: CLUSTER_B, cluster: 'c2', user: 'u1', namespace: 'default', is_current: false, server: '' },
  ]
}

/**
 * The endpoints the console reads once it is inside the shell.
 *
 * Split out from the auth mocks because the two tests need DIFFERENT auth
 * postures: the first is open mode (no login at all), the second is a real
 * login, because the per-identity selection can only be exercised when
 * there IS an identity — in open mode the owner is the fixed 'open' and
 * there is exactly one of them.
 */
async function installDataMocks(page: Page) {
  await page.route('**/api/v1/auth/logout', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true }) }),
  )
  await page.route('**/api/v1/namespaces**', (route) =>
    route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify([
        { name: 'default', status: 'Active', labels: {}, age: null },
      ]),
    }),
  )
  await page.route('**/api/v1/pods**', (route) =>
    route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({
        total: 0, scope_total: 0, items: [],
        facets: { status: { all: 0, error: 0, warning: 0, ok: 0 }, attention: 0 },
      }),
    }),
  )
  await page.route('**/api/v1/pods/stats**', (route) =>
    route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({
        total_pods: 0, running: 0, pending: 0, failed: 0, succeeded: 0,
        warning_events: 0, nodes_total: 0, nodes_ready: 0, namespaces_count: 0,
        restart_top: [],
      }),
    }),
  )
  await page.route('**/api/v1/events**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: '[]' }),
  )
  await page.route('**/api/v1/favorites**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: '[]' }),
  )
  await page.route('**/api/v1/ai/providers**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: '[]' }),
  )
  await page.route('**/api/v1/pods/**/logs/stream**', (route) =>
    route.fulfill({ status: 200, headers: { 'Content-Type': 'text/event-stream' }, body: '' }),
  )
}

/**
 * Open mode: the server needs no login, so the reader walks straight in.
 * `/auth/status` says so, and every data endpoint answers.
 */
async function installOpenModeMocks(page: Page) {
  await installDataMocks(page)
  await page.route('**/api/v1/auth/status', (route) =>
    route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({
        configured: false, provider: null,
        auth_required: false, open_mode: true, client_session: false, session: null,
      }),
    }),
  )
}

test.describe('登出之后再登录，集群信息还在', () => {
  test('重新进入应用时，集群列表被重新取过一次', async ({ page }) => {
    let clusterCalls = 0
    await installOpenModeMocks(page)
    await page.route('**/api/v1/clusters', (route) => {
      clusterCalls += 1
      return route.fulfill({
        status: 200, contentType: 'application/json',
        body: JSON.stringify(clusterPayload()),
      })
    })

    await page.goto('/pods', { waitUntil: 'networkidle' })
    // First entry: the app loads the scope.
    await expect(page.locator('button[role=combobox]').first()).toContainText(CLUSTER_A)
    const callsAfterFirstEntry = clusterCalls
    expect(callsAfterFirstEntry).toBeGreaterThan(0)

    // ── Sign out ──────────────────────────────────────────────────────────
    await page.goto('/settings')
    await page.locator('button[aria-label="登出"]').click()
    await page.getByRole('button', { name: '登出' }).last().click()
    await page.waitForURL(/\/login(\?.*)?$/, { timeout: 10_000 })

    // ── Sign back in (open mode: "直接进入") ─────────────────────────────
    await page.getByRole('button', { name: '直接进入' }).click()
    await page.waitForURL(/\/(pods|dashboard)$/, { timeout: 10_000 })

    // THE assertion. The cluster list must be fetched AGAIN: the previous
    // list belonged to the session that just ended, and the reader is now
    // inside a new one.
    //
    // **No page reload here.** A `page.goto()` would remount App.vue, and a
    // remounted app loads its scope on mount — so the assertion would pass
    // even against the buggy code, which is exactly the regression this spec
    // exists to catch. The shell stays mounted across the router.replace, so
    // the refetch has to come from the shell's own "entering the app" hook.
    await expect
      .poll(() => clusterCalls, { timeout: 10_000 })
      .toBeGreaterThan(callsAfterFirstEntry)

    // And the selector is populated from that fresh list — not from a
    // leftover in-memory array. Still without a reload: the shell is the same
    // one that was logged out.
    const trigger = page.locator('button[role=combobox]').first()
    await expect(trigger).toContainText(CLUSTER_A)
    await trigger.click()
    await expect(page.locator(`[role=option]:has-text("${CLUSTER_B}")`).first()).toBeVisible()
  })

  test('登出之后，上一个身份的集群选择不被下一个人继承', async ({ page }) => {
    // Two identities over one browser. This has to be a REAL login, not open
    // mode: in open mode the server has no session, so the owner is the fixed
    // 'open' and there is exactly one identity — nothing to inherit or not
    // inherit. The owner is the identity the PLUGIN authenticated, which is
    // why the login response carries it.
    let who = 'alice'
    await installDataMocks(page)
    // The server demands a login, so the login form renders (and its provider
    // field list comes from the status payload).
    //
    // `client_session` has to follow the mock's own state: the app asks
    // /auth/status again after the login, and a status that keeps claiming
    // "no session" makes the router guard bounce the reader straight back to
    // /login — they would never reach the shell at all.
    let signedIn = false
    await page.route('**/api/v1/auth/status', (route) =>
      route.fulfill({
        status: 200, contentType: 'application/json',
        body: JSON.stringify({
          configured: true,
          provider: {
            id: 'token', label: '访问令牌',
            fields: [{ name: 'token', label: '访问令牌', type: 'password', required: true, hint: '' }],
          },
          auth_required: true,
          client_session: signedIn,
          session: signedIn ? { username: who } : null,
        }),
      }),
    )
    await page.route('**/api/v1/auth/cluster', (route) => {
      const req = route.request().postDataJSON() as { cluster?: string } | null
      const chosen = req?.cluster || CLUSTER_A
      return route.fulfill({
        status: 200, contentType: 'application/json',
        body: JSON.stringify({ ok: true, cluster: chosen, context: chosen }),
      })
    })
    await page.route('**/api/v1/clusters', (route) =>
      route.fulfill({
        status: 200, contentType: 'application/json',
        body: JSON.stringify(clusterPayload()),
      }),
    )
    // The login response carries the identity (LoginOut.username) — the
    // plugin's judgement, not the username field the reader typed.
    await page.route('**/api/v1/auth/login', (route) => {
      signedIn = true
      return route.fulfill({
        status: 200, contentType: 'application/json',
        body: JSON.stringify({
          ok: true, kube_clusters: [CLUSTER_A], message: 'ok',
          clusters_error: null, username: who,
        }),
      })
    })
    // Signing out puts the mock back to "no session".
    await page.route('**/api/v1/auth/logout', (route) => {
      signedIn = false
      return route.fulfill({
        status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true }),
      })
    })

    // First identity signs in.
    await page.goto('/login')
    await page.getByLabel('用户名').fill('alice')
    // 字段的 label 走前端 i18n（`login.field.token` → 'Token'），不是 mock 里
    // 那个后端 label —— 所以按输入框 id 找，不按可见文字找。
    await page.locator('#login-token').fill('token-value')
    await page.getByRole('button', { name: '登录' }).first().click()
    await page.waitForURL(/\/(pods|dashboard)$/, { timeout: 10_000 })

    // The app asks /auth/status again on the way in; the mock now answers
    // "yes, that is a session", so the scope is loaded under ALICE's name.
    // (A status that still claimed "no session" would load the scope under
    // the shared 'open' owner — which is a different, and wrong, scenario.)
    await page.waitForTimeout(500)
    const trigger = page.locator('button[role=combobox]').first()
    await expect(trigger).toContainText(CLUSTER_A)

    // Alice picks the other cluster.
    await trigger.click()
    await page.locator(`[role=option]:has-text("${CLUSTER_B}")`).first().click()
    await expect(trigger).toContainText(CLUSTER_B)

    // Sign out, and a DIFFERENT identity signs in on the same browser.
    // The shell is still the same one Alice used — no reload, so the scope
    // bookkeeping under test is the one that has been running all along.
    await page.getByRole('link', { name: '设置' }).first().click().catch(async () => {
      await page.goto('/settings')
    })
    await page.waitForURL(/\/settings$/, { timeout: 10_000 })
    await page.locator('button[aria-label="登出"]').click()
    await page.getByRole('button', { name: '登出' }).last().click()
    await page.waitForURL(/\/login(\?.*)?$/, { timeout: 10_000 })

    who = 'bob'
    await page.getByLabel('用户名').fill('bob')
    await page.locator('#login-token').fill('token-value')
    await page.getByRole('button', { name: '登录' }).first().click()
    await page.waitForURL(/\/(pods|dashboard)$/, { timeout: 10_000 })
    // No reload here either: a page reload would remount the shell and load
    // the scope from scratch, which would hide whether the per-identity
    // selection is actually kept apart.
    await page.waitForTimeout(500)

    // Bob's own selection — not Alice's. (If the selection were stored per
    // browser rather than per identity, Bob would inherit CLUSTER_B.)
    await expect(page.locator('button[role=combobox]').first()).toContainText(CLUSTER_A)
  })
})
