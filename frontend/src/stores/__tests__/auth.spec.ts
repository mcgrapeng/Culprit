import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setActivePinia, createPinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import { useClusterStore } from '@/stores/cluster'
import { authApi, clustersApi } from '@/api/endpoints'

vi.mock('@/api/endpoints', () => ({
  authApi: {
    status: vi.fn(),
    login: vi.fn(),
    chooseCluster: vi.fn(),
    logout: vi.fn(),
  },
  clustersApi: { list: vi.fn().mockResolvedValue([]) },
  namespacesApi: { list: vi.fn().mockResolvedValue([]) },
}))

/** Teleport-shaped status: password + optional otp fields. */
const baseStatus = {
  configured: true,
  provider: {
    id: 'teleport',
    label: 'Teleport',
    fields: [
      { name: 'password', label: '密码', type: 'password', required: true },
      { name: 'otp', label: 'MFA 一次性码（6 位 TOTP）', type: 'otp', required: false },
    ],
  },
  auth_required: true,
  client_session: false,
  session: null,
}

describe('auth store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('starts unrequired and empty', () => {
    const store = useAuthStore()
    expect(store.required).toBe(false)
    expect(store.status).toBeNull()
    expect(store.busy).toBe(false)
  })

  it('refreshStatus marks required when auth demanded but no client session', async () => {
    vi.mocked(authApi.status).mockResolvedValueOnce(baseStatus)
    const store = useAuthStore()
    await store.refreshStatus()
    expect(store.status?.provider?.id).toBe('teleport')
    expect(store.status?.provider?.fields.map((f) => f.name)).toEqual(['password', 'otp'])
    expect(store.required).toBe(true)
  })

  it('refreshStatus skips login when this client already holds a session', async () => {
    vi.mocked(authApi.status).mockResolvedValueOnce({
      ...baseStatus,
      client_session: true,
      session: { username: 'alice' },
    })
    const store = useAuthStore()
    await store.refreshStatus()
    expect(store.required).toBe(false)
  })

  it('refreshStatus does not require login when server is open', async () => {
    vi.mocked(authApi.status).mockResolvedValueOnce({
      ...baseStatus, configured: false, provider: null, auth_required: false, client_session: false,
    })
    const store = useAuthStore()
    await store.refreshStatus()
    expect(store.required).toBe(false)
  })

  it('refreshStatus fails closed on network errors', async () => {
    // A status read failure must not let the router into an app shell (and
    // must not render the bearer-only copy as if the provider were absent).
    vi.mocked(authApi.status).mockRejectedValueOnce(new Error('network'))
    const store = useAuthStore()
    await store.refreshStatus()
    expect(store.status).toBeNull()
    expect(store.required).toBe(true)
  })

  it('login posts {username, fields} and keeps the gate armed until chooseCluster lands', async () => {
    vi.mocked(authApi.login).mockResolvedValueOnce({
      ok: true, kube_clusters: ['c1', 'c2'], message: '', clusters_error: null,
    })
    const store = useAuthStore()
    store.required = true
    const r = await store.login('alice', { password: 'hunter2', otp: '' })
    expect(authApi.login).toHaveBeenCalledWith('alice', { password: 'hunter2', otp: '' })
    expect(r?.kube_clusters).toEqual(['c1', 'c2'])
    expect(store.pendingClusters).toEqual(['c1', 'c2'])
    expect(store.required).toBe(true)
  })

  it('zero-cluster login keeps the gate armed', async () => {
    // No kubeconfig is written without chooseCluster; walking in would make
    // every data route answer 409.
    vi.mocked(authApi.login).mockResolvedValueOnce({
      ok: true, kube_clusters: [], message: 'ok', clusters_error: null,
    })
    const store = useAuthStore()
    store.required = true
    const r = await store.login('svc', { token: 's3cret' })
    expect(authApi.login).toHaveBeenCalledWith('svc', { token: 's3cret' })
    expect(r).not.toBeNull()
    expect(store.required).toBe(true)
    expect(store.error).toBeNull()
  })

  it('login failure surfaces backend message', async () => {
    vi.mocked(authApi.login).mockResolvedValueOnce({
      ok: false, kube_clusters: [], message: 'wrong password', clusters_error: null,
    })
    const store = useAuthStore()
    const r = await store.login('alice', { password: 'wrong', otp: '' })
    expect(r).toBeNull()
    expect(store.error).toBe('wrong password')
  })

  it('login network error captures axios-style string detail', async () => {
    vi.mocked(authApi.login).mockRejectedValueOnce({
      response: { data: { detail: 'bad gateway' } },
      message: 'Request failed',
    })
    const store = useAuthStore()
    const r = await store.login('alice', { password: 'x', otp: '' })
    expect(r).toBeNull()
    expect(store.error).toBe('bad gateway')
  })

  it('login network error unwraps dict detail (mfa_required)', async () => {
    vi.mocked(authApi.login).mockRejectedValueOnce({
      response: { data: { detail: { code: 'mfa_required', message: '需要 MFA 一次性码' } } },
      message: 'Request failed with status code 401',
    })
    const store = useAuthStore()
    const r = await store.login('alice', { password: 'x', otp: '' })
    expect(r).toBeNull()
    expect(store.error).toBe('需要 MFA 一次性码')
  })

  it('chooseCluster posts {cluster} and clears required', async () => {
    vi.mocked(authApi.chooseCluster).mockResolvedValueOnce({
      ok: true, cluster: 'c1', context: 'c1',
    })
    const store = useAuthStore()
    store.required = true
    store.pendingClusters = ['c1', 'c2']
    const ok = await store.chooseCluster('c1')
    expect(authApi.chooseCluster).toHaveBeenCalledWith('c1')
    expect(ok).toBe(true)
    expect(store.required).toBe(false)
    expect(store.pendingClusters).toEqual([])
    expect(store.error).toBeNull()
  })

  it('chooseCluster selects the kubeconfig context, not the Teleport cluster name', async () => {
    // The API's ?context= wants the kubeconfig context ("<proxy>-<cluster>"),
    // not the Teleport K8s cluster name ("pvg1s1-cloud") — picking the latter
    // makes every request 409.
    vi.mocked(authApi.chooseCluster).mockResolvedValueOnce({
      ok: true, cluster: 'pvg1s1-cloud', context: 'gt.internal.zhiman.tech-pvg1s1-cloud',
    })
    const store = useAuthStore()
    const ok = await store.chooseCluster('pvg1s1-cloud')
    expect(ok).toBe(true)
    expect(useClusterStore().activeCluster).toBe('gt.internal.zhiman.tech-pvg1s1-cloud')
  })

  it('chooseCluster refreshes the cluster list, so the top bar has options', async () => {
    // The boot-time scope load ran before the session existed (401 →
    // an empty list) and the post-login navigation is a router.replace,
    // which never remounts the app — so nothing loaded /clusters after the
    // login and the ClusterCombobox stayed empty.
    vi.mocked(authApi.chooseCluster).mockResolvedValueOnce({
      ok: true, cluster: 'c1', context: 'ctx-c1',
    })
    const store = useAuthStore()
    await store.chooseCluster('c1')
    expect(clustersApi.list).toHaveBeenCalled()
  })

  it('chooseCluster failure surfaces dict detail', async () => {
    vi.mocked(authApi.chooseCluster).mockRejectedValueOnce({
      response: { data: { detail: { code: 'unavailable', message: 'kubeconfig 写入失败' } } },
      message: 'Request failed',
    })
    const store = useAuthStore()
    store.required = true
    const ok = await store.chooseCluster('c1')
    expect(ok).toBe(false)
    expect(store.error).toBe('kubeconfig 写入失败')
    // gate stays armed so user can retry
    expect(store.required).toBe(true)
  })

  it('logout re-arms the gate and revokes the server session', async () => {
    vi.mocked(authApi.logout).mockResolvedValueOnce({ ok: true })
    const store = useAuthStore()
    store.required = false
    await store.logout()
    expect(store.required).toBe(true)
    expect(authApi.logout).toHaveBeenCalledOnce()
  })

  it('logout waits for the server before it resolves', async () => {
    // 以前是 `authApi.logout().catch(() => {})` —— 放着不管。后果是一个
    // 真实的竞态：登出请求还在路上，读者已经重新登录并拿到了新的
    // Set-Cookie；然后那个迟到的登出响应到了，它的 delete_cookie 把**新**
    // cookie 删了 —— 登录「成功」了，下一个请求却是 401。
    let release: (v: { ok: boolean }) => void = () => {}
    vi.mocked(authApi.logout).mockReturnValueOnce(
      new Promise<{ ok: boolean }>((resolve) => { release = resolve }),
    )
    const store = useAuthStore()

    let done = false
    const pending = store.logout().then(() => { done = true })
    await Promise.resolve()
    // 服务端还没答，登出就不算完。
    expect(done).toBe(false)

    release({ ok: true })
    await pending
    expect(done).toBe(true)
  })

  it('logout clears the scope so the next login loads it again', async () => {
    vi.mocked(authApi.logout).mockResolvedValueOnce({ ok: true })
    const store = useAuthStore()
    await store.logout()
    // The scope was wiped: the cluster store's reset() ran.
    expect(useClusterStore().activeCluster).toBeNull()
    expect(store.sessionOwner).toBeNull()
  })

  it('logout in open mode does not lock the reader out', async () => {
    // 开放模式没有会话可登出：登出之后读者应该直接走回去，而不是被永远
    // 挡在 /login 外面。
    //
    // 这条以前是无条件 `required = true`，在开放模式里是错的。而它变得
    // 致命，是因为 status 不再被整个清空 —— 守卫里那句
    // `if (auth.status === null) await auth.refreshStatus()` 不再触发，
    // 没人再去纠正 `required`，它就一直是 true。
    vi.mocked(authApi.status).mockResolvedValueOnce({
      ...baseStatus, configured: false, provider: null, auth_required: false,
    })
    vi.mocked(authApi.logout).mockResolvedValueOnce({ ok: true })
    const store = useAuthStore()
    await store.refreshStatus()
    expect(store.required).toBe(false)

    await store.logout()
    // The deployment does not demand a login, so the gate stays open.
    expect(store.required).toBe(false)
    // But the provider's fields are untouched — the login form is drawn from them.
    expect(store.status).not.toBeNull()
  })

  it('logout in a deployment that demands a login keeps the gate armed', async () => {
    vi.mocked(authApi.status).mockResolvedValueOnce(baseStatus)
    vi.mocked(authApi.logout).mockResolvedValueOnce({ ok: true })
    const store = useAuthStore()
    await store.refreshStatus()
    expect(store.required).toBe(true)

    await store.logout()
    expect(store.required).toBe(true)
  })

  it('login records who the session belongs to', async () => {
    vi.mocked(authApi.login).mockResolvedValueOnce({
      ok: true, kube_clusters: [], message: 'ok', clusters_error: null, username: 'alice',
    })
    const store = useAuthStore()
    await store.login('alice', { token: 'x' })
    expect(store.sessionOwner).toBe('alice')
  })

  it('zero-cluster login does not load an app scope', async () => {
    vi.mocked(authApi.login).mockResolvedValueOnce({
      ok: true, kube_clusters: [], message: 'ok', clusters_error: null, username: 'svc',
    })
    const store = useAuthStore()
    await store.login('svc', { token: 'x' })
    expect(clustersApi.list).not.toHaveBeenCalled()
    expect(store.required).toBe(true)
  })

  it('loadScope asks for the current session’s owner', async () => {
    const store = useAuthStore()
    store.sessionOwner = 'alice'
    await store.loadScope()
    expect(clustersApi.list).toHaveBeenCalled()
  })

  it('requireLogin drops the scope — the session it belonged to is gone', async () => {
    // 会话没了（401），范围也就没了。屏幕上还留着上一个会话的集群选择，
    // 下一个登录的人就会继承它 —— 而那个集群在他的会话里不存在。
    vi.mocked(authApi.status).mockResolvedValueOnce({
      ...baseStatus, client_session: true, session: { username: 'alice' },
    })
    const store = useAuthStore()
    await store.refreshStatus()
    const clusterStore = useClusterStore()
    clusterStore.activeCluster = 'alice-cluster'

    store.requireLogin()

    expect(clusterStore.activeCluster).toBeNull()
    expect(store.required).toBe(true)
    // The provider's fields stay — the login form is drawn from them.
    expect(store.status?.provider?.id).toBe('teleport')
    expect(store.status?.client_session).toBe(false)
  })

  it('a login records the identity from the response, not from the typed name', async () => {
    // 登录响应带的是**插件认出来的身份**（事实），输入框里那个是**声明**。
    // 用声明当归属，等于让一个人把别人的选择领走。
    vi.mocked(authApi.login).mockResolvedValueOnce({
      ok: true, kube_clusters: [], message: 'ok', clusters_error: null, username: 'real-alice',
    })
    vi.mocked(authApi.status).mockResolvedValueOnce({
      ...baseStatus, client_session: true, session: { username: 'real-alice' },
    })
    const store = useAuthStore()
    await store.login('someone-else', { token: 'x' })
    expect(store.sessionOwner).toBe('real-alice')
  })

  it('the post-login status refresh cannot move the owner into the shared bucket', async () => {
    // 服务端这一轮没能认出身份（session 是 null）—— 那也不能把一个**已知**
    // 的身份改成 'open'。'open' 是所有身份共用的桶：写进去的选择，下一个
    // 登录的人就继承了，而那个集群在他的会话里不存在。
    vi.mocked(authApi.login).mockResolvedValueOnce({
      ok: true, kube_clusters: [], message: 'ok', clusters_error: null, username: 'alice',
    })
    vi.mocked(authApi.status).mockResolvedValueOnce({
      ...baseStatus, client_session: false, session: null,
    })
    const store = useAuthStore()
    await store.login('alice', { token: 'x' })
    expect(store.sessionOwner).toBe('alice')
  })

  it('the post-login status refresh cannot clear a pending cluster step', async () => {
    // 多于一个集群时必须先选集群才能进应用。status 刷新**不能**覆盖这个
    // 判断 —— 它只管「有没有会话」，不管「还要不要选集群」。
    //
    // `required` 的语义是「这个浏览器必须登录」：它在登录**之前**被置
    // true（守卫 / refreshStatus），由 chooseCluster 收尾。status 刷新读
    // 到「有会话」也不该动它 —— 集群还没选。
    vi.mocked(authApi.login).mockResolvedValueOnce({
      ok: true, kube_clusters: ['a', 'b'], message: 'ok', clusters_error: null, username: 'alice',
    })
    vi.mocked(authApi.status).mockResolvedValueOnce({
      ...baseStatus, client_session: true, session: { username: 'alice' },
    })
    const store = useAuthStore()
    store.required = true
    await store.login('alice', { token: 'x' })
    // Still required: the cluster step has not happened yet.
    expect(store.required).toBe(true)
    expect(store.pendingClusters).toEqual(['a', 'b'])
  })

  it('chooseCluster stores the selection under the session owner, not the shared bucket', async () => {
    // 归属是在 loadScope() 里认下的（claimOwner），而 setCluster() 把选择
    // **存下来**。归属没定就存 → 存进 'open' → 下一个人继承。
    localStorage.clear()
    vi.mocked(authApi.login).mockResolvedValueOnce({
      ok: true, kube_clusters: ['a', 'b'], message: 'ok', clusters_error: null, username: 'alice',
    })
    vi.mocked(authApi.status).mockResolvedValueOnce({
      ...baseStatus, client_session: true, session: { username: 'alice' },
    })
    vi.mocked(authApi.chooseCluster).mockResolvedValueOnce({
      ok: true, cluster: 'a', context: 'ctx-a',
    } as never)
    const store = useAuthStore()
    await store.login('alice', { token: 'x' })
    await store.chooseCluster('a')

    const book = JSON.parse(localStorage.getItem('culprit.selection.v3') ?? '{}')
    expect(book.alice).toBeDefined()
    expect(book.open).toBeUndefined()
  })

  it('logout failure surfaces an error and blocks silent re-entry', async () => {
    vi.mocked(authApi.status).mockResolvedValueOnce(baseStatus)
    vi.mocked(authApi.logout).mockRejectedValueOnce(new Error('network down'))
    const store = useAuthStore()
    await store.refreshStatus()
    await store.logout()
    expect(store.logoutFailed).toBe(true)
    expect(store.required).toBe(true)
    expect(store.error).toBeTruthy()
    expect(useClusterStore().activeCluster).toBeNull()

    // Reload/status refresh still sees the old server session: do NOT
    // silently log the reader back in.
    vi.mocked(authApi.status).mockResolvedValueOnce({
      ...baseStatus, client_session: true, session: { username: 'alice' },
    })
    await store.refreshStatus()
    expect(store.required).toBe(true)

    // A fresh login clears the failed-logout state.
    vi.mocked(authApi.login).mockResolvedValueOnce({
      ok: true, kube_clusters: ['ctx-a'], message: 'ok', clusters_error: null, username: 'alice',
    })
    await store.login('alice', { token: 'x' })
    expect(store.logoutFailed).toBe(false)
  })

  it('logout → relogin restores the saved cluster and namespace', async () => {
    localStorage.clear()
    const rows = [
      { name: 'ctx-prod', cluster: '', user: '', namespace: '', is_current: true },
      { name: 'ctx-staging', cluster: '', user: '', namespace: '', is_current: false },
    ]
    vi.mocked(clustersApi.list).mockResolvedValue(rows as never)
    vi.mocked(authApi.login).mockResolvedValue({
      ok: true, kube_clusters: ['ctx-prod', 'ctx-staging'],
      message: 'ok', clusters_error: null, username: 'alice',
    })
    vi.mocked(authApi.status).mockResolvedValue({
      ...baseStatus, client_session: true, session: { username: 'alice' },
    })
    vi.mocked(authApi.chooseCluster).mockResolvedValue({
      ok: true, cluster: 'ctx-prod', context: 'ctx-prod',
    })
    vi.mocked(authApi.logout).mockResolvedValue({ ok: true })

    const store = useAuthStore()
    const clusters = useClusterStore()
    await store.login('alice', { token: 'x' })
    await store.chooseCluster('ctx-prod')
    clusters.setNamespace('payments')
    expect(clusters.activeCluster).toBe('ctx-prod')
    expect(clusters.activeNamespace).toBe('payments')

    await store.logout()
    expect(useClusterStore().activeCluster).toBeNull()

    await store.login('alice', { token: 'x' })
    await store.chooseCluster('ctx-prod')
    expect(clusters.activeCluster).toBe('ctx-prod')
    expect(clusters.activeNamespace).toBe('payments')
  })
})