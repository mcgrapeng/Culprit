import { defineStore } from 'pinia'
import { ref } from 'vue'
import { authApi, type AuthStatus, type LoginResult } from '@/api/endpoints'
import { apiErrorMessage, readApiError } from '@/lib/apiError'
import { getI18n } from '@/i18n'
import { useClusterStore } from './cluster'

// A Pinia setup store runs outside any component instance, so `useI18n()` is
// unavailable here — the global composer is the only safe accessor, same as in
// `router/index.ts`. Resolved lazily per call so it always reads the live locale.
const t = (key: string) => getI18n().global.t(key)

/**
 * Auth store — drives the login screen for environments that route K8s
 * access through an AuthPlugin (token / teleport / …).
 *
 *   step 1: login(username, fields)   — plugin-backed auth + create session
 *   step 2: chooseCluster(cluster)    — write per-session kubeconfig
 *
 * `required` only flips to false after BOTH steps succeed.
 */
export const useAuthStore = defineStore('auth', () => {
  const status = ref<AuthStatus | null>(null)
  const required = ref(false)        // server requires login
  const busy = ref(false)
  const error = ref<string | null>(null)
  // 后端给的机器错误码（mfa_required / bad_otp …）：登录页靠它按需展开验证码框，
  // 不靠匹配一句会随语言变的错误文案。
  const errorCode = ref<string | null>(null)

  // Set after login() succeeds, before chooseCluster() runs. Cleared once
  // chooseCluster() lands (or fails terminally). UI uses this to show the
  // cluster dropdown.
  const pendingClusters = ref<string[]>([])

  // Set when the server could not enumerate clusters (as opposed to finding
  // none). Kept separate from `pendingClusters` because the difference decides
  // whether the user may proceed at all.
  const clustersError = ref<string | null>(null)
  // Set when a logout request failed to reach the server: the local view is
  // cleared but the HttpOnly cookie/session may still be alive. Kept so the
  // next status refresh does not silently log the reader back in.
  const logoutFailed = ref(false)

  /**
   * Who the current session belongs to.
   *
   * The cluster selection this browser holds is keyed on it — a cluster
   * choice is a property of the identity, not of the browser. Null = nobody
   * is logged in (or the server has not told us yet).
   */
  const sessionOwner = ref<string | null>(null)

  /**
   * 这次登录属于谁 —— 从登录响应里取。
   *
   * 登录响应带的是**插件认出来的身份**（Teleport 的用户、credentials 插件
   * 的用户名），而不是登录表单里那个输入框：输入框是「你是谁」的**声明**，
   * 插件的判断才是**事实**。用声明当归属，等于让一个人把别人的选择领走。
   */
  function ownerOf(r: LoginResult): string {
    return r.username?.trim() || 'open'
  }

  async function refreshStatus() {
    try {
      status.value = await authApi.status()
      // "required" means "this browser must log in". The server demands a
      // session (plugin and/or API_TOKEN configured) and this caller
      // doesn't hold one yet.
      required.value = status.value.auth_required && !status.value.client_session
      if (logoutFailed.value && status.value.client_session) {
        // A previous logout could not reach the server. Do not let a reload
        // silently sign the reader back into the still-live session.
        required.value = true
      }
      // The server is the only authority on who this session is. Open mode
      // has no session at all, so its owner is the fixed 'open'.
      sessionOwner.value = status.value.client_session
        ? (status.value.session?.username ?? 'open')
        : 'open'
    } catch {
      // Status could not be read. Fail CLOSED: keep the login gate armed so
      // the router does not let the reader into an app shell that will only
      // answer 401/409, and let LoginView show a retryable error instead of
      // misreporting the deployment as bearer-only.
      status.value = null
      required.value = true
      sessionOwner.value = null
    }
  }

  /**
   * 登录成功之后重新读一次 status。
   *
   * 登录之前那份 status 是**过期的**：`client_session` 还是 false、`session`
   * 是 null、权限列表也是登录前的那一份。不刷新的话，后面每一次读 status
   * 的地方都在读一个已经不成立的事实 —— 而 status 是这个应用里「这个
   * 浏览器有没有会话」的唯一权威。
   *
   * 与 `refreshStatus()` 的区别是**只读不判**：
   *
   *  · `status` 更新成服务端说的样子；
   *  · `sessionOwner` 只在**服务端认出了身份**时才改 —— 服务端是权威，
   *    但它认不出来的时候（`session` 是 null）不能把一个已知的身份改成
   *    'open'（那个所有身份共用的桶）；
   *  · `required` **不动**：登录流程自己知道还有没有集群要选（多于一个
   *    集群时必须先选），一次 status 读取不能覆盖那个判断。
   *  · 读失败时**什么都不动**：会话是真的（登录刚成功），只是这一次
   *    status 没拿到。
   */
  async function refreshStatusAfterLogin(): Promise<void> {
    try {
      const s = await authApi.status()
      status.value = s
      if (s.client_session && s.session?.username) {
        sessionOwner.value = s.session.username
      }
    } catch {
      // 读不到就算了 —— `sessionOwner` 已经是登录响应里那个身份了。
    }
  }

  /**
   * Called by the HTTP layer on 401 — session gone mid-flight.
   *
   * 会话没了，范围也就没了：**这个会话**的集群列表和命名空间不再属于
   * 任何人能读的东西 —— 而屏幕上还留着上一个会话的选择，下一个登录的人
   * 就会继承它（那个集群在他的会话里不存在，每个请求 409）。
   *
   * 所以这里把范围一起清掉，跟登出走的是同一条路。
   *
   * `status` **不清空**，只把「这个会话」那一半改掉：登录页的凭据字段是
   * 从 `status.provider` 画的，整个清空会让读者看到一张**没有字段**的
   * 表单（提交必然报「密码错误」—— 这正是以前那个「直接访问 /login」
   * 的老 bug）。provider 留着，会话身份（client_session / session）改成
   * 「没有」。
   */
  function requireLogin() {
    required.value = true
    sessionOwner.value = null
    if (status.value) {
      status.value = { ...status.value, client_session: false, session: null }
    }
    useClusterStore().reset()
  }

  /**
   * 载入当前会话的范围（集群 + 命名空间）。
   *
   * 范围数据的所有权在 cluster store 里（它知道缓存键、选择、归属），这里
   * 只负责**把身份告诉它**：同一个会话，范围是一样的。
   *
   * `force` = 不吃缓存。刚登录完必须走网络 —— 缓存里是上一个会话的集群
   * 列表。
   */
  async function loadScope(force = false): Promise<void> {
    await useClusterStore().loadScope(sessionOwner.value ?? 'open', force)
  }

  /** Step 1: plugin.login → create_session + cookie. Returns LoginResult so
   *  the caller can decide what to do next (auto-connect, show cluster
   *  dropdown, redirect). */
  async function login(
    username: string, fields: Record<string, string>, provider?: string | null,
  ): Promise<LoginResult | null> {
    busy.value = true
    error.value = null
    errorCode.value = null
    clustersError.value = null
    try {
      const r = provider
        ? await authApi.login(username, fields, provider)
        : await authApi.login(username, fields)
      if (r.ok) {
        pendingClusters.value = r.kube_clusters ?? []
        clustersError.value = r.clusters_error ?? null
        // The session's owner is settled here: the plugin authenticated, so
        // this is a fact now, not a claim.
        sessionOwner.value = ownerOf(r)
        logoutFailed.value = false
        // 刷新一次 status：登录之前的那份是**过期的**（`client_session`
        // 还是 false，`session` 是 null，权限列表也没有）。不刷新的话，
        // 后面每一次读 status 的地方都在读一个已经不成立的事实 ——
        // 而 status 是这个应用里「这个浏览器有没有会话」的唯一权威。
        await refreshStatusAfterLogin()
        if (!pendingClusters.value.length && !clustersError.value) {
          // Zero clusters means no session kubeconfig was written: every data
          // route would answer 409. Do not unlock the gate — LoginView shows
          // an explicit "no clusters" state instead of walking into an
          // unusable shell.
          required.value = true
        }
        // else: required stays true until chooseCluster() lands. An
        // enumeration failure also stays here, so the guard keeps the user on
        // this page rather than letting them walk into the host kubeconfig.
        return r
      }
      error.value = r.message || t('login.failed')
      return null
    } catch (e: unknown) {
      // detail is either a plain string or {code, message} (mfa_required
      // / invalid_credentials / bad_otp / unavailable).
      error.value = apiErrorMessage(e, t('login.failed'))
      errorCode.value = readApiError(e).code
      return null
    } finally {
      busy.value = false
    }
  }

  /** Re-ask the server which clusters this session can reach.
   *
   * The login response and this endpoint differ in how they fail: `/auth/login`
   * must not turn a listing error into a failed login, so it reports the
   * problem in the body, whereas `/auth/kube-clusters` propagates it as a real
   * HTTP status — which is what a retry wants.
   */
  async function retryClusters(): Promise<boolean> {
    busy.value = true
    clustersError.value = null
    try {
      const list = await authApi.kubeClusters()
      pendingClusters.value = list
      // A zero-cluster session has no kubeconfig; keep the gate armed so the
      // reader stays on the login page's explicit empty state.
      required.value = true
      return true
    } catch (e: unknown) {
      clustersError.value = apiErrorMessage(e, t('login.clustersUnavailable'))
      return false
    } finally {
      busy.value = false
    }
  }

  /** Step 2: plugin.acquire → write session kubeconfig + drop pool. */
  async function chooseCluster(cluster: string): Promise<boolean> {
    busy.value = true
    error.value = null
    try {
      const r = await authApi.chooseCluster(cluster)
      if (r.ok) {
        required.value = false
        pendingClusters.value = []
        // status 不再手工伪造。
        //
        // 以前这里手写了一份 `{client_session: true, session: null, …}`，
        // 理由是「免得路由守卫再去拉一次 status」（拉回来的那份会说
        // 没有会话，于是立刻把读者弹回登录页）。但那份手写的 status 说
        // 「有会话、但没有身份」—— 而「有身份」正是归属的依据。于是
        // `status.session.username` 永远是 undefined，App.vue 那一支算出来
        // 的归属是 'open'（所有身份共用的桶）。
        //
        // 现在 status 由**服务端**在登录时刷新过一次了（refreshStatusAfterLogin），
        // 那份是真的，守卫再拉一次拿到的也是同一份。
        //
        // Ponytail: 同步全局 cluster 选中态,否则 LoginView 选完集群跳走
        // 后,UI 顶部的 ClusterCombobox 还是空的(namespace 选不到、
        // PodListView 拿不到 activeCluster)。setCluster 内部会触发
        // namespaces 重 fetch。
        //
        // 用 `context` 而不是 `cluster`:后者是 Teleport 里的 K8s 集群名
        // ("pvg1s1-cloud"),前者才是会话 kubeconfig 里的 context 名
        // ("<proxy>-<cluster>")。API 的 ?context= 要的是后者,用错就是 409。
        const clusterStore = useClusterStore()
        // **先认下归属，再选集群。**
        //
        // 归属是在 loadScope() 里认下的（claimOwner），而 setCluster() 会把
        // 选择**存下来** —— 存到 owner 底下。归属没定的时候存，存进的是
        // 'open' 那个所有身份共用的桶：于是 Alice 选的集群存到了公共桶里，
        // 下一个人登录就继承了它，而那个集群在他的会话里根本不存在。
        //
        // 而且这一步还顺手把集群列表拉了 —— 顶栏下拉框的选项来自 /clusters，
        // 登录之前那次调用是没有会话的（401，列表是空的），登录后不会再挂载
        // App.vue，所以这里必须重新拉一次。走网络而不是缓存：缓存里是上一个
        // 会话的集群，拿它会把刚选中的 context 判成「看不见」然后把选择清掉。
        await clusterStore.loadScope(sessionOwner.value ?? 'open', true)
        await clusterStore.setCluster(r.context ?? r.cluster)
        return true
      }
      error.value = t('login.clusterFailed')
      return false
    } catch (e: unknown) {
      error.value = apiErrorMessage(e, t('login.clusterFailed'))
      return false
    } finally {
      busy.value = false
    }
  }

  /**
   * 登出。
   *
   * 本地状态**立刻**清掉（读者已经点了登出，界面不该还留着上一个会话的
   * 集群选择），但服务端请求**必须 await**。
   *
   * 以前这里是 `authApi.logout().catch(() => {})` —— 放着不管。后果是
   * 一个真实的竞态：登出请求还在路上，读者已经重新登录并拿到了新的
   * Set-Cookie；然后那个迟到的登出响应到了，它的 `delete_cookie` 把
   * **新** cookie 删了。于是这次登录在服务端还活着，浏览器里却没有了
   * 凭证 —— 下一个请求 401，读者被弹回登录页，而他们明明刚登录成功。
   *
   * 顺序也重要：服务端先撤销，本地后清。反过来的话，本地先清掉而服务端
   * 还没撤销，中间那一小会儿里这个会话仍然是活的。
   */
  async function logout(): Promise<void> {
    // 登出之后**要不要重新登录，服务端说了算**。
    //
    // 以前这里无条件写 `required = true`。在插件部署里那是对的（要重新
    // 登录），在**开放模式**里那是错的：开放模式根本没有会话可登出，
    // 读者登出之后应该直接走回去，而不是被永远挡在 /login 外面。
    //
    // 而这条正是上面那次改动踩到的：`status` 不再被整个清空（登录页的
    // 凭据字段是从 `status.provider` 画的），守卫里那句
    // `if (auth.status === null) await auth.refreshStatus()` 于是**不再**
    // 触发 —— 没人再去把 `required` 纠正回来，它就一直是 true，读者再也
    // 进不去。
    //
    // `status.auth_required` 就是那把钥匙：开放模式是 false（不用登录），
    // 插件部署是 true（要登录）。status 整个不在的时候（还没问过服务端）
    // 按「要登录」处理 —— 宁可多问一次，不要放一个没登录的人进去。
    required.value = status.value?.auth_required ?? true
    pendingClusters.value = []
    clustersError.value = null
    error.value = null
    errorCode.value = null
    // The server drops the session, but every trace of the previous user's
    // selection and cached cluster data is still in this browser. Left in
    // place, the next person to log in inherits a cluster name their session
    // cannot resolve (409 on every page) and stale namespaces (wrong data,
    // no error). Clear both before the request goes out.
    //
    // `status` 不整个清空，只把「这个会话」那一半改掉 —— 登录页的凭据字段
    // 是从 `status.provider` 画的。整个清空的话，读者被弹回登录页看到的
    // 是一张**没有字段**的表单，提交必然报「密码错误」。
    if (status.value) {
      status.value = { ...status.value, client_session: false, session: null }
    }
    sessionOwner.value = null
    useClusterStore().reset()
    // Revoke the server session. A network failure must NOT be swallowed:
    // the HttpOnly cookie and server session may still be alive, so keep the
    // gate armed, surface the error, and remember the failure so the next
    // status refresh cannot silently log the reader back in.
    try {
      await authApi.logout()
      logoutFailed.value = false
    } catch (e: unknown) {
      logoutFailed.value = true
      error.value = apiErrorMessage(e, t('login.logoutFailed'))
      required.value = true
    }
  }

  return { status, required, busy, error, errorCode,
           pendingClusters, clustersError, sessionOwner, logoutFailed,
           refreshStatus, refreshStatusAfterLogin, requireLogin, loadScope,
           login, retryClusters, chooseCluster, logout }
})