import { defineStore } from 'pinia'
import { computed, ref, type Ref } from 'vue'
import { clustersApi, namespacesApi } from '@/api/endpoints'
import { useCachedFetch } from '@/composables/useCachedFetch'
import { STORAGE_KEYS } from '@/storage-keys'
import { keysWithPrefix, readJson, removeItem, writeJson } from '@/lib/safeStorage'
import type { ClusterOut, NamespaceOut } from '@/api/types'

const SELECTION_KEY = STORAGE_KEYS.appClusterSelection

/**
 * 一份「选了哪个集群 / 哪个命名空间」的记录 —— **按身份分组**。
 *
 * 键是登录用户的名字（开放模式是 'open'），值是这个人自己的选择。
 *
 * 它不是装饰：这个浏览器可能是好几个人共用的，而集群选择是**身份的**
 * 属性，不是浏览器的属性。Alice 选的集群在 Bob 的会话里根本不存在（他
 * 的 kubeconfig 里没有那个 context），于是 Bob 每个请求都 409。
 */
interface Selection {
  cluster: string | null
  namespace: string
}

type SelectionBook = Record<string, Selection>

export const useClusterStore = defineStore('cluster', () => {
  const clusters = ref<ClusterOut[]>([])
  const namespaces = ref<NamespaceOut[]>([])
  /**
   * 命名空间列表**读不到**（无权限 / 加载失败）—— 与「集群没有命名空间」
   * 是两件事。控件拿它把静默禁用说成一句话，而不是装死（05-P2-2）。
   */
  const namespacesUnavailable = ref(false)
  const activeCluster = ref<string | null>(null)
  const activeNamespace = ref<string>('_all')

  const currentCluster = computed(() =>
    clusters.value.find((c) => c.name === activeCluster.value) ?? null,
  )

  /**
   * 这份选择属于谁。
   *
   * 归属变了，选择就得重来：Alice 选的集群在 Bob 的会话里不存在（他的
   * kubeconfig 里没有那个 context），留着它，Bob 的每个请求都 409。
   *
   * 存下来的选择按人分组，所以切换身份时读回来的是**那个人自己的**选择，
   * 不是别人的，也不是空的。
   */
  const owner = ref<string | null>(null)

  /**
   * 已经为哪个归属载入过范围了。
   *
   * 同一个归属不重复载入（切页面不该重新拉一遍集群列表），换了归属必须
   * 重来（那是另一个会话，另一份集群列表）。登出时清空 —— 范围被 wipe
   * 了，再来一次必须真的去拉。
   */
  const loadedOwner = ref<string | null>(null)

  function persist() {
    // 归属还没定时不写：'open' 是开放模式自己的身份桶，不是「未知」的
    // 垃圾桶。写进去，下一个登录的人就会继承这份选择。
    if (owner.value === null) return
    // 存失败（配额满 / 存储被禁用）不抛：这个选择已经生效了，只是下次
    // 进页面会回到默认。
    const all = readJson<SelectionBook>('local', SELECTION_KEY, {})
    all[owner.value] = { cluster: activeCluster.value, namespace: activeNamespace.value }
    writeJson('local', SELECTION_KEY, all)
  }

  /**
   * 读回**这个身份**上次的选择。
   *
   * 归属还没定（刚开机）时不读任何人的选择：读到的那一份属于一个我们还
   * 不知道是谁的人 —— 认下来就是让下一个人继承别人的集群，而那个集群在
   * 他的会话里不存在（每个请求 409）。
   */
  function restore() {
    if (owner.value === null) return
    const all = readJson<SelectionBook>('local', SELECTION_KEY, {})
    const mine = all[owner.value]
    if (!mine) return
    if (mine.cluster) activeCluster.value = mine.cluster
    if (mine.namespace) activeNamespace.value = mine.namespace
  }

  /**
   * The cluster remembered for an identity, without claiming that owner yet.
   *
   * Used by the multi-cluster login picker to preselect the cluster the user
   * last used (so re-login returns them to the same cluster and namespace
   * rather than forcing a re-selection).
   */
  function savedClusterFor(ownerKey: string): string | null {
    const all = readJson<SelectionBook>('local', SELECTION_KEY, {})
    const mine = all[ownerKey]
    return mine && typeof mine.cluster === 'string' ? mine.cluster : null
  }

  /**
   * 切换归属：换了身份，就把**那个人自己的**选择读回来。
   *
   * 返回 true 表示「归属变了」—— 这时缓存里的集群列表是别人的，不能用。
   */
  function claimOwner(next: string): boolean {
    if (owner.value === next) return false
    owner.value = next
    activeCluster.value = null
    activeNamespace.value = '_all'
    restore()
    return true
  }

  // Restore at store-construction time, not from a parent's onMounted. Vue
  // mounts children before the parent's mounted hook, so App.vue's
  // `onMounted(() => cluster.restore())` ran AFTER every view's setup had
  // already read activeCluster. The first render of every view therefore saw
  // null, and when the real value landed a tick later every watcher keyed on
  // the cluster refired - that is the flash on the pod page. Reading storage
  // here makes the value correct for the very first read, by anyone.
  restore()

  // ponytail: useCachedFetch wraps the fetchers with a 5-min localStorage
  // hydrate path. App.vue mounts the store on every page load; without
  // caching, each mount re-fetches the cluster list even when nothing
  // changed. With 5-min TTL, the user only sees a real network call
  // when clusters actually change (teleport login).
  //
  // The cache key carries the OWNER: the cluster list is a property of the
  // identity. One key for everybody meant the next person to log in on this
  // browser was served the previous user's list from localStorage — their
  // clusters, their cluster names, no error anywhere.
  const clustersFetch = useCachedFetch<ClusterOut[]>({
    key: 'clusters:list',
    fetcher: () => clustersApi.list(),
    data: clusters as unknown as Ref<ClusterOut[] | null>,
    loading: ref(false) as unknown as Ref<boolean>,
    error: ref<string | null>(null) as unknown as Ref<string | null>,
    ttlMs: 5 * 60_000,
  })

  /**
   * 载入**当前会话**的范围：集群 + 命名空间。
   *
   * 这是范围数据的**唯一入口**。以前它被拆成两半（`loadClusters()` 和
   * `loadNamespaces()`），而两半各自在 App.vue 的 `onMounted` 里调用 ——
   * 也就是**只在应用启动时跑一次**。于是：
   *
   *   登出 → `reset()` 把范围清空 → 重新登录是一次 `router.replace`，
   *   应用外壳**不会重新挂载** → 那次 `onMounted` 不会再来一次 →
   *   顶栏的集群选择器永远是空的，命名空间也是空的。
   *
   * 读者看到的正是这个：登出再登录，集群信息没了，Pod 数是 0 —— 而 0 是
   * 关于集群的一句**假事实**（集群里明明有 312 个 Pod）。
   *
   * `ownerKey` 是这次会话的身份。归属变了，之前的选择就作数（Alice 的集群
   * 在 Bob 的会话里不存在）。
   *
   * `force` = 不吃缓存。刚登录完必须走网络：缓存里是**上一个会话**的
   * 集群列表，拿它会把刚选中的 context 判成「看不见」然后把选择清掉。
   */
  async function loadScope(ownerKey: string, force = false): Promise<void> {
    // 已经为这个归属载入过了就别再来一遍（切页面不该重新拉一遍集群列表）。
    if (!force && loadedOwner.value === ownerKey) return
    const switched = claimOwner(ownerKey)
    // The cache key carries the owner, so a cache hit can only ever be this
    // owner's own cluster list.
    clustersFetch.rekey(`clusters:list:${ownerKey}`)
    // 归属变了：缓存里那份是别人的集群列表，不能用。
    const useCache = !force && !switched
    try {
      // loadOrHydrate writes clusters.value via the data ref (side effect).
      // Cache hit returns instantly, miss hits the network and writes through.
      // We read the ref directly (don't trust the return value) — see
      // the bug history: an earlier version read the return value and
      // `if (Array.isArray(v))` was always false because loadOrHydrate
      // returned void, leaving activeCluster null on first login.
      //
      // But the *success* of the load we DO have to read: load() and
      // loadOrHydrate() swallow their own errors and answer false / null.
      // Nothing below throws, so the catch below cannot catch a network
      // failure — it would fall through and mark a failed load as loaded.
      // A failed load is not a loaded scope: the next entry (the App.vue
      // watcher, any navigation) has to be allowed to try again, otherwise
      // the cluster selector stays empty for the rest of the session and
      // the pod count reads 0 — a false fact about the cluster.
      const ok = useCache
        ? (await clustersFetch.loadOrHydrate()) !== null
        : await clustersFetch.load()
      if (!ok) return
      adoptClusters()
    } catch {
      // Silent — the cluster endpoint may be unavailable (unauthenticated).
      // The router guard sends the reader to /login when that is the case.
      // Not marking it loaded: a failed load is not a loaded scope, and the
      // next attempt must be allowed to try again.
      return
    }
    loadedOwner.value = ownerKey
    if (activeCluster.value) await loadNamespaces()
  }

  /**
   * 409 = 后端不认这个 context。
   *
   * 必须走网络重列：缓存里那份正是让我们拿到 409 的旧列表（5 分钟 TTL 内
   * loadOrHydrate 根本不发请求）。而且这里**允许丢掉当前选择** ——
   * loadScope() 走的是 adoptClusters()，那一条是会丢的（那里的选择是从
   * localStorage 读来的，属于上一个会话）；而登录后刚选的那一个走的是
   * setCluster()，那条不丢。
   */
  async function recoverFromUnknownContext() {
    try {
      await clustersFetch.load()
      adoptClusters()
    } catch { /* silent — 同 loadScope() */ }
  }

  /** Drop a selection the current session cannot see, then pick a default. */
  function adoptClusters() {
    // A selection restored from localStorage belongs to whoever used this
    // browser last. If the current login cannot see that cluster, every
    // request carries a context its session kubeconfig does not have and the
    // server answers 409. Drop it and fall through to the default below.
    if (activeCluster.value && !clusters.value.some((c) => c.name === activeCluster.value)) {
      activeCluster.value = null
      activeNamespace.value = '_all'
      persist()
    }
    if (clusters.value.length && !activeCluster.value) {
      const cur = clusters.value.find((c) => c.is_current) ?? clusters.value[0]
      activeCluster.value = cur?.name ?? null
      // The default we just picked is the reader's selection now — it has to
      // be remembered, or the next reload starts from scratch again (and the
      // "same person logs back in, same cluster" promise never holds).
      persist()
    }
  }

  // ponytail: namespaces are scoped to the active cluster, so the cache
  // key includes the cluster name. Hit the same cluster twice within
  // 5 min and the second call returns from localStorage.
  //
  // The key must be read inside loadNamespaces(), not once at store setup: a
  // Pinia setup store body runs exactly once, while activeCluster is still
  // null, so a `nsFetchKey.value` captured here froze at "namespaces:none"
  // and served one cluster's namespaces for every other cluster.
  //
  // The OWNER is in the key too: the namespace list belongs to the session
  // that can read it, and one browser can hold several sessions in turn.
  const nsFetch = useCachedFetch<NamespaceOut[]>({
    key: '',
    fetcher: () => namespacesApi.list(activeCluster.value!),
    data: namespaces as unknown as Ref<NamespaceOut[] | null>,
    loading: ref(false) as unknown as Ref<boolean>,
    error: ref<string | null>(null) as unknown as Ref<string | null>,
    ttlMs: 5 * 60_000,
  })

  let nsLoadSeq = 0
  async function loadNamespaces() {
    if (!activeCluster.value) return
    const mine = ++nsLoadSeq
    nsFetch.rekey(`namespaces:${owner.value ?? 'open'}:${activeCluster.value}`)
    try {
      const v = await nsFetch.loadOrHydrate()
      // A newer load (cluster switched again while this one was in flight)
      // owns the state; a superseded failure must not flip the new cluster to
      // "unavailable" after the new load already succeeded.
      if (mine !== nsLoadSeq) return
      if (Array.isArray(v)) {
        namespaces.value = v
        namespacesUnavailable.value = false
      } else {
        // 读不到 ≠ 没有：把成因留下来给控件说，不能让控件静默变死
        // （05-P2-2）。
        namespacesUnavailable.value = true
      }
    } catch {
      if (mine !== nsLoadSeq) return
      namespacesUnavailable.value = true
    }
  }

  async function setCluster(name: string) {
    const changed = activeCluster.value !== name
    activeCluster.value = name
    // Switching to a DIFFERENT cluster resets the namespace (namespaces are
    // cluster-scoped). Re-selecting the cluster already restored for this
    // owner — the login flow calls setCluster after loadScope restored both
    // cluster and namespace — must keep the saved namespace.
    if (changed) activeNamespace.value = '_all'
    persist()
    // Force a fresh fetch — switching cluster always invalidates the
    // namespace cache (key changes anyway but explicit is clearer).
    await loadNamespaces()
  }

  function setNamespace(ns: string) {
    activeNamespace.value = ns
    persist()
  }

  /**
   * 清掉 useCachedFetch 写进 localStorage 的所有快照。
   *
   * `cached:` 前缀下是**另一个用户**的集群 / 命名空间 / Pod。会话过期（401）
   * 时也必须清，否则下一个人登录同一浏览器会直接吃到上一个人的命名空间
   * 列表 —— 不报错，只是数据是别人的。
   *
   * 按索引遍历而不是 Object.keys：后者在非标准 Storage shim 上会返回方法名，
   * 并且漏掉真实条目（`lib/safeStorage.ts` 的 `keysWithPrefix` 就是这条）。
   */
  function clearCachedSnapshots() {
    for (const k of keysWithPrefix('local', 'cached:')) removeItem('local', k)
  }

  /**
   * Wipe all cluster state, both in memory and in localStorage. Called on
   *  logout so the next login starts from a blank slate.
   *
   * 存下来的**选择**留着 —— 它按人分组，别人的那份不该被这次登出带走，
   * 而**自己**的那份留着正是「登出再登录，集群还在」这件事要的：同一个人
   * 重新登录，回到他刚才用的那个集群，而不是每次都要重选一遍。
   *
   * 快照（`cached:` 下的那些）必须清：Pod 列表的缓存键里没有身份维度，
   * 留着它，下一个人登录同一浏览器会直接看到上一个人的 Pod 列表。
   */
  function reset() {
    clusters.value = []
    namespaces.value = []
    activeCluster.value = null
    activeNamespace.value = '_all'
    // The ownership goes too: the next session may be a different person, and
    // a selection kept under the old owner's name would be adopted by
    // whoever logs in next (a cluster their session cannot resolve).
    owner.value = null
    // The scope was wiped, so "already loaded" is no longer true — the next
    // entry has to fetch it again. Without this, the scope stays empty after
    // a logout→login: the loader would see "already loaded for this owner"
    // and skip the fetch, and the reader gets an empty cluster selector.
    loadedOwner.value = null
    clustersFetch.rekey('clusters:list')
    nsFetch.rekey('')
    clearCachedSnapshots()
  }

  return {
    clusters, namespaces, namespacesUnavailable, activeCluster, activeNamespace, currentCluster,
    owner, loadedOwner,
    loadScope, recoverFromUnknownContext,
    clearCachedSnapshots, loadNamespaces, setCluster, setNamespace,
    restore, savedClusterFor, reset,
  }
})
