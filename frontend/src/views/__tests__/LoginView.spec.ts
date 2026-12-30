/**
 * 登录页回归测试：默认直接给表单，字段只留当前这一屏用得到的。
 */
import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest'
import { mount, flushPromises, enableAutoUnmount } from '@vue/test-utils'
import { createPinia, setActivePinia, type Pinia } from 'pinia'
import LoginView from '@/views/LoginView.vue'
import { authApi, clustersApi, namespacesApi } from '@/api/endpoints'
import { useAuthStore } from '@/stores/auth'
import { useClusterStore } from '@/stores/cluster'
import { getI18n } from '@/i18n'

vi.mock('@/api/endpoints', () => ({
  authApi: {
    status: vi.fn(),
    preflight: vi.fn().mockResolvedValue({ provider: 'teleport', ready: true, checks: [] }),
    preparePreflight: vi.fn().mockResolvedValue({ provider: 'teleport', ready: true, checks: [] }),
    login: vi.fn(),
    chooseCluster: vi.fn(),
    kubeClusters: vi.fn(),
    logout: vi.fn().mockResolvedValue({ ok: true }),
  },
  clustersApi: { list: vi.fn().mockResolvedValue([]) },
  namespacesApi: { list: vi.fn().mockResolvedValue([]) },
}))

// 上一个测试挂载的组件在 beforeEach 里被 innerHTML='' 抹掉 DOM 却未 unmount，
// 残留的异步更新会打空（nextSibling of null）。用 auto-unmount 正规清理。
enableAutoUnmount(afterEach)

const routeQuery: { next?: string } = {}
const routerReplace = vi.fn()
vi.mock('vue-router', () => ({
  useRoute: () => ({ query: routeQuery }),
  useRouter: () => ({ replace: routerReplace }),
}))

const teleportStatus = {
  configured: true,
  provider: {
    id: 'teleport',
    label: 'Teleport',
    uses_username: true,
    fields: [
      { name: 'password', label: '密码', type: 'password', required: true, hint: '你的 Teleport 账号密码' },
      { name: 'otp', label: 'MFA 一次性码', type: 'otp', required: false, advanced: true, hint: '账号开了 MFA 才需要' },
    ],
  },
  auth_required: true,
  client_session: false,
  session: null,
}

const credentialsStatus = {
  configured: true,
  provider: {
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
  },
  auth_required: true,
  client_session: false,
  session: null,
}

const jumpserverProvider = {
  id: 'jumpserver',
  label: 'JumpServer（连接令牌）',
  uses_username: true,
  fields: [
    { name: 'password', label: '密码', type: 'password', required: true, hint: '你的 JumpServer 账号密码' },
    { name: 'otp', label: 'MFA 一次性码', type: 'otp', required: false, advanced: true },
    { name: 'jumpserver_url', label: 'JumpServer 地址', type: 'text', required: true },
    { name: 'jumpserver_org', label: '组织 ID', type: 'text', required: false, advanced: true },
    { name: 'koko_port', label: 'KoKo SSH 端口', type: 'text', required: false, advanced: true },
    { name: 'insecure_host_key', label: '跳过主机密钥校验', type: 'checkbox', required: false, advanced: true },
  ],
}

async function mountLogin() {
  const wrapper = mount(LoginView, {
    global: { plugins: [pinia, getI18n()] },
  })
  await flushPromises()
  return wrapper
}

async function mountWith(status: unknown) {
  vi.mocked(authApi.status).mockResolvedValue(status as any)
  const auth = useAuthStore()
  await auth.refreshStatus()
  return mountLogin()
}

let pinia: Pinia

beforeEach(() => {
  pinia = createPinia()
  setActivePinia(pinia)
  getI18n().global.locale.value = 'zh-CN'
  routerReplace.mockClear()
  localStorage.clear()
  delete routeQuery.next
  vi.clearAllMocks()
  vi.mocked(authApi.logout).mockResolvedValue({ ok: true })
  // clearAllMocks 只抹调用记录，不抹 mockResolvedValue —— 单测里改过
  // preflight 的返回值后，下一个用例会吃到上一个用例的残留。
  vi.mocked(authApi.preflight).mockResolvedValue({ provider: 'teleport', ready: true, checks: [] })
})

describe('LoginView 默认就一张简单表单', () => {
  it('Teleport：默认只有用户名和密码，没有左栏说明、没有方式选择首页、验证码收起', async () => {
    const w = await mountWith(teleportStatus)
    expect(w.find('#login-user').exists()).toBe(true)
    expect(w.find('#login-password').exists()).toBe(true)
    expect(w.find('#login-otp').exists()).toBe(false)
    expect(w.find('aside').exists()).toBe(false)
    expect(w.text()).not.toContain('第一次用')
    expect(w.text()).not.toContain('AUTH_PROVIDER')
    // 插件给的 hint 现在**铺在界面上**（每字段一行小字）。
    //
    // 这一条原来断言 `not.toContain` —— 那时 `LoginField.vue` 从不渲染
    // `field.hint`，于是 JumpServer 全部 10 个字段的指引（`known_hosts` 那句
    // 「ssh-keyscan -p <端口> <主机> 的输出」）读者一个字都看不到，只能对着
    // 空框猜。后端契约 `test_every_field_carries_a_hint` 写的是「hint 住在
    // 插件里，**前端只负责把它显示出来**」—— 两处只能留一处，留的是契约。
    expect(w.text()).toContain('你的 Teleport 账号密码')
  })

  it('MFA 验证码：点「填验证码」展开；清空收起后提交发空串', async () => {
    vi.mocked(authApi.login).mockResolvedValue({
      ok: true, kube_clusters: [], message: 'ok', clusters_error: null,
    })
    const w = await mountWith(teleportStatus)
    await w.find('[data-toggle-mfa]').trigger('click')
    expect(w.find('#login-otp').exists()).toBe(true)
    await w.find('#login-otp').setValue('123456')
    await w.find('#login-user').setValue('alice')
    await w.find('#login-password').setValue('secret')
    await w.find('form').trigger('submit')
    await flushPromises()
    expect(authApi.login).toHaveBeenCalledWith(
      'alice', { password: 'secret', otp: '123456' }, 'teleport',
    )
  })

  it('服务端返回 mfa_required：自动展开验证码框，并把焦点放过去', async () => {
    const auth = useAuthStore()
    vi.mocked(authApi.login).mockRejectedValue({
      response: { data: { detail: { code: 'mfa_required', message: '需要验证码' } } },
    })
    const w = await mountWith(teleportStatus)
    await w.find('#login-user').setValue('alice')
    await w.find('#login-password').setValue('secret')
    await w.find('form').trigger('submit')
    await flushPromises()

    expect(auth.errorCode).toBe('mfa_required')
    expect(w.find('#login-otp').exists()).toBe(true)
  })

  it('集群凭证：不显示「用户名」，默认只有一个 kubeconfig 框，绝不把其它模式的值混进去', async () => {
    vi.mocked(authApi.login).mockResolvedValue({
      ok: true, kube_clusters: [], message: 'ok', clusters_error: null,
    })
    const w = await mountWith(credentialsStatus)
    expect(w.find('#login-user').exists()).toBe(false)
    expect(w.find('textarea#login-kubeconfig').exists()).toBe(true)
    expect(w.find('#login-server').exists()).toBe(false)
    expect(w.find('#login-bearer_token').exists()).toBe(false)
    expect(w.find('#login-cluster_user').exists()).toBe(false)

    // 先在 kubeconfig 框里写点内容，再切到「地址 + Token」—— kubeconfig 不得一起发出去。
    await w.find('textarea#login-kubeconfig').setValue('apiVersion: v1\n')
    await w.find('[data-cred-mode="server"]').trigger('click')
    expect(w.find('textarea#login-kubeconfig').exists()).toBe(false)
    expect(w.find('#login-server').exists()).toBe(true)
    expect(w.find('#login-bearer_token').exists()).toBe(true)
    expect(w.find('#login-cluster_user').exists()).toBe(false)

    await w.find('#login-server').setValue('https://10.0.0.5:6443')
    await w.find('#login-bearer_token').setValue('tok-1')
    await w.find('input#login-insecure').setValue(true)
    await w.find('form').trigger('submit')
    await flushPromises()

    expect(authApi.login).toHaveBeenCalledWith('', {
      kubeconfig: '',
      server: 'https://10.0.0.5:6443',
      bearer_token: 'tok-1',
      cluster_user: '',
      cluster_password: '',
      insecure: 'true',
    }, 'credentials')
  })

  it('集群凭证「用账号密码」切换后只发账号密码；粘贴 kubeconfig 原样保留换行', async () => {
    // 第一次提交用失败响应：成功后 0 个集群会切到 noClusters 屏（见 master 的
    // 无集群状态），表单就不在 DOM 里了。
    vi.mocked(authApi.login).mockResolvedValue({
      ok: false, kube_clusters: [], message: 'nope', clusters_error: null,
    })
    const w = await mountWith(credentialsStatus)

    await w.find('[data-cred-mode="server"]').trigger('click')
    await w.find('[data-toggle-basic]').trigger('click')
    expect(w.find('#login-bearer_token').exists()).toBe(false)
    expect(w.find('#login-cluster_user').exists()).toBe(true)
    await w.find('#login-server').setValue('https://k8s:6443')
    await w.find('#login-cluster_user').setValue('ops')
    await w.find('#login-cluster_password').setValue('pw')
    await w.find('form').trigger('submit')
    await flushPromises()
    expect(authApi.login).toHaveBeenLastCalledWith('', expect.objectContaining({
      server: 'https://k8s:6443', cluster_user: 'ops', cluster_password: 'pw', bearer_token: '',
    }), 'credentials')

    // 第二次只用 kubeconfig 模式提交，仍然用失败响应保证表单不跳走。

    // 登录成功后表单会被空状态替换，粘贴 kubeconfig 用一张新表单验证。
    const w2 = await mountWith(credentialsStatus)
    const yaml = 'apiVersion: v1\nkind: Config\ncontexts: []\n'
    await w2.find('textarea#login-kubeconfig').setValue(yaml)
    await w2.find('form').trigger('submit')
    await flushPromises()
    expect(authApi.login).toHaveBeenLastCalledWith('', expect.objectContaining({
      kubeconfig: yaml, server: '', cluster_user: '',
    }), 'credentials')
  })

  it('集群凭据空表单给明确提示，不发请求', async () => {
    const w = await mountWith(credentialsStatus)
    await w.find('form').trigger('submit')
    await flushPromises()
    expect(authApi.login).not.toHaveBeenCalled()
    expect(w.text()).toContain('请粘贴 kubeconfig 内容')
  })

  it('集群凭据：半截地址按输入错误拦下，不发请求、不报 DNS 结论', async () => {
    const w = await mountWith(credentialsStatus)
    await w.find('[data-cred-mode="server"]').trigger('click')
    await w.find('#login-server').setValue('alice')
    await w.find('#login-bearer_token').setValue('tok')
    await w.find('form').trigger('submit')
    await flushPromises()
    expect(authApi.login).not.toHaveBeenCalled()
    expect(w.text()).toContain('API Server 地址不完整或格式不对')
  })

  it('集群凭据：密码框用 new-password、字段 name 独立，防止密码管理器把用户名填进地址框', async () => {
    const w = await mountWith(credentialsStatus)
    await w.find('[data-cred-mode="server"]').trigger('click')
    const server = w.find('#login-server').element as HTMLInputElement
    const token = w.find('#login-bearer_token').element as HTMLInputElement
    expect(server.getAttribute('name')).toBe('k8s_api_server')
    expect(server.getAttribute('autocomplete')).toBe('off')
    expect(token.getAttribute('name')).toBe('k8s_bearer_token')
    expect(token.getAttribute('autocomplete')).toBe('new-password')
  })

  it('JumpServer：地址在用户名密码旁边，8 个高级字段全收在「高级设置」里', async () => {
    vi.mocked(authApi.login).mockResolvedValue({
      ok: true, kube_clusters: [], message: 'ok', clusters_error: null,
    })
    const w = await mountWith({
      ...teleportStatus, provider: jumpserverProvider, providers: [jumpserverProvider],
    })
    expect(w.find('#login-jumpserver_url').exists()).toBe(true)
    expect(w.find('#login-user').exists()).toBe(true)
    expect(w.find('#login-password').exists()).toBe(true)
    expect(w.find('#login-jumpserver_org').exists()).toBe(false)
    expect(w.find('#login-koko_port').exists()).toBe(false)
    expect(w.find('#login-otp').exists()).toBe(false)

    await w.find('[data-toggle-advanced]').trigger('click')
    expect(w.find('#login-jumpserver_org').exists()).toBe(true)
    expect(w.find('#login-koko_port').exists()).toBe(true)
    expect(w.find('input#login-insecure_host_key').exists()).toBe(true)

    await w.find('#login-jumpserver_url').setValue('https://jms.example.com')
    await w.find('#login-user').setValue('bob')
    await w.find('#login-password').setValue('pw')
    await w.find('form').trigger('submit')
    await flushPromises()
    expect(authApi.login).toHaveBeenCalledWith('bob', expect.objectContaining({
      jumpserver_url: 'https://jms.example.com', password: 'pw', otp: '', jumpserver_org: '',
    }), 'jumpserver')
  })

  it('标签跟随界面语言，第三方插件字段退回后端 label', async () => {
    const w = await mountWith({
      configured: true,
      provider: {
        id: 'custom', label: 'Custom', uses_username: true,
        fields: [{ name: 'sso_ticket', label: 'SSO 工单', type: 'text', required: true }],
      },
      auth_required: true, client_session: false, session: null,
    })
    expect(w.text()).toContain('SSO 工单')

    getI18n().global.locale.value = 'en-US'
    await w.vm.$nextTick()
    expect(w.text()).toContain('Username')
  })

  it('多种方式并存：默认直接展示第一种表单，一排标签可切换，不再需要返回键', async () => {
    const status = {
      configured: true, provider: null,
      providers: [
        { ...teleportStatus.provider },
        { ...credentialsStatus.provider, label: '集群凭证' },
        jumpserverProvider,
      ],
      auth_required: true, client_session: false, session: null,
    }
    const w = await mountWith(status)
    expect(w.find('[data-provider="teleport"]').attributes('aria-pressed')).toBe('true')
    expect(w.find('#login-user').exists()).toBe(true)
    expect(w.find('#login-password').exists()).toBe(true)
    expect(w.find('[data-back-to-methods]').exists()).toBe(false)

    await w.find('[data-provider="credentials"]').trigger('click')
    expect(w.find('textarea#login-kubeconfig').exists()).toBe(true)
    expect(w.find('#login-user').exists()).toBe(false)

    await w.find('[data-provider="teleport"]').trigger('click')
    expect(w.find('#login-password').exists()).toBe(true)
  })

  it('JumpServer 是可选的登录方式：多方式并存时可直接切换并使用', async () => {
    vi.mocked(authApi.login).mockResolvedValue({
      ok: true, kube_clusters: [], message: 'ok', clusters_error: null,
    })
    const w = await mountWith({
      configured: true, provider: null,
      providers: [
        { ...teleportStatus.provider },
        { ...credentialsStatus.provider, label: '集群凭证' },
        jumpserverProvider,
      ],
      auth_required: true, client_session: false, session: null,
    })
    const tab = w.find('[data-provider="jumpserver"]')
    expect(tab.attributes('disabled')).toBeUndefined()
    expect(tab.text()).toContain('JumpServer')
    await tab.trigger('click')
    expect(w.find('#login-jumpserver_url').exists()).toBe(true)
    expect(tab.attributes('aria-pressed')).toBe('true')
  })

  it('集群凭据也有前置检查，并把它填的 API Server 地址带给检查', async () => {
    vi.mocked(authApi.preflight).mockResolvedValue({ provider: 'credentials', ready: true, checks: [] } as any)
    const w = await mountWith({
      configured: true, provider: null,
      providers: [
        { ...teleportStatus.provider },
        { ...credentialsStatus.provider, label: '集群凭证' },
      ],
      auth_required: true, client_session: false, session: null,
    })
    await w.find('[data-provider="credentials"]').trigger('click')
    await flushPromises()
    expect(authApi.preflight).toHaveBeenCalledWith('credentials', {})

    vi.mocked(authApi.preflight).mockClear()
    vi.useFakeTimers()
    await w.find('[data-cred-mode="server"]').trigger('click')
    await w.find('#login-server').setValue('https://10.0.0.5:6443')
    await vi.advanceTimersByTimeAsync(600)
    vi.useRealTimers()
    expect(authApi.preflight).toHaveBeenCalledWith('credentials', {
      server: 'https://10.0.0.5:6443',
    })
  })

  it('只提交 provider 声明的字段，不夹带额外键', async () => {
    vi.mocked(authApi.login).mockResolvedValue({
      ok: true, kube_clusters: [], message: 'ok', clusters_error: null,
    })
    const w = await mountWith({
      configured: true,
      provider: {
        id: 'token', label: '访问令牌', uses_username: false,
        fields: [{ name: 'token', label: '访问令牌', type: 'password', required: true }],
      },
      auth_required: true, client_session: false, session: null,
    })
    await w.find('#login-token').setValue('tok')
    await w.find('form').trigger('submit')
    await flushPromises()
    expect(authApi.login).toHaveBeenCalledWith('', { token: 'tok' }, 'token')
  })

  it('开放模式与 bearer-only 都给直接可读的说明，不画空表单', async () => {
    // 开放模式现在是**显式**开关：`open_mode` 才是有「直接进入」的那一种。
    const wOpen = await mountWith({
      configured: false, provider: null,
      auth_required: false, open_mode: true, client_session: false, session: null,
    })
    expect(wOpen.text()).toContain('直接进入')
    expect(wOpen.find('form').exists()).toBe(false)

    const wBearer = await mountWith({
      configured: false, provider: null,
      auth_required: true, client_session: false, session: null,
    })
    expect(wBearer.text()).toContain('Authorization: Bearer')
    expect(wBearer.find('form').exists()).toBe(false)
  })

  it('没配认证方式且没开开放模式时，说清该设什么 —— 不给一张点了就 401 的入口', async () => {
    const w = await mountWith({
      configured: false, provider: null,
      auth_required: true, open_mode: false, auth_unconfigured: true,
      client_session: false, session: null,
    })
    expect(w.text()).toContain('还没有配置登录方式')
    expect(w.text()).toContain('ALLOW_OPEN_MODE=true')
    expect(w.find('form').exists()).toBe(false)
    expect(w.text()).not.toContain('直接进入')
  })
})

describe('LoginView 登录后去向与集群列举失败保护', () => {
  async function submitTeleport(w: Awaited<ReturnType<typeof mountWith>>) {
    await w.find('#login-user').setValue('alice')
    await w.find('#login-password').setValue('secret')
    await w.find('form').trigger('submit')
    await flushPromises()
  }

  it('集群列举失败时停在登录页并提供重试', async () => {
    vi.mocked(authApi.login).mockResolvedValue({
      ok: true, kube_clusters: [], message: 'ok', clusters_error: 'tsh kube ls 失败',
    })
    const w = await mountWith(teleportStatus)
    await submitTeleport(w)
    expect(routerReplace).not.toHaveBeenCalled()
    expect(w.text()).toContain('tsh kube ls')
    expect(w.text()).toContain('重试')
  })

  it('重试成功后展示集群选择', async () => {
    vi.mocked(authApi.login).mockResolvedValue({
      ok: true, kube_clusters: [], message: 'ok', clusters_error: 'boom',
    })
    vi.mocked(authApi.kubeClusters).mockResolvedValue(['prod-east', 'staging-eu'] as any)
    const w = await mountWith(teleportStatus)
    await submitTeleport(w)

    const retry = w.findAll('button').find((b) => b.text().includes('重试'))!
    await retry.trigger('click')
    await flushPromises()
    expect(useAuthStore().clustersError).toBeNull()
    expect(w.find('#login-cluster').exists()).toBe(true)
  })

  it('0 个集群停在登录页并给出明确空状态', async () => {
    vi.mocked(authApi.login).mockResolvedValue({
      ok: true, kube_clusters: [], message: 'ok', clusters_error: null,
    })
    const w = await mountWith(teleportStatus)
    await submitTeleport(w)
    expect(routerReplace).not.toHaveBeenCalled()
    expect(w.find('[data-testid="login-no-clusters"]').exists()).toBe(true)
    expect(useAuthStore().required).toBe(true)
  })

  it('1 个集群自动选中并跳转', async () => {
    vi.mocked(authApi.login).mockResolvedValue({
      ok: true, kube_clusters: ['prod'], message: 'ok', clusters_error: null,
    })
    vi.mocked(authApi.chooseCluster).mockResolvedValue({
      ok: true, cluster: 'prod', context: 'prod',
    } as any)
    vi.mocked(clustersApi.list).mockResolvedValue([
      { name: 'prod', cluster: '', user: '', namespace: '', is_current: true },
    ] as never)
    routeQuery.next = '/pods'
    const w1 = await mountWith(teleportStatus)
    await submitTeleport(w1)
    expect(authApi.chooseCluster).toHaveBeenCalledWith('prod')
    expect(routerReplace).toHaveBeenCalledWith('/pods')
  })

  it('读不到 /auth/status 时给出可重试错误，不误显示 bearer-only', async () => {
    vi.mocked(authApi.status).mockResolvedValueOnce(teleportStatus as any)
    const auth = useAuthStore()
    const w = await mountLogin()
    expect(w.find('[data-testid="login-status-unavailable"]').exists()).toBe(true)
    expect(w.text()).not.toContain('Authorization')

    await w.find('[data-testid="login-status-unavailable"] button').trigger('click')
    await flushPromises()
    expect(auth.status?.provider?.id).toBe('teleport')
    expect(w.find('#login-user').exists()).toBe(true)
  })

  it('登录后预选上次用过的集群并恢复其命名空间', async () => {
    localStorage.setItem('culprit.selection.v3', JSON.stringify({
      alice: { cluster: 'prod-east', namespace: 'payments' },
    }))
    vi.mocked(authApi.login).mockResolvedValue({
      ok: true, kube_clusters: ['prod-east', 'staging-eu'],
      message: 'ok', clusters_error: null, username: 'alice',
    } as any)
    vi.mocked(clustersApi.list).mockResolvedValue([
      { name: 'prod-east', cluster: '', user: '', namespace: '', is_current: true },
      { name: 'staging-eu', cluster: '', user: '', namespace: '', is_current: false },
    ] as never)
    vi.mocked(authApi.chooseCluster).mockResolvedValue({
      ok: true, cluster: 'prod-east', context: 'prod-east',
    } as any)
    const w = await mountWith(teleportStatus)
    await submitTeleport(w)
    expect(w.find('#login-cluster').exists()).toBe(true)
    await w.find('#login-pick-form').trigger('submit')
    await flushPromises()
    expect(authApi.chooseCluster).toHaveBeenCalledWith('prod-east')
    const clusters = useClusterStore()
    expect(clusters.activeCluster).toBe('prod-east')
    expect(clusters.activeNamespace).toBe('payments')
  })
})
