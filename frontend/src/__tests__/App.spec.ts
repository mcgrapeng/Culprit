import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'

vi.mock('vue-sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn() },
  Toaster: { name: 'Toaster', template: '<div />' },
}))

// App.vue 用 `watch(() => route.name, …)` 在换页时关掉 AI 面板，所以
// `route.name` 必须是响应式的。
//
// 而 `useRoute()` **只能返回一个稳定对象** —— App.vue 在 setup 里只调一次，
// 拿到什么就永久持有。返回新对象的话，`route.name` 就是那个快照上的普通属性，
// 改了 ref 它也不变，watch 永不触发（这条测试当时就是这么红的）。
// App.vue 现在按 `route.fullPath` 判断「是不是换了对象」，所以 mock 的
// `fullPath` 必须真的随 `routeName` 变 —— 否则老用例（只改 name）不再触发。
// `routeSuffix` 让「name 不变、路径变」（同一路由换 Pod）的用例也能表达。
const { routeName, routeSuffix } = vi.hoisted(() => {
  const { ref } = require('vue') as typeof import('vue')
  return { routeName: ref('dashboard'), routeSuffix: ref('') }
})
vi.mock('vue-router', () => ({
  __routeName: routeName,
  __routeSuffix: routeSuffix,
  useRoute: () => ({
    get name() { return routeName.value },
    get fullPath() { return `/${routeName.value}${routeSuffix.value}` },
    // `path` 含 params（换 Pod 变）不含 query —— App.vue watch 的就是它。
    get path() { return `/${routeName.value}${routeSuffix.value.split('?')[0]}` },
  }),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}))

// The cluster store is mocked: App.vue reads `activeCluster` and calls
// `loadScope()` when the shell is entered. The mock is hoisted so the
// assertions below can see the same spies.
const { clusterStore } = vi.hoisted(() => ({
  clusterStore: {
    activeCluster: 'demo',
    activeNamespace: '_all',
    loadedOwner: null as string | null,
    loadScope: vi.fn(async () => {}),
    loadNamespaces: vi.fn(async () => {}),
    setCluster: vi.fn(async () => {}),
    setNamespace: vi.fn(),
    reset: vi.fn(),
  },
}))
vi.mock('@/stores/cluster', () => ({
  useClusterStore: () => clusterStore,
}))

// App.vue reads the session identity off the auth store to decide who owns
// the scope. No active Pinia here, so the store is mocked like the others.
const { authStore } = vi.hoisted(() => {
  const { reactive } = require('vue') as typeof import('vue')
  return {
    authStore: reactive({
      status: null as { client_session?: boolean; session?: { username?: string } | null } | null,
      required: false,
      sessionOwner: null as string | null,
      loadScope: vi.fn(async () => {}),
    }),
  }
})
vi.mock('@/stores/auth', () => ({
  useAuthStore: () => authStore,
}))

// App.vue 换页时会关掉 AI 面板（`watch(() => route.name, …)`），所以它要拿到
// 这个 store —— 不 mock 的话 `useAiStore()` 找不到 active Pinia。
// `vi.mock` 会被提升到文件顶部，所以那个对象要用 `vi.hoisted` 一起提升，
// 否则工厂里引用的是 TDZ 里的变量。返回**同一个**对象，断言才看得到 close()。
const { aiStore } = vi.hoisted(() => ({ aiStore: { open: false, close: vi.fn() } }))
vi.mock('@/stores/ai', () => ({
  useAiStore: () => aiStore,
}))

vi.mock('@/components/layout/AppLayout.vue', () => ({
  default: { name: 'AppLayout', template: '<div><slot /></div>' },
}))
vi.mock('@/components/ui/CommandPalette.vue', () => ({
  default: { name: 'CommandPalette', template: '<div />' },
}))
vi.mock('@/components/ai/AIPanel.vue', () => ({
  default: { name: 'AIPanel', template: '<div />' },
}))

import App from '@/App.vue'
import { toast } from 'vue-sonner'
import { getI18n } from '@/i18n'
// eslint-disable-next-line @typescript-eslint/ban-ts-comment
// @ts-ignore — vi.mock 工厂里多吐出来的那个 ref
import { __routeName, __routeSuffix } from 'vue-router'

const i18n = getI18n()

/**
 * happy-dom 没有 `PromiseRejectionEvent`，而监听器只读 `e.reason` ——
 * 一个带 reason 的普通 Event 就够。
 */
function reject(reason: unknown): Event {
  const e = new Event('unhandledrejection')
  Object.defineProperty(e, 'reason', { value: reason })
  return e
}

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
  vi.clearAllMocks()
})

/**
 * 异步回调里未捕获的 Promise 拒绝。
 *
 * App.vue 的注释一直写着「抓不住的：异步回调里的未捕获 Promise（那是
 * `window.onunhandledrejection` 的事）」，然后没有写那个监听器 —— 于是 SSE
 * 回调、toast、定时器里的抛错只往控制台打一行红字，读者什么都看不到。
 */
describe('App — 未处理的 Promise 拒绝', () => {
  it('tells the reader a background operation failed', async () => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {})
    const wrapper = mount(App, { global: { plugins: [i18n] } })
    await flushPromises()

    const reason = new Error('sse callback blew up')
    window.dispatchEvent(reject(reason))

    // 完整错误进 console（要复现的人去那里看）。
    expect(spy).toHaveBeenCalledWith('[culprit] 未处理的 Promise 拒绝', reason)
    // 读者拿到一句人话，而不是一个静默失败。
    expect(toast.error).toHaveBeenCalledWith(i18n.global.t('fatal.unhandled'))
    spy.mockRestore()
    // 不卸载的话，下一个用例会拿到这个监听器。
    wrapper.unmount()
  })

  it('stops listening when the app unmounts', async () => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {})
    const wrapper = mount(App, { global: { plugins: [i18n] } })
    await flushPromises()
    wrapper.unmount()

    window.dispatchEvent(reject(new Error('after unmount')))

    expect(toast.error).not.toHaveBeenCalled()
    spy.mockRestore()
  })
})

/**
 * 换页就关掉 AI 面板。
 *
 * 面板渲染在 App.vue（不是任何页面的子组件），所以它不会跟着 router-view
 * 卸载 —— `ai.open` 是全局 store。而 `isDockedAi` 只在 pod-detail 为真，
 * 于是离开详情页时面板从**停靠**变成**模态**：多出一层遮罩把新页面整块
 * 盖暗，而面板里展示的证据还是上一个 Pod 的日志片段。
 *
 * 这里盯的是 App.vue 那句 `watch(() => route.name, …)`：它只该在 **route.name
 * 变了**的时候关。同一页内换 Pod、改过滤、切 tab 都不关 —— 那些是「接着
 * 看同一件事」。
 */
describe('App — 换页关掉 AI 面板', () => {
  beforeEach(() => {
    aiStore.open = false
    aiStore.close.mockClear()
    __routeName.value = 'pod-detail'
    __routeSuffix.value = '/prod/web-0'
  })

  it('关掉一个开着的面板', async () => {
    aiStore.open = true
    const wrapper = mount(App, { global: { plugins: [i18n] } })
    await flushPromises()
    expect(aiStore.close).not.toHaveBeenCalled()

    __routeName.value = 'settings'
    await flushPromises()
    expect(aiStore.close).toHaveBeenCalledTimes(1)

    wrapper.unmount()
  })

  it('面板本来就没开时不多余地调 close', async () => {
    const wrapper = mount(App, { global: { plugins: [i18n] } })
    await flushPromises()

    __routeName.value = 'settings'
    await flushPromises()
    expect(aiStore.close).not.toHaveBeenCalled()

    wrapper.unmount()
  })

  it('route.name 没变但换了对象就关（同一路由换 Pod）', async () => {
    // `/pods/:namespace/:name` 的 `route.name` 恒为 `pod-detail`。
    //
    // 只 watch `route.name` 时，从 Pod A 跳到 Pod B **不关面板**：B 的页面上
    // 挂着 A 的答案，提问发往 A，导出的 B 证据包里写着 A 的根因，点引用角标
    // 还会清空 B 的筛选（`refreshAnalyzeSource` 被 `p.name !== name` 挡回，
    // `ai.pod` 永远是 A）。
    aiStore.open = true
    const wrapper = mount(App, { global: { plugins: [i18n] } })
    await flushPromises()
    expect(aiStore.close).not.toHaveBeenCalled()

    __routeSuffix.value = '/prod/web-1'
    await flushPromises()
    expect(aiStore.close).toHaveBeenCalledTimes(1)

    wrapper.unmount()
  })

  it('同一个对象上只改 query 不关（切 tab、翻页）', async () => {
    aiStore.open = true
    const wrapper = mount(App, { global: { plugins: [i18n] } })
    await flushPromises()

    __routeSuffix.value = '/prod/web-0?tab=events'
    await flushPromises()
    expect(aiStore.close).not.toHaveBeenCalled()

    wrapper.unmount()
  })

  it('换对象但面板本来就没开时不多余地调 close', async () => {
    const wrapper = mount(App, { global: { plugins: [i18n] } })
    await flushPromises()

    __routeSuffix.value = '/prod/web-1'
    await flushPromises()
    expect(aiStore.close).not.toHaveBeenCalled()

    wrapper.unmount()
  })
})

/**
 * 进入外壳时载入范围。
 *
 * 这就是「登出后再登录，集群信息丢失」那件事。
 *
 * 以前范围只在 `onMounted` 载入一次，而登出 → 重新登录是一次
 * `router.replace`：应用外壳**不会重新挂载**，那次 `onMounted` 不会再来
 * 一次。于是范围永远是空的 —— 顶栏的集群选择器是空的，Pod 数是 0，而 0
 * 是关于集群的一句**假事实**。
 */
describe('App — 进入外壳时载入范围', () => {
  beforeEach(() => {
    __routeName.value = 'login'
    clusterStore.loadScope.mockClear()
    clusterStore.loadedOwner = null
    authStore.status = null
    authStore.sessionOwner = null
  })

  it('登录页上不拉范围（那时还没有会话）', async () => {
    const wrapper = mount(App, { global: { plugins: [i18n] } })
    await flushPromises()

    expect(clusterStore.loadScope).not.toHaveBeenCalled()

    wrapper.unmount()
  })

  it('进入应用时拉一次范围，归属是会话身份', async () => {
    authStore.sessionOwner = 'alice'
    const wrapper = mount(App, { global: { plugins: [i18n] } })
    await flushPromises()

    // 登录页 → 应用：范围被载入一次，归属是 alice。
    __routeName.value = 'dashboard'
    await flushPromises()
    expect(clusterStore.loadScope).toHaveBeenCalledWith('alice')

    wrapper.unmount()
  })

  it('开放模式的归属是 open', async () => {
    authStore.sessionOwner = 'open'
    const wrapper = mount(App, { global: { plugins: [i18n] } })
    await flushPromises()

    __routeName.value = 'dashboard'
    await flushPromises()
    expect(clusterStore.loadScope).toHaveBeenCalledWith('open')

    wrapper.unmount()
  })

  it('身份未定时不拉范围，等 sessionOwner 落定后按真实身份拉', async () => {
    // 首屏挂载早于路由守卫的 refreshStatus；sessionOwner 是 null 时若按
    // 'open' 去拉，会读走 'open' 桶里上一个会话留下的选择（硬刷新后
    // Alice 会继承前一个人选的集群）。
    __routeName.value = 'dashboard'
    authStore.sessionOwner = null
    const wrapper = mount(App, { global: { plugins: [i18n] } })
    await flushPromises()
    expect(clusterStore.loadScope).not.toHaveBeenCalled()

    authStore.sessionOwner = 'alice'
    await flushPromises()
    expect(clusterStore.loadScope).toHaveBeenCalledWith('alice')

    wrapper.unmount()
  })

  it('归属只认 sessionOwner —— status 在登录后是过期的', async () => {
    // 这就是「Alice 的选择存不下来、下一个人继承」的成因：登录成功之后
    // `status` **没有被刷新**（refreshStatus() 只在路由守卫里跑），所以
    // `status.client_session` 还是登录前的 false。按 status 算归属，算出来
    // 的是 'open' —— 所有身份共用的那一个桶。
    //
    // sessionOwner 才是那个「这次会话属于谁」：登录响应带的是插件认出来的
    // 身份（事实），不是输入框里的声明。
    authStore.status = { client_session: false, session: null }
    authStore.sessionOwner = 'alice'
    const wrapper = mount(App, { global: { plugins: [i18n] } })
    await flushPromises()

    __routeName.value = 'dashboard'
    await flushPromises()
    expect(clusterStore.loadScope).toHaveBeenCalledWith('alice')

    wrapper.unmount()
  })
})
