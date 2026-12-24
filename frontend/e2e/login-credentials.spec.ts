/**
 * 集群凭据登录的 UI 链路（真实 Chromium，后端接口用 page.route 拦下）：
 *
 * 1. 地址模式里输入半截值（`zhangpeng`）→ 表单直接拦下，不发 /auth/login，
 *    也不把它当成 DNS 结论；
 * 2. 输入完整地址 → 去抖后把当前输入作为 `params.server` 发给
 *    `/auth/preflight/check`，面板渲染返回的检查项；
 * 3. 密码框/地址框带独立 name 与 `autocomplete`，避免浏览器密码管理器
 *    把保存的用户名填进 API Server 地址框（之前截图里的
 *    「地址框里是 zhangpeng、Token 框是一串点」）。
 */
import { test, expect } from '@playwright/test'
import type { Page } from '@playwright/test'

const CREDENTIALS_PROVIDER = {
  id: 'credentials',
  label: '集群凭证',
  uses_username: false,
  fields: [
    { name: 'kubeconfig', label: 'kubeconfig', type: 'textarea', required: false, hint: '三选一' },
    { name: 'server', label: 'API Server 地址', type: 'text', required: false },
    { name: 'bearer_token', label: 'Bearer Token', type: 'password', required: false },
    { name: 'cluster_user', label: '集群账号', type: 'text', required: false },
    { name: 'cluster_password', label: '集群密码', type: 'password', required: false },
    { name: 'insecure', label: '跳过 TLS 证书校验', type: 'checkbox', required: false },
  ],
}

async function installLoginMocks(page: Page) {
  await page.route('**/api/v1/auth/status', (route) =>
    route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({
        configured: true,
        provider: CREDENTIALS_PROVIDER,
        providers: [CREDENTIALS_PROVIDER],
        auth_required: true,
        client_session: false,
        session: null,
      }),
    }),
  )
  await page.route('**/api/v1/auth/login', (route) =>
    route.fulfill({
      status: 401, contentType: 'application/json',
      body: JSON.stringify({ detail: { code: 'invalid_credentials', message: 'should not be called' } }),
    }),
  )
  // 首个 GET /auth/preflight（无表单上下文）也要 mock，否则会走 preview 代理去连后端。
  await page.route(
    (url) => url.pathname === '/api/v1/auth/preflight',
    (route) =>
      route.fulfill({
        status: 200, contentType: 'application/json',
        body: JSON.stringify({
          provider: 'credentials',
          ready: true,
          checks: [
            { key: 'private_network', ok: true, label: '服务端允许连接内网 / 私网集群', detail: '', fix: '', fixable: false },
            { key: 'exec_plugins', ok: true, label: '服务端可用的 exec 凭据插件', detail: 'tsh', fix: '', fixable: false },
          ],
        }),
      }),
  )
}

test.describe('集群凭据登录', () => {
  test('半截地址被表单拦下，完整地址把 server 带给 preflight/check', async ({ page }) => {
    const preflightCalls: Array<{ provider: string; params: Record<string, string> }> = []
    await installLoginMocks(page)
    await page.route('**/api/v1/auth/preflight/check', (route) => {
      preflightCalls.push(route.request().postDataJSON())
      return route.fulfill({
        status: 200, contentType: 'application/json',
        body: JSON.stringify({
          provider: 'credentials',
          ready: false,
          checks: [
            { key: 'private_network', ok: true, label: '服务端允许连接内网 / 私网集群', detail: '', fix: '', fixable: false },
            {
              key: 'api_server_reachable', ok: false, label: '服务器能连上 API Server',
              detail: '端口连不上（连接超时或被拒）', fix: '确认这台服务器到该地址的网络可达', fixable: false,
            },
          ],
        }),
      })
    })

    await page.goto('/login')
    await expect(page.getByRole('button', { name: '用 API 地址和 Token' })).toBeVisible()
    await page.getByRole('button', { name: '用 API 地址和 Token' }).click()

    // 防止密码管理器把用户名填进地址框：独立 name + new-password。
    const server = page.locator('#login-server')
    const token = page.locator('#login-bearer_token')
    await expect(server).toHaveAttribute('name', 'k8s_api_server')
    await expect(server).toHaveAttribute('autocomplete', 'off')
    await expect(token).toHaveAttribute('name', 'k8s_bearer_token')
    await expect(token).toHaveAttribute('autocomplete', 'new-password')

    // 半截地址：表单拦下，不发登录请求。
    await server.fill('zhangpeng')
    await token.fill('tok')
    await page.getByRole('button', { name: '登录' }).click()
    await expect(page.getByRole('alert')).toContainText('API Server 地址不完整或格式不对')
    await expect(page).toHaveURL(/\/login$/)

    // 完整地址：停 500ms 后把当前值带给 preflight/check，并渲染结果。
    await server.fill('https://10.0.0.5:6443')
    await expect.poll(() => preflightCalls.at(-1)?.params.server).toBe('https://10.0.0.5:6443')
    expect(preflightCalls.at(-1)?.provider).toBe('credentials')
    await expect(page.locator('[data-preflight]')).toHaveAttribute('data-ready', 'false')
    await expect(page.locator('[data-preflight]')).toContainText('端口连不上（连接超时或被拒）')
  })
})
