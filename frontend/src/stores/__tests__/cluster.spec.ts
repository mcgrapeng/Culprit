import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setActivePinia, createPinia } from 'pinia'
import { useClusterStore } from '@/stores/cluster'
import { clustersApi, namespacesApi } from '@/api/endpoints'

vi.mock('@/api/endpoints', () => ({
  clustersApi: { list: vi.fn() },
  namespacesApi: { list: vi.fn() },
}))

const STORAGE_KEY = 'culprit.selection.v3'

function clusterRow(name: string, isCurrent = false) {
  return { name, cluster: '', user: '', namespace: '', is_current: isCurrent }
}

describe('cluster store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    localStorage.clear()
    vi.clearAllMocks()
    vi.mocked(namespacesApi.list).mockResolvedValue([] as never)
  })
  afterEach(() => {
    localStorage.clear()
    vi.restoreAllMocks()
  })

  it('loads clusters and picks the current one', async () => {
    vi.mocked(clustersApi.list).mockResolvedValueOnce([
      clusterRow('a'), clusterRow('b', true),
    ] as never)
    const store = useClusterStore()
    await store.loadScope('open')
    expect(store.activeCluster).toBe('b')
  })

  it('falls back to first cluster when none is_current', async () => {
    vi.mocked(clustersApi.list).mockResolvedValueOnce([
      clusterRow('a'), clusterRow('b'),
    ] as never)
    const store = useClusterStore()
    await store.loadScope('open')
    expect(store.activeCluster).toBe('a')
  })

  it('preserves existing selection when reloading clusters', async () => {
    // 选择是**存下来的**（reader 选过、重载后还在），不是内存里随手设的
    // 一个值。归属从 null 变成 'open' 时会把内存里的选择清掉再从存储里
    // 读回来 —— 所以这条要走真实路径：先存下来，再载入。
    localStorage.setItem(STORAGE_KEY, JSON.stringify({
      open: { cluster: 'a', namespace: '_all' },
    }))
    vi.mocked(clustersApi.list).mockResolvedValueOnce([
      clusterRow('a'), clusterRow('b', true),
    ] as never)
    const store = useClusterStore()
    await store.loadScope('open')
    expect(store.activeCluster).toBe('a')  // kept the user's choice
  })

  it('drops a restored selection the current login cannot see', async () => {
    // Alice picked prod-east and logged out; Bob logs in and only has
    // staging-eu. Keeping prod-east makes every request carry a context his
    // session kubeconfig lacks → 409 on every page.
    localStorage.setItem(STORAGE_KEY, JSON.stringify({
      alice: { cluster: 'prod-east', namespace: 'payments' },
    }))
    vi.mocked(clustersApi.list).mockResolvedValueOnce([
      clusterRow('staging-eu', true),
    ] as never)
    const store = useClusterStore()
    await store.loadScope('bob')
    expect(store.activeCluster).toBe('staging-eu')   // re-synced, not left stale
    expect(store.activeNamespace).toBe('_all')
  })

  it('rekeys the namespace cache per cluster', async () => {
    // The old setup captured `computed(...).value` once (always "none"), so
    // the second cluster's namespaces came from the first cluster's cache.
    vi.mocked(clustersApi.list).mockResolvedValue([
      clusterRow('prod', true), clusterRow('staging'),
    ] as never)
    vi.mocked(namespacesApi.list)
      .mockResolvedValueOnce([{ name: 'prod-only', status: 'Active', labels: {}, age: null }] as never)
      .mockResolvedValueOnce([{ name: 'staging-only', status: 'Active', labels: {}, age: null }] as never)

    const store = useClusterStore()
    await store.loadScope('open')
    await store.setCluster('prod')
    expect(store.namespaces.map((n) => n.name)).toEqual(['prod-only'])

    await store.setCluster('staging')
    expect(store.namespaces.map((n) => n.name)).toEqual(['staging-only'])
    // Different key per cluster → the fetcher really ran twice.
    expect(namespacesApi.list).toHaveBeenCalledTimes(2)
  })

  it('reset() clears the scope and every cached snapshot', () => {
    const store = useClusterStore()
    store.activeCluster = 'prod'
    store.activeNamespace = 'payments'
    store.setNamespace('payments')
    localStorage.setItem('cached:cache:namespaces:prod', '{"value":["a"],"ts":1}')
    localStorage.setItem('cached:cache:nodes:prod', '{"value":[],"ts":1}')
    localStorage.setItem('culprit-sidebar-collapsed', '1')   // a user pref, must survive

    store.reset()

    expect(store.activeCluster).toBeNull()
    expect(store.activeNamespace).toBe('_all')
    expect(store.clusters).toEqual([])
    expect(store.namespaces).toEqual([])
    expect(localStorage.getItem('cached:cache:namespaces:prod')).toBeNull()
    expect(localStorage.getItem('cached:cache:nodes:prod')).toBeNull()
    expect(localStorage.getItem('culprit-sidebar-collapsed')).toBe('1')
  })

  it('reset() leaves the saved selection alone — it is per owner', async () => {
    // 登出清的是**范围**，不是每个人的选择。同一个人重新登录要回到他刚才
    // 用的那个集群，而不是每次都要重选一遍。
    vi.mocked(clustersApi.list).mockResolvedValue([clusterRow('prod', true)] as never)
    const store = useClusterStore()
    await store.loadScope('alice')
    expect(store.activeCluster).toBe('prod')

    store.reset()

    expect(localStorage.getItem(STORAGE_KEY)).toBeTruthy()
    expect(JSON.parse(localStorage.getItem(STORAGE_KEY)!)).toEqual({
      alice: { cluster: 'prod', namespace: '_all' },
    })
  })

  it('setNamespace persists to localStorage', () => {
    const store = useClusterStore()
    store.owner = 'open'
    store.activeCluster = 'c'
    store.setNamespace('kube-system')
    expect(store.activeNamespace).toBe('kube-system')
    const raw = localStorage.getItem(STORAGE_KEY)
    expect(raw).toBeTruthy()
    expect(JSON.parse(raw!)).toEqual({ open: { cluster: 'c', namespace: 'kube-system' } })
  })

  it('does not restore or persist through the shared open bucket before owner is known', () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({
      open: { cluster: 'stale-from-previous-session', namespace: 'staging-ns' },
    }))
    const store = useClusterStore()
    expect(store.activeCluster).toBeNull()
    expect(store.activeNamespace).toBe('_all')

    store.activeCluster = 'c'
    store.setNamespace('kube-system')
    expect(JSON.parse(localStorage.getItem(STORAGE_KEY)!)).toEqual({
      open: { cluster: 'stale-from-previous-session', namespace: 'staging-ns' },
    })
  })

  it('setCluster forces namespace back to _all and reloads namespaces', async () => {
    vi.mocked(namespacesApi.list).mockResolvedValueOnce([
      { name: 'ns-a', status: 'Active', labels: {}, age: null },
    ] as never)
    const store = useClusterStore()
    store.activeNamespace = 'stale'
    await store.setCluster('c')
    expect(store.activeNamespace).toBe('_all')
    expect(store.namespaces[0].name).toBe('ns-a')
  })

  it('setCluster keeps the restored namespace when re-selecting the same cluster', async () => {
    // Login flow: loadScope() restores the owner's saved {cluster, namespace},
    // then chooseCluster() calls setCluster(context). If it is the same
    // cluster, the namespace must survive (was being reset to _all every login).
    localStorage.setItem(STORAGE_KEY, JSON.stringify({
      alice: { cluster: 'prod', namespace: 'payments' },
    }))
    vi.mocked(clustersApi.list).mockResolvedValueOnce([clusterRow('prod', true)] as never)
    vi.mocked(namespacesApi.list).mockResolvedValueOnce([
      { name: 'payments', status: 'Active', labels: {}, age: null },
    ] as never)
    const store = useClusterStore()
    await store.loadScope('alice', true)
    expect(store.activeCluster).toBe('prod')
    expect(store.activeNamespace).toBe('payments')

    await store.setCluster('prod')
    expect(store.activeNamespace).toBe('payments')
    expect(JSON.parse(localStorage.getItem(STORAGE_KEY)!)).toEqual({
      alice: { cluster: 'prod', namespace: 'payments' },
    })
  })

  it('savedClusterFor reads a selection without claiming the owner', () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({
      bob: { cluster: 'prod-east', namespace: 'payments' },
    }))
    const store = useClusterStore()
    expect(store.savedClusterFor('bob')).toBe('prod-east')
    expect(store.savedClusterFor('alice')).toBeNull()
    expect(store.owner).toBeNull()
  })

  it('restore() loads from localStorage when present', () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({
      alice: { cluster: 'restored', namespace: 'ns' },
    }))
    const store = useClusterStore()
    store.owner = 'alice'
    store.restore()
    expect(store.activeCluster).toBe('restored')
    expect(store.activeNamespace).toBe('ns')
  })

  it('restore() tolerates corrupt JSON', () => {
    localStorage.setItem(STORAGE_KEY, 'not json{')
    const store = useClusterStore()
    expect(() => store.restore()).not.toThrow()
    expect(store.activeCluster).toBeNull()
  })

  // ── 归属（owner）── 集群选择是**身份**的属性，不是浏览器的属性 ──

  it('gives each owner their own selection back', async () => {
    // Alice 选了 prod-east，Bob 选了 staging-eu。共用一个浏览器时，
    // 登出再登录要把**那个人自己的**选择还给他，而不是别人的，也不是空的。
    localStorage.setItem(STORAGE_KEY, JSON.stringify({
      alice: { cluster: 'prod-east', namespace: 'payments' },
      bob: { cluster: 'staging-eu', namespace: '_all' },
    }))
    vi.mocked(clustersApi.list).mockResolvedValue([
      clusterRow('prod-east'), clusterRow('staging-eu', true),
    ] as never)

    const store = useClusterStore()
    await store.loadScope('alice')
    expect(store.activeCluster).toBe('prod-east')

    await store.loadScope('bob')
    expect(store.activeCluster).toBe('staging-eu')
  })

  it('never serves one owner’s cached cluster list to another', async () => {
    // The cache key carries the owner. Without that, the next person to log
    // in on this browser was served the previous user's cluster list from
    // localStorage — their clusters, their names, no error anywhere.
    vi.mocked(clustersApi.list).mockResolvedValue([
      clusterRow('alice-cluster', true),
    ] as never)
    const store = useClusterStore()
    await store.loadScope('alice')
    expect(store.clusters.map((c) => c.name)).toEqual(['alice-cluster'])

    vi.mocked(clustersApi.list).mockResolvedValue([
      clusterRow('bob-cluster', true),
    ] as never)
    await store.loadScope('bob')
    expect(store.clusters.map((c) => c.name)).toEqual(['bob-cluster'])
  })

  it('does not reload the scope twice for the same owner', async () => {
    vi.mocked(clustersApi.list).mockResolvedValue([clusterRow('a', true)] as never)
    const store = useClusterStore()
    await store.loadScope('alice')
    await store.loadScope('alice')
    expect(clustersApi.list).toHaveBeenCalledTimes(1)
  })

  it('reloads the scope after a reset — the scope was wiped', async () => {
    // 登出 → reset() → 重新登录。如果加载器认为「这个归属载入过了」而跳过
    // 拉取，范围就永远是空的 —— 顶栏的集群选择器是空的，Pod 数是 0。
    vi.mocked(clustersApi.list).mockResolvedValue([clusterRow('a', true)] as never)
    const store = useClusterStore()
    await store.loadScope('alice')
    store.reset()

    await store.loadScope('alice')
    expect(clustersApi.list).toHaveBeenCalledTimes(2)
    expect(store.activeCluster).toBe('a')
  })

  // ── 失败 ≠ 已载入 ──

  it('does not mark the scope loaded when the cluster list fails to load', async () => {
    // 读不到**不等于**读到了。把失败记成「已载入」，之后每一次进入外壳
    // （App.vue 的 watcher、翻页）都会跳过拉取 —— 集群选择器就永久是空的，
    // Pod 数是 0，而且不给任何提示。失败必须能重试。
    vi.mocked(clustersApi.list).mockRejectedValueOnce(new Error('network down'))
    const store = useClusterStore()
    await store.loadScope('alice')
    expect(store.loadedOwner).toBeNull()
  })

  it('retries the scope after a failed load', async () => {
    // 第一次读不到 → 第二次必须真的再读一次，而不是因为「载入过了」跳过。
    vi.mocked(clustersApi.list).mockRejectedValueOnce(new Error('network down'))
    const store = useClusterStore()
    await store.loadScope('alice')
    expect(store.activeCluster).toBeNull()

    vi.mocked(clustersApi.list).mockResolvedValue([clusterRow('a', true)] as never)
    await store.loadScope('alice')
    expect(clustersApi.list).toHaveBeenCalledTimes(2)
    expect(store.activeCluster).toBe('a')
    expect(store.loadedOwner).toBe('alice')
  })
})
