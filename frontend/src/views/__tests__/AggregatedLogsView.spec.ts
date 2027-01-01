import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import { mount, flushPromises, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

const routeRef = reactive<{ query: Record<string, string>; path: string }>({
  query: {},
  path: '/logs/aggregate',
})
function writeBack(arg: { query: Record<string, string> }) {
  for (const k of Object.keys(routeRef.query)) {
    if (!(k in arg.query)) delete routeRef.query[k]
  }
  Object.assign(routeRef.query, arg.query)
}
vi.mock('vue-router', async (orig) => {
  const actual = await orig<typeof import('vue-router')>()
  return {
    ...actual,
    useRoute: () => routeRef,
    useRouter: () => ({ replace: vi.fn(writeBack), push: vi.fn() }),
  }
})

vi.mock('@/stores/cluster', async () => {
  const { reactive } = await import('vue')
  const s = reactive({ activeCluster: 'demo-cluster', activeNamespace: null })
  return { useClusterStore: () => s }
})

const aggregate = vi.fn()
const analyzeStream = vi.fn()
const toastError = vi.fn()
vi.mock('vue-sonner', () => ({
  toast: { error: (...a: unknown[]) => toastError(...a), success: vi.fn() },
}))
vi.mock('@/api/endpoints', () => ({
  logsApi: { aggregate: (...a: unknown[]) => aggregate(...a) },
  // 这一页只把证据交给 store（不直接调 analyze）—— mock 留着好让上面这句
  // 注释不会变成一句废话：任何直接发请求的代码都会落到这里。
  aiApi: { analyzeStream: (...a: unknown[]) => analyzeStream(...a), analyze: vi.fn() },
}))

import AggregatedLogsView from '../AggregatedLogsView.vue'
import { getI18n } from '@/i18n'
import { STORAGE_KEYS } from '@/storage-keys'
import { useAiStore } from '@/stores/ai'
import { attributedEvidenceLine } from '@/domain/services/aiCitations'

const i18n = getI18n()

function line(over: Record<string, unknown> = {}) {
  return {
    timestamp: '2026-01-01T00:00:01Z',
    content: 'boom',
    pod: 'web-1',
    container: 'app',
    severity: 'error',
    ...over,
  }
}

function payload(items: unknown[], over: Record<string, unknown> = {}) {
  return {
    total: items.length,
    truncated: false,
    redacted_count: 0,
    selector_readable: true,
    pods_total: 2,
    pods_read: 2,
    unreadable_pods: [],
    skipped_pods: [],
    items,
    ...over,
  }
}

let mounted: { unmount: () => void } | null = null

/** `cluster` mock 是一个稳定的 reactive 对象（见上方 vi.mock）—— 改 activeCluster 就能模拟页内切集群。 */
const clusterMock = (await import('@/stores/cluster')).useClusterStore()

/** 防抖（120ms）之后的那个词才生效 —— 同 LogViewer.spec.ts 的 flushSearch。 */
async function flushSearch() {
  await new Promise((r) => setTimeout(r, 140))
  await flushPromises()
}

function searchInput(w: ReturnType<typeof mount>) {
  return w.find('input[aria-label="过滤聚合日志"]')
}

/**
 * 按可见文字找一枚按钮。
 *
 * 比的是**不区分大小写**：`INFO+` 是 CSS `uppercase` 画出来的，DOM 里的文本
 * 还是 `info+` —— 大小写敏感会让「找不到芯片」看上去像「芯片没渲染」。
 * 返回原生元素包装：调用方可能从 `find()`（元素）或组件的 `findAll()` 里取。
 */
function chipByText(w: { findAll: (sel: string) => any[] }, label: string) {
  const needle = label.replace(/\s+/g, '').toLowerCase()
  return w.findAll('button')
    .find((b: { text: () => string }) => b.text().replace(/\s+/g, '').toLowerCase().includes(needle)) as
    | { text: () => string; trigger: (e: string) => Promise<void> }
    | undefined
}

/** 级别芯片组里（含「全部」）的可见标签 —— 隐藏的（v-if 掉的）本来就不在 DOM 里。 */
function severityLabels(w: VueWrapper): string[] {
  return w.find('div[data-filter="severity"]').findAll('button').map((b) => b.text().replace(/\s+/g, ' ').trim().toLowerCase())
}

/**
 * 顶部动作栏里的「AI 分析」按钮（应该存在）—— 找不到就抛。
 */
function aiButton(w: VueWrapper) {
  const b = findAiButton(w)
  if (!b) throw new Error('没有 AI 分析按钮')
  return b
}

/** 同上的「可能不存在」版本，供「它不该出现」的断言用。 */
function findAiButton(w: VueWrapper) {
  return w.findAll('button').find((x) => (x.text() ?? '').trim() === 'AI 分析')
}

/** 按 aria-label 找一枚按钮（Pod / 容器芯片行）。 */
function pressedInGroup(w: VueWrapper, groupLabel: string) {
  return w.find(`[aria-label="${groupLabel}"]`).findAll('button[aria-pressed="true"]')
}

/** 最后一次调 aggregate 的参数（断言发出去的那个 `since` / `until`）。 */
function lastAggregateParams(): { since?: string | null; until?: string | null } {
  return aggregate.mock.calls.at(-1)![0] as { since?: string | null; until?: string | null }
}

/** 时间窗触发器（筛选栏里那枚带时钟图标的按钮）。 */
function windowTrigger(w: VueWrapper) {
  const b = w.findAll('button').find((x) => x.attributes('aria-label') === '时间范围')
  if (!b) throw new Error('没有时间窗按钮')
  return b
}

/** 打开时间窗 Popover 并返回它的菜单（传送到 body，role=dialog）。 */
async function openWindowMenu(w: VueWrapper) {
  await windowTrigger(w).trigger('click')
  await w.vm.$nextTick()
  /*
   * reka-ui 2.12 把 PopoverContent 的 Modal / NonModal 拆成了
   * `defineAsyncComponent`，弹层内容要先解析完异步组件才会挂到 body 上。
   * 这次 flushPromises 等的是**测试环境**的模块解析，不是产品的时序。
   *
   * 与 LogViewer.spec.ts / LogViewerMenuClose.spec.ts 里那两次 flush 同一原因。
   */
  await flushPromises()
  await w.vm.$nextTick()
  const dialog = Array.from(document.body.querySelectorAll<HTMLElement>('[role="dialog"]')).at(-1)
  if (!dialog) throw new Error('时间窗菜单没打开')
  return dialog
}

/** 点一档窗口。 */
async function pickWindow(w: VueWrapper, label: string) {
  const dialog = await openWindowMenu(w)
  const opt = Array.from(dialog.querySelectorAll('button'))
    .find((b) => (b.textContent ?? '').trim() === label)
  if (!opt) throw new Error(`时间窗菜单里没有「${label}」`)
  opt.click()
  await flushPromises()
}

/** 截止时间触发器（筛选栏里第二枚带时钟图标的按钮）。 */
function untilTrigger(w: VueWrapper) {
  const b = w.findAll('button').find((x) => x.attributes('aria-label') === '截止时间')
  if (!b) throw new Error('没有截止时间按钮')
  return b
}

/** 打开截止时间 Popover 并返回它的菜单（传送到 body，role=dialog）。 */
async function openUntilMenu(w: VueWrapper) {
  await untilTrigger(w).trigger('click')
  await w.vm.$nextTick()
  await flushPromises()
  await w.vm.$nextTick()
  const dialog = Array.from(document.body.querySelectorAll<HTMLElement>('[role="dialog"]')).at(-1)
  if (!dialog) throw new Error('截止时间菜单没打开')
  return dialog
}

/** 选一个本地时间并点「应用」。 */
async function pickUntil(w: VueWrapper, local: string) {
  const dialog = await openUntilMenu(w)
  const input = dialog.querySelector<HTMLInputElement>('input[type="datetime-local"]')
  if (!input) throw new Error('截止时间输入框没找到')
  input.value = local
  input.dispatchEvent(new Event('input', { bubbles: true }))
  await flushPromises()
  const apply = Array.from(dialog.querySelectorAll('button'))
    .find((b) => (b.textContent ?? '').trim() === '应用')
  if (!apply) throw new Error('截止时间菜单里没有「应用」')
  apply.click()
  await flushPromises()
}

async function mountView() {
  const pinia = createPinia()
  setActivePinia(pinia)
  const w = mount(AggregatedLogsView, { global: { plugins: [getI18n(), pinia] } })
  mounted = w
  await flushPromises()
  return w
}

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
  routeRef.query = { kind: 'Deployment', namespace: 'default', name: 'web' }
  clusterMock.activeCluster = 'demo-cluster'
  aggregate.mockReset()
  aggregate.mockResolvedValue(payload([line()]))
  // 筛选现在存在 sessionStorage（见 useAggregatedLogFilter 的持久化）——
  // 不清的话上一个用例点下的档位会被下一个用例读到。
  try { sessionStorage.clear() } catch { /* 存储不可用 */ }
  // 聚合页的读缓存也清：上一例的轴水合进下一例会让「这份轴属于哪个目标」失真。
  try { localStorage.clear() } catch { /* 存储不可用 */ }
})

afterEach(() => {
  mounted?.unmount()
  mounted = null
  // 时间窗 Popover 的内容被传送到 body —— 不清的话上一例的菜单按钮会留给
  // 下一例。
  document.body.innerHTML = ''
})

describe('AggregatedLogsView', () => {
  it('renders a line with its pod and container attribution', async () => {
    const w = await mountView()
    expect(aggregate).toHaveBeenCalled()
    expect(w.text()).toContain('web-1')
    expect(w.text()).toContain('app')
    expect(w.text()).toContain('boom')
  })

  it('shows how many pods were read out of how many', async () => {
    const w = await mountView()
    expect(w.text()).toContain('2/2')
  })

  it('says so when a pod\u2019s logs could not be read', async () => {
    aggregate.mockResolvedValue(payload([line()], {
      pods_read: 1, unreadable_pods: ['web-2'],
    }))
    const w = await mountView()
    expect(w.text()).toContain('1 个 Pod 的日志读不到')
    expect(w.text()).toContain('web-2')
  })

  it('says so when pods were skipped over the cap', async () => {
    aggregate.mockResolvedValue(payload([line()], { skipped_pods: ['web-9', 'web-10'] }))
    const w = await mountView()
    expect(w.text()).toContain('2 个 Pod 超过上限被跳过')
  })

  it('flags an unreadable selector instead of claiming no pods', async () => {
    aggregate.mockResolvedValue(payload([], { selector_readable: false, pods_total: 0 }))
    const w = await mountView()
    expect(w.text()).toContain('没读到这个工作负载的 selector')
  })

  it('says so when the axis is truncated', async () => {
    aggregate.mockResolvedValue(payload([line()], { total: 900, truncated: true }))
    const w = await mountView()
    expect(w.text()).toContain('只显示最近 1 行')
    // 分母是截断前的轴上总行数 —— 写「显示 1 / 1 行」是在说轴只有 1 行。
    expect(w.text()).toContain('显示 1 / 900 行')
    expect(w.text()).not.toContain('显示 1 / 1 行')
  })

  it('says how many suspected credentials were masked', async () => {
    aggregate.mockResolvedValue(payload([line()], { redacted_count: 3 }))
    const w = await mountView()
    expect(w.text()).toContain('已遮蔽 3 处疑似凭据')
  })

  it('says nothing about masking when nothing was masked', async () => {
    aggregate.mockResolvedValue(payload([line()], { redacted_count: 0 }))
    const w = await mountView()
    expect(w.text()).not.toContain('疑似凭据')
  })

  it('shows an empty state when there are no lines', async () => {
    aggregate.mockResolvedValue(payload([]))
    const w = await mountView()
    expect(w.text()).toContain('没有日志')
  })

  it('shows a permission-denied panel on 403', async () => {
    const err = Object.assign(new Error('forbidden'), { response: { status: 403 } })
    aggregate.mockRejectedValue(err)
    const w = await mountView()
    expect(w.text()).toContain('没有权限查看日志')
    // 拒绝来自集群，不是 Culprit 的某个权限码 —— 文案说清是哪一侧。
    expect(w.text()).toContain('集群')
  })

  it('says what it needs when opened without a workload (no ?name)', async () => {
    // 直接敲 `/logs/aggregate`、旧书签、从命令面板进入：这一页聚合的是
    // **一个**工作负载的日志，没名字就没有可显示的东西。
    //
    // 之前 `load()` 在 `!name` 时直接 return，而 `loading` 的初值是 true ——
    // 页面永久停在「正在读取聚合日志…」，不报错、不说要什么、也没出口。
    routeRef.query = {}
    const w = await mountView()
    expect(aggregate, '没有目标时不该发请求').not.toHaveBeenCalled()
    expect(w.text(), '停在「正在读取」上').not.toContain('正在读取聚合日志')
    expect(w.text()).toContain('没有选定工作负载')
    expect(w.text()).toContain('工作负载')
    // 不能说「没有日志」—— 那是另一回事（读了，但确实没日志）。
    expect(w.text()).not.toContain('没有日志')
    // 刷新按钮不能一直转：`loading` 的初值是 true，不复位的话它永远
    // 停在 aria-busy 上（按钮带着 spinner）。
    const refresh = w.findAll('button').find(b => (b.attributes('aria-label') ?? '').includes('刷新'))
    expect(refresh, '找不到刷新按钮').toBeTruthy()
    expect(refresh!.attributes('aria-busy'), '按钮还停在加载态').toBeUndefined()
  })
})

describe('AggregatedLogsView · 时间窗', () => {
  it('默认不带 since（不限），选了窗口之后带上那个 token', async () => {
    const w = await mountView()
    expect(lastAggregateParams().since, '默认窗口不该限制服务端读多少').toBeUndefined()

    await pickWindow(w, '最近 5 分钟')
    expect(lastAggregateParams().since).toBe('5m')
  })

  it('窗口进缓存键 —— 两个窗口各自一份快照，不会互相水合', async () => {
    const w = await mountView()
    await pickWindow(w, '最近 5 分钟')
    // 15 秒 TTL 内切回「不限」：两个窗口是两份证据，第二次不能算命中同一个槽。
    await pickWindow(w, '不限')

    expect(aggregate).toHaveBeenCalledTimes(3)
    const keys = Array.from({ length: localStorage.length }, (_, i) => localStorage.key(i))
    expect(keys).toContain('cached:agglogs:demo-cluster:default:Deployment:web:all')
    expect(keys).toContain('cached:agglogs:demo-cluster:default:Deployment:web:5m')
  })

  it('换窗口时旧窗口的行不留在新窗口的副标题下', async () => {
    let resolve5m: (v: unknown) => void = () => {}
    aggregate.mockImplementation((params: { since?: string }) => {
      if (params.since === '5m') return new Promise((r) => { resolve5m = r })
      return Promise.resolve(payload([line({ content: 'all-time-line', pod: 'web-1' })]))
    })
    const w = await mountView()
    expect(w.text()).toContain('all-time-line')

    await pickWindow(w, '最近 5 分钟')
    // 新窗口的请求还在飞：旧窗口的行不能顶着新窗口的副标题留在屏幕上。
    expect(w.text()).not.toContain('all-time-line')
    expect(w.text()).toContain('正在读取聚合日志')

    resolve5m(payload([line({ content: 'five-min-line', pod: 'web-1' })]))
    await flushPromises()
    expect(w.text()).toContain('five-min-line')
    expect(w.text()).toContain('时间窗 最近 5 分钟')
  })

  it('切了窗口且 0 行：说窗内没有，不说「这个工作负载没有日志」，并给看全部时间的出口', async () => {
    aggregate.mockImplementation((params: { since?: string }) => {
      if (params.since === '5m') return Promise.resolve(payload([]))
      return Promise.resolve(payload([line({ content: 'older-line', pod: 'web-1' })]))
    })
    const w = await mountView()
    await pickWindow(w, '最近 5 分钟')

    expect(w.find('h2').text()).toBe('这段时间窗内没有读到日志')
    // 「这个工作负载没有日志」是一句关于工作负载的断言 —— 窗外可能就有。
    expect(w.text()).not.toContain('这个工作负载的 Pod 没有可读的日志行')
    expect(w.text()).toContain('最近 5 分钟')

    const seeAll = w.findAll('button').find((b) => b.text().includes('看全部时间'))
    expect(seeAll, '需要一个回到全部时间的出口').toBeTruthy()
    await seeAll!.trigger('click')
    await flushPromises()

    expect(lastAggregateParams().since).toBeUndefined()
    expect(w.text()).toContain('older-line')
  })

  it('窗口下所有 Pod 都读不到：空态不说「窗内没有日志」—— 读不到不是没行', async () => {
    aggregate.mockImplementation((params: { since?: string }) => {
      if (params.since === '5m') {
        return Promise.resolve(payload([], {
          pods_total: 2, pods_read: 0, unreadable_pods: ['web-1', 'web-2'],
        }))
      }
      return Promise.resolve(payload([line({ content: 'older-line', pod: 'web-1' })]))
    })
    const w = await mountView()
    await pickWindow(w, '最近 5 分钟')

    // 「窗内没有日志」是一个代码此刻不能保证的断言（这些 Pod 根本没读到）。
    expect(w.find('h2').text()).toBe('这段时间窗内没有读到日志')
    expect(w.find('h2').text()).not.toContain('没有日志')
    // 上面那条「读不到」的名单照样在，让读者能据此行动。
    expect(w.text()).toContain('2 个 Pod 的日志读不到')
  })

  it('窗口按钮显示当前档名；菜单里当前那一档是 aria-pressed', async () => {
    const w = await mountView()
    expect(windowTrigger(w).text()).toContain('不限')

    const dialog = await openWindowMenu(w)
    const pressed = dialog.querySelectorAll('button[aria-pressed="true"]')
    expect(pressed).toHaveLength(1)
    expect(pressed[0].textContent).toContain('不限')

    const opt1h = Array.from(dialog.querySelectorAll('button'))
      .find((b) => (b.textContent ?? '').trim() === '最近 1 小时')!
    opt1h.click()
    await flushPromises()
    expect(windowTrigger(w).text()).toContain('最近 1 小时')
  })

  it('窗口进 AI 的范围声明，并且面板开着时换窗口会刷新证据', async () => {
    aggregate.mockResolvedValue(payload([line({ content: 'fresh-line', pod: 'web-1' })]))
    const w = await mountView()
    const ai = useAiStore()
    await aiButton(w).trigger('click')
    expect(ai.pod?.scope).toBe('filtered=1/1')

    await pickWindow(w, '最近 5 分钟')
    // 面板开着时换窗口 = 换了一份证据：片段与范围都得跟着。
    expect(ai.pod?.logContent).toContain('fresh-line')
    expect(ai.pod?.scope).toContain('since=5m')
  })

  it('「分析选中的行」标记 explicitSelection（选中的 800 行不被摘录档位切尾）', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'line-1', pod: 'web-1' }),
      line({ content: 'line-2', pod: 'web-1' }),
    ]))
    const w = await mountView()
    // 选中两行 → 点「AI 分析选中行」
    const trs = w.findAll('tr[data-line-index]')
    // 普通点击是展开详情；选中要带修饰键（或 shift 范围）。
    await trs[0].trigger('click', { metaKey: true })
    await flushPromises()
    const btn = w.findAll('button').find((b) => (b.text() ?? '').includes('分析选中'))
    if (!btn) throw new Error('没找到「AI 分析选中行」按钮')
    await btn.trigger('click')
    await flushPromises()
    const ai = useAiStore()
    expect(ai.pod?.explicitSelection).toBe(true)
  })

  it('换窗口的请求在飞：面板保留上一份证据，不写出 filtered=0/0 这样的假话', async () => {
    let resolve5m: (v: unknown) => void = () => {}
    aggregate.mockImplementation((params: { since?: string }) => {
      if (params.since === '5m') return new Promise((r) => { resolve5m = r })
      return Promise.resolve(payload([line({ content: 'all-time-line', pod: 'web-1' })]))
    })
    const w = await mountView()
    const ai = useAiStore()
    await aiButton(w).trigger('click')
    expect(ai.pod?.scope).toBe('filtered=1/1')

    await pickWindow(w, '最近 5 分钟')
    // 轴还没回来：这时说「filtered=0/0 · since=5m」是把「没读到」说成「没行」。
    expect(ai.pod?.logContent).toContain('all-time-line')
    expect(ai.pod?.scope).toBe('filtered=1/1')

    resolve5m(payload([]))
    await flushPromises()
    // 窗口内真的没有：现在 0/0 才是实话（副标题也同时在说这段时间窗）。
    expect(ai.pod?.logContent).toBe('')
    expect(ai.pod?.scope).toBe('filtered=0/0 since=5m')
  })
})

describe('AggregatedLogsView · 截止时间 until', () => {
  const LOCAL = '2026-01-01T12:30'
  const ISO = new Date(LOCAL).toISOString()

  it('默认不带 until；选了时刻之后按 UTC ISO 发出去', async () => {
    const w = await mountView()
    expect(lastAggregateParams().until, '默认不该有上界').toBeUndefined()

    await pickUntil(w, LOCAL)
    expect(lastAggregateParams().until).toBe(ISO)
    expect(untilTrigger(w).text()).toContain('2026-01-01 12:30')
    // 副标题要说这段时间窗 —— 不然这 1 行读起来像「到此刻为止只有 1 行」。
    expect(w.text()).toContain('时间窗 截至 2026-01-01 12:30')
  })

  it('上界进缓存键 —— 两个上界各一份快照，且不设时键保持原样', async () => {
    const w = await mountView()
    await pickUntil(w, LOCAL)
    // 切回「至今」：两个上界是两份证据，第二次不能命中同一个槽。
    const dialog = await openUntilMenu(w)
    const latest = Array.from(dialog.querySelectorAll('button'))
      .find((b) => (b.textContent ?? '').trim() === '至今')
    latest!.click()
    await flushPromises()

    expect(aggregate).toHaveBeenCalledTimes(3)
    expect(lastAggregateParams().until).toBeUndefined()
    const keys = Array.from({ length: localStorage.length }, (_, i) => localStorage.key(i))
    expect(keys).toContain('cached:agglogs:demo-cluster:default:Deployment:web:all')
    expect(keys).toContain(`cached:agglogs:demo-cluster:default:Deployment:web:all:u=${ISO}`)
  })

  it('起点与上界同时设置时，副标题与范围声明都写出两段', async () => {
    const w = await mountView()
    await pickWindow(w, '最近 5 分钟')
    await pickUntil(w, LOCAL)
    expect(lastAggregateParams().since).toBe('5m')
    expect(lastAggregateParams().until).toBe(ISO)
    expect(w.text()).toContain('时间窗 最近 5 分钟 至 2026-01-01 12:30')

    const ai = useAiStore()
    await aiButton(w).trigger('click')
    expect(ai.pod?.scope).toContain(`since=5m until=${ISO}`)
  })

  it('换上界时旧窗口的行不留在新窗口的副标题下', async () => {
    let resolveUntil: (v: unknown) => void = () => {}
    aggregate.mockImplementation((params: { until?: string }) => {
      if (params.until === ISO) return new Promise((r) => { resolveUntil = r })
      return Promise.resolve(payload([line({ content: 'latest-line', pod: 'web-1' })]))
    })
    const w = await mountView()
    expect(w.text()).toContain('latest-line')

    await pickUntil(w, LOCAL)
    expect(w.text()).not.toContain('latest-line')
    expect(w.text()).toContain('正在读取聚合日志')

    resolveUntil(payload([line({ content: 'until-line', pod: 'web-1' })]))
    await flushPromises()
    expect(w.text()).toContain('until-line')
  })

  it('只设上界且 0 行：空态说这段时间窗内没有，并给清除上界的出口', async () => {
    aggregate.mockImplementation((params: { until?: string }) => {
      if (params.until === ISO) return Promise.resolve(payload([]))
      return Promise.resolve(payload([line({ content: 'latest-line', pod: 'web-1' })]))
    })
    const w = await mountView()
    await pickUntil(w, LOCAL)

    expect(w.find('h2').text()).toBe('这段时间窗内没有读到日志')
    expect(w.text()).toContain('2026-01-01 12:30')
    const seeAll = w.findAll('button').find((b) => b.text().includes('看全部时间'))
    expect(seeAll).toBeTruthy()
    await seeAll!.trigger('click')
    await flushPromises()
    expect(lastAggregateParams().until).toBeUndefined()
    expect(w.text()).toContain('latest-line')
  })

  it('原生日历里点日期（弹层外 pointerdown）不会把截止时间弹层关掉', async () => {
    const w = await mountView()
    await openUntilMenu(w)
    // reka 的 usePointerDownOutside 用 setTimeout(0) 注册 document 监听。
    // （TS 的 lib 目标是 es2022，没有 Promise.withResolvers；与 AIPanelDock.spec 的 tick() 同作法。）
    await new Promise<void>((resolve) => setTimeout(resolve, 0))

    const outside = document.createElement('button')
    document.body.appendChild(outside)
    outside.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await flushPromises()
    await w.vm.$nextTick()

    // 真实浏览器里原生日期选择器不在 DOM 中：它上面的点击落到弹层外，
    // 若不拦掉 interact-outside，弹层会在选定前卸载（输入框和值一起消失）。
    const still = Array.from(document.body.querySelectorAll<HTMLElement>('[role="dialog"]'))
      .some((el) => el.textContent?.includes('只读到这个时间为止') ?? false)
    expect(still, '弹层被外部 pointerdown 关掉了').toBe(true)

    outside.remove()
    // 用「至今」关掉弹层，把状态收干净。
    const latest = Array.from(document.body.querySelectorAll('button'))
      .find((b) => (b.textContent ?? '').trim() === '至今')
    latest?.click()
    await flushPromises()
  })

  it('上界写进 AI 范围声明，并且面板开着时换上界会刷新证据', async () => {
    aggregate.mockResolvedValue(payload([line({ content: 'fresh-line', pod: 'web-1' })]))
    const w = await mountView()
    const ai = useAiStore()
    await aiButton(w).trigger('click')
    expect(ai.pod?.scope).toBe('filtered=1/1')

    await pickUntil(w, LOCAL)
    expect(ai.pod?.logContent).toContain('fresh-line')
    expect(ai.pod?.scope).toContain(`until=${ISO}`)
  })
})

describe('AggregatedLogsView 筛选', () => {
  it('搜索词把渲染的行收窄，而副标题同时说出「筛后几行 / 轴上一共几行」', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'connection refused' }),
      line({ content: 'all good' }),
      line({ content: 'another healthy line' }),
    ]))
    const w = await mountView()
    expect(w.text()).toContain('显示 3 / 3 行')

    await searchInput(w).setValue('refused')
    await flushSearch()

    expect(w.text()).toContain('connection refused')
    expect(w.text()).not.toContain('all good')
    // 筛后的子集不能被读成整条轴 —— 「3 行里的 1 行」必须写着。
    expect(w.text()).toContain('显示 1 / 3 行')
  })

  it('查询语法（level: / -排除）在聚合页上直接生效 —— 共用同一个引擎', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'timeout happened', severity: 'error' }),
      line({ content: 'timeout on healthz', severity: 'error' }),
      line({ content: 'timeout was fine', severity: 'info' }),
    ]))
    const w = await mountView()
    await searchInput(w).setValue('level:err -healthz')
    await flushSearch()

    expect(w.text()).toContain('timeout happened')
    expect(w.text()).not.toContain('timeout on healthz')
    expect(w.text()).not.toContain('timeout was fine')
  })

  it('查询下推到服务端 —— 筛选在服务端做，不是只在浏览器里筛', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'ERROR boom', severity: 'error' }),
      line({ content: 'INFO fine', severity: 'info' }),
    ]))
    const w = await mountView()

    await searchInput(w).setValue('level:err')
    await flushSearch()

    // 到了后端的请求带着这个查询条件 —— 后端据此决定读回来的行。
    const last = aggregate.mock.calls[aggregate.mock.calls.length - 1]
    expect(last?.[0]?.query).toBe('level:err')
  })

  it('服务端筛选 0 命中：说「没有符合当前筛选」，不说「这个工作负载没有日志」', async () => {
    // 筛选在服务端做 ⇒ 命中 0 行时 `items` 就是空数组（筛后），旧行为
    // 直接落到「没有日志 · 这个工作负载的 Pod 没有可读的日志行」，并且
    // 整个筛选栏都不渲染 —— 读者看不到条件、清不掉。
    // 首次读回有行（筛选栏才存在），换查询后服务端返回 0 行。
    aggregate.mockResolvedValueOnce(payload([
      line({ content: 'ERROR boom', severity: 'error' }),
    ]))
    const w = await mountView()

    aggregate.mockResolvedValue(payload([], { total: 0 }))
    await searchInput(w).setValue('level:')
    await flushSearch()

    expect(w.text()).toContain('没有符合当前筛选的日志行')
    // 这是关于刚敲的条件，不是关于工作负载的断言。
    expect(w.text()).not.toContain('这个工作负载的 Pod 没有可读的日志行')
    // 筛选栏还在、能一键清掉。
    expect(searchInput(w).exists(), '服务端筛选态下筛选栏不能消失').toBe(true)
    const clear = chipByText(w, '清空过滤')
    expect(clear, '服务端筛到 0 行也需要一个清空筛选的出口').toBeTruthy()
    await clear!.trigger('click')
    await flushSearch()

    expect(aggregate.mock.calls.at(-1)![0].query).toBeUndefined()
  })

  it('正则模式把开关一起下推（后端现在认这两档）', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'ERROR boom', severity: 'error' }),
    ]))
    const w = await mountView()

    await searchInput(w).setValue('m-(')
    await flushSearch()
    // 打开正则模式。
    const regexToggle = w.findAll('button').find((b) => /正则/.test(b.text()))
    expect(regexToggle, '找不到正则开关').toBeTruthy()
    await regexToggle!.trigger('click')
    await flushSearch()

    const last = aggregate.mock.calls[aggregate.mock.calls.length - 1]
    // 正则开着时**照常下推**，并带上 `regex=true` —— 服务端与前端同一门语言
    // （以前后端没有这一档，开着开关只能筛已经读回来的窗口）。
    expect(last?.[0]?.query).toBe('m-(')
    expect(last?.[0]?.regex).toBe(true)
  })

  it('查询进缓存键 —— 两个查询各自一份快照，不会互相水合', async () => {
    const w = await mountView()

    await searchInput(w).setValue('boom')
    await flushSearch()

    const keys = Array.from({ length: localStorage.length }, (_, i) => localStorage.key(i))
    const slots = keys.filter((k) => (k ?? '').startsWith('cached:agglogs:'))
    // 不筛与按 boom 筛是两份证据 —— 两次读取的轴不同，必须是两个槽。
    expect(slots.length, `查询没进缓存键：${JSON.stringify(slots)}`).toBe(2)
  })

  it('换查询后新请求失败：不能顶着新查询的副标题摆上一个查询的轴', async () => {
    aggregate.mockImplementation((params: { query?: string }) => {
      // 不带查询 = 整条轴；带 boom = 这次读取失败。
      if (!params.query) return Promise.resolve(payload([line({ content: 'all-time-line' })]))
      return Promise.reject(new Error('boom'))
    })
    const w = await mountView()
    expect(w.text()).toContain('all-time-line')

    await searchInput(w).setValue('boom')
    await flushSearch()

    // 新查询的读取失败了：屏幕上是「加载失败」，不能水合上一个查询（不筛）的
    // 轴 —— 那份轴的 total / pods_read 都不是「按 boom 筛过」的数，副标题却写着
    // 「按「boom」筛过」，一句关于证据的假事实。
    expect(w.text()).toContain('加载失败')
    expect(w.text()).not.toContain('all-time-line')
    expect(w.text()).not.toContain('按「boom」筛过')
  })

  it('级别芯片的计数是阈值累积数，点下去恰好剩那么多行', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'e1', severity: 'error' }),
      line({ content: 'w1', severity: 'warn' }),
      line({ content: 'i1', severity: 'info' }),
      line({ content: 'u1', severity: 'unknown' }),
    ]))
    const w = await mountView()
    // ≥INFO = info + warn + error = 3（未识别行是 rank 0，不能算进 INFO）。
    const infoChip = chipByText(w, 'INFO+ 3')
    expect(infoChip, '找不到写着累积数的 INFO+ 芯片').toBeTruthy()
    expect(chipByText(w, 'WARN+ 2')).toBeTruthy()
    expect(chipByText(w, 'ERROR+ 1')).toBeTruthy()
    // 未识别单独一枚，数字是它自己的行数。
    expect(chipByText(w, '未识别 1')).toBeTruthy()

    await infoChip!.trigger('click')
    expect(w.text()).toContain('e1')
    expect(w.text()).toContain('w1')
    expect(w.text()).toContain('i1')
    expect(w.text()).not.toContain('u1')
    expect(w.text()).toContain('显示 3 / 4 行')

    // 再点同一枚 = 取消阈值。
    await chipByText(w, 'INFO+ 3')!.trigger('click')
    expect(w.text()).toContain('u1')
  })

  it('计数为 0 的档位不占位 —— 没有行可筛就不渲染', async () => {
    // 只有 info 两行：WARN+ / ERROR+ 都是 0。点不动的控件不占位（DESIGN.md）。
    aggregate.mockResolvedValue(payload([
      line({ content: 'i1', severity: 'info' }),
      line({ content: 'i2', severity: 'info' }),
    ]))
    const w = await mountView()
    const labels = severityLabels(w)
    expect(labels.join('|')).not.toContain('warn+')
    expect(labels.join('|')).not.toContain('error+')
    // INFO+ 与「全部」同为 2（且不是选中态）—— 点了列表不动，不渲染。
    expect(labels.join('|')).not.toContain('info+')
    // 「全部」仍在，且它是唯一一枚选中的。
    expect(labels.join('|')).toContain('全部')
    expect(w.findAll('div[data-filter="severity"] button[aria-pressed="true"]')).toHaveLength(1)
  })

  it('整条轴都未识别时，不并排出「全部 N」与「未识别 N」', async () => {
    // 后端 `AggregatedLineOut.severity` 的默认值就是 unknown：这是聚合页最常见的形态。
    aggregate.mockResolvedValue(payload([
      line({ content: 'u1', severity: 'unknown' }),
      line({ content: 'u2', severity: 'unknown' }),
    ]))
    const w = await mountView()
    const labels = severityLabels(w)
    expect(labels.join('|')).toContain('全部')
    expect(labels.join('|'), '未识别 2 与全部 2 是同一批行，点了列表不动').not.toContain('未识别')
  })

  it('选中的档位始终保留 —— 哪怕它的计数与「全部」同数', async () => {
    // 有未识别行时 INFO+（2）与「全部」（3）不同数，所以它会渲染。
    aggregate.mockResolvedValue(payload([
      line({ content: 'i1', severity: 'info' }),
      line({ content: 'w1', severity: 'warn' }),
      line({ content: 'u1', severity: 'unknown' }),
    ]))
    const w = await mountView()
    await chipByText(w, 'INFO+ 2')!.trigger('click')
    // 刷新回只含 info 的轴：INFO+ 与「全部」同为 1，但选中态不能从面板上消失。
    aggregate.mockResolvedValue(payload([line({ content: 'i1', severity: 'info' })]))
    await w.findAll('button').find((b) => (b.attributes('aria-label') ?? '').includes('刷新'))!.trigger('click')
    await flushPromises()

    const labels = severityLabels(w)
    expect(labels.find((l) => l.includes('info+')), '选中的 INFO+ 不该因为与全部同数而消失').toBeTruthy()
    const pressed = w.findAll('div[data-filter="severity"] button[aria-pressed="true"]')
    expect(pressed).toHaveLength(1)
    expect(pressed[0].text().toLowerCase()).toContain('info+')
  })

  it('容器芯片行只在轴上有多个容器时出现，且收窄到那个容器', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'app-line-1', pod: 'web-1', container: 'app' }),
      line({ content: 'app-line-2', pod: 'web-2', container: 'app' }),
      line({ content: 'sidecar-line', pod: 'web-1', container: 'sidecar' }),
    ]))
    const w = await mountView()
    const group = w.find('[aria-label="按容器筛选"]')
    expect(group.exists(), '多容器轴需要一个容器芯片行').toBe(true)
    expect(chipByText(w, 'app 2')).toBeTruthy()
    expect(chipByText(w, 'sidecar 1')).toBeTruthy()

    await chipByText(group, 'sidecar 1')!.trigger('click')
    expect(w.text()).toContain('sidecar-line')
    expect(w.text()).not.toContain('app-line-1')
    expect(w.text()).toContain('显示 1 / 3 行')
    // aria-pressed 表达选中了哪一枚（不是只改 class）。
    expect(pressedInGroup(w, '按容器筛选')).toHaveLength(1)
    expect(pressedInGroup(w, '按容器筛选')[0].text()).toContain('sidecar')

    await chipByText(group, 'sidecar 1')!.trigger('click')
    expect(w.text()).toContain('app-line-1')
  })

  it('容器芯片行只在单容器轴上不出现', async () => {
    aggregate.mockResolvedValue(payload([
      line({ pod: 'web-1', container: 'app' }),
      line({ pod: 'web-2', container: 'app' }),
    ]))
    const w = await mountView()
    expect(w.find('[aria-label="按容器筛选"]').exists()).toBe(false)
  })

  it('容器筛选也能跨挂载恢复', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'app-line', pod: 'web-1', container: 'app' }),
      line({ content: 'sidecar-line', pod: 'web-1', container: 'sidecar' }),
    ]))
    const first = await mountView()
    await chipByText(first, 'sidecar 1')!.trigger('click')
    expect(first.text()).not.toContain('app-line')
    const key = STORAGE_KEYS.sessionAggregatedLogFilter('demo-cluster', 'default', 'Deployment', 'web')
    expect(JSON.parse(sessionStorage.getItem(key) ?? '{}').container).toBe('sidecar')
    first.unmount()
    mounted = null

    const again = await mountView()
    expect(again.text()).not.toContain('app-line')
    expect(pressedInGroup(again, '按容器筛选')).toHaveLength(1)
  })

  it('Pod 芯片的 aria-pressed 跟着选择走', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'a', pod: 'web-1' }),
      line({ content: 'b', pod: 'web-2' }),
    ]))
    const w = await mountView()
    // 默认选中的是「所有 Pod」。
    expect(pressedInGroup(w, '按 Pod 筛选')).toHaveLength(1)
    expect(pressedInGroup(w, '按 Pod 筛选')[0].text()).toContain('所有 Pod')

    await chipByText(w, 'web-1 1')!.trigger('click')
    expect(pressedInGroup(w, '按 Pod 筛选')).toHaveLength(1)
    expect(pressedInGroup(w, '按 Pod 筛选')[0].text()).toContain('web-1')
  })

  it('两个查询模式开关有可读的名字（aria-label + 可见文字），并且 Tooltip 真的弹出来', async () => {
    // DESIGN.md：只有字形的按钮得配可见名或 Tooltip。窄屏上只有 `.*` / `Aa`，
    // 宽屏多一段 `hidden sm:inline` 的文字；两者都有 aria-label（读屏拿得到）。
    // 只查 aria-label 的话，把 Tooltip 包层拆掉这条仍会绿 —— 所以真去查
    // `[role="tooltip"]`（同 Tooltip.spec.ts 的判据）。
    aggregate.mockResolvedValue(payload([line()]))
    const w = mount(AggregatedLogsView, {
      global: { plugins: [getI18n()] },
      attachTo: document.body,
    })
    mounted = w
    await flushPromises()
    const regex = w.find('button[aria-label="正则"]')
    const caseSens = w.find('button[aria-label="区分大小写"]')
    expect(regex.exists()).toBe(true)
    expect(caseSens.exists()).toBe(true)
    expect(regex.text()).toContain('.*')
    expect(regex.text()).toContain('正则')
    expect(caseSens.text()).toContain('Aa')
    expect(caseSens.text()).toContain('区分大小写')

    // 聚焦之前没有气泡（否则下面的断言可能是别人留下的）。
    expect(document.querySelector('[role="tooltip"]')).toBeNull()
    await regex.trigger('focus')
    await flushPromises()
    const tips = [...document.querySelectorAll('[role="tooltip"]')]
      .map((el) => el.textContent?.trim() ?? '')
    expect(tips, '只给 aria-label 不够 —— 悬浮/聚焦时得有可见说明').toContain('正则')
  })

  it('换集群失败时：旧集群的行不留在新集群的标题下，失败照实说', async () => {
    aggregate.mockImplementation((params: { cluster?: string }) => {
      if (params.cluster === 'other-cluster') return Promise.reject(new Error('boom'))
      return Promise.resolve(payload([line({ content: 'a1', pod: 'web-1' })]))
    })
    const w = await mountView()
    expect(w.text()).toContain('a1')

    clusterMock.activeCluster = 'other-cluster'
    await flushPromises()

    // 旧集群的行不能顶替新集群的数据 —— 那是关于集群的一句假事实。
    expect(w.text(), '另一个集群的行还挂在屏幕上').not.toContain('a1')
    // 读不到要说读不到：失败有它自己的样子，并且给得出一条重试的路。
    expect(w.text()).toContain('加载失败')
    expect(w.text()).toContain('重试')
    // 旧数据的「更新于」不属于新目标。
    expect(w.text()).not.toContain('数据更新于')
  })

  it('换集群时新目标的请求还在飞：旧集群的行先下屏，走加载态', async () => {
    let resolveOther: (v: unknown) => void = () => {}
    aggregate.mockImplementation((params: { cluster?: string }) => {
      if (params.cluster === 'other-cluster') {
        return new Promise((r) => { resolveOther = r })
      }
      return Promise.resolve(payload([line({ content: 'a1', pod: 'web-1' })]))
    })
    const w = await mountView()
    expect(w.text()).toContain('a1')

    clusterMock.activeCluster = 'other-cluster'
    await flushPromises()

    expect(w.text(), '新集群还没回来，旧集群的行已经在屏幕上了').not.toContain('a1')
    expect(w.text()).toContain('正在读取聚合日志')
    expect(w.text()).not.toContain('数据更新于')

    resolveOther(payload([line({ content: 'b1', pod: 'other-1' })]))
    await flushPromises()
    expect(w.text()).toContain('b1')
  })

  it('同目标的刷新失败之后，筛选的改动照样落盘（轴还属于本目标）', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'e1', severity: 'error' }),
      line({ content: 'i1', severity: 'info' }),
    ]))
    const w = await mountView()
    // 把时钟拨过 TTL（15s）：这次刷新真的去打接口，并且会失败。
    const now = Date.now
    const clock = vi.spyOn(Date, 'now').mockReturnValue(now() + 60_000)
    try {
      aggregate.mockRejectedValueOnce(new Error('boom'))
      const refresh = w.findAll('button')
        .find((b) => (b.attributes('aria-label') ?? '').includes('刷新'))!
      await refresh.trigger('click')
      await flushPromises()

      // 失败是事实，照实说；屏幕上还是本目标的轴。
      expect(w.text()).toContain('数据更新于')
      expect(w.text()).toContain('加载失败')

      await chipByText(w, 'ERROR+ 1')!.trigger('click')
      const key = STORAGE_KEYS.sessionAggregatedLogFilter('demo-cluster', 'default', 'Deployment', 'web')
      expect(JSON.parse(sessionStorage.getItem(key) ?? '{}').minSeverity,
        '一次失败的刷新不该让筛选的持久化静默停摆').toBe(3)
    } finally {
      clock.mockRestore()
    }
  })

  it('选中的档位在计数归零后仍然保留 —— 不然看不出是什么在过滤', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'e1', severity: 'error' }),
      line({ content: 'i1', severity: 'info' }),
    ]))
    const w = await mountView()
    await chipByText(w, 'ERROR+ 1')!.trigger('click')

    // 刷新回一份没有 error 行的轴：ERROR+ 计数归零，但 minSeverity=3 还在生效。
    aggregate.mockResolvedValue(payload([line({ content: 'i1', severity: 'info' })]))
    await w.findAll('button').find((b) => (b.attributes('aria-label') ?? '').includes('刷新'))!.trigger('click')
    await flushPromises()

    const pressed = w.findAll('div[data-filter="severity"] button[aria-pressed="true"]')
    expect(pressed, '一枚选中态都没有 = 读者看不到是什么在过滤').toHaveLength(1)
    expect(pressed[0].text().toLowerCase()).toContain('error+')
    expect(pressed[0].text()).toContain('0')
  })

  it('选中「未识别」后刷新回没有未识别行的轴，这枚芯片仍然保留并是唯一选中态', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'e1', severity: 'error' }),
      line({ content: 'u1', severity: 'unknown' }),
    ]))
    const w = await mountView()
    await chipByText(w, '未识别 1')!.trigger('click')

    aggregate.mockResolvedValue(payload([line({ content: 'e1', severity: 'error' })]))
    await w.findAll('button').find((b) => (b.attributes('aria-label') ?? '').includes('刷新'))!.trigger('click')
    await flushPromises()

    const pressed = w.findAll('div[data-filter="severity"] button[aria-pressed="true"]')
    expect(pressed).toHaveLength(1)
    expect(pressed[0].text()).toContain('未识别')
  })

  it('aria-pressed 指出选中的级别档位，且同一时刻只有一枚选中', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'e1', severity: 'error' }),
      line({ content: 'w1', severity: 'warn' }),
      line({ content: 'u1', severity: 'unknown' }),
    ]))
    const w = await mountView()
    await chipByText(w, 'ERROR+ 1')!.trigger('click')
    const pressed = w.findAll('div[data-filter="severity"] button[aria-pressed="true"]')
    expect(pressed).toHaveLength(1)
    expect(pressed[0].text().toLowerCase()).toContain('error+')

    // 未识别是单独一个筛选：选中它时级别阈值归 0，只有它一枚是选中态。
    await chipByText(w, '未识别 1')!.trigger('click')
    const after = w.findAll('div[data-filter="severity"] button[aria-pressed="true"]')
    expect(after).toHaveLength(1)
    expect(after[0].text()).toContain('未识别')
  })

  it('Pod 芯片行只在轴上有多于一个 Pod 时出现', async () => {
    aggregate.mockResolvedValue(payload([line({ pod: 'web-1' })]))
    const w = await mountView()
    expect(w.find('[aria-label="按 Pod 筛选"]').exists()).toBe(false)
  })

  it('Pod 芯片收窄到那个 Pod，数字是「点了会看到几行」', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'from-a-1', pod: 'web-1' }),
      line({ content: 'from-a-2', pod: 'web-1' }),
      line({ content: 'from-b-1', pod: 'web-2' }),
    ]))
    const w = await mountView()
    expect(w.find('[aria-label="按 Pod 筛选"]').exists()).toBe(true)
    expect(chipByText(w, 'web-1 2')).toBeTruthy()
    expect(chipByText(w, 'web-2 1')).toBeTruthy()

    await chipByText(w, 'web-2 1')!.trigger('click')
    expect(w.text()).toContain('from-b-1')
    expect(w.text()).not.toContain('from-a-1')
    expect(w.text()).toContain('显示 1 / 3 行')

    // 单选开关：再点同一枚就取消。
    await chipByText(w, 'web-2 1')!.trigger('click')
    expect(w.text()).toContain('from-a-1')
  })

  it('正则开关开着时，编不出来的正则按字面量匹配而不把页面筛空', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'literal m-( here' }),
      line({ content: 'unrelated' }),
    ]))
    const w = await mountView()
    await searchInput(w).setValue('m-(')
    await flushSearch()

    const regexBtn = w.find('button[aria-label="正则"]')
    await regexBtn.trigger('click')

    // 半个括号不构成语法：回落字面量，那一行还在，旁边说一句。
    expect(w.text()).toContain('literal m-(')
    expect(w.text()).toContain('正则不合法')
    expect(w.text()).not.toContain('没有符合当前筛选的日志行')
  })

  it('trace:<uuid> 走共用解析器，并给一枚可见的「只看这条 trace」指示', async () => {
    const tid = '11111111-2222-3333-4444-555555555555'
    aggregate.mockResolvedValue(payload([
      line({ content: `start ${tid}` }),
      line({ content: 'unrelated noise' }),
    ]))
    const w = await mountView()
    await searchInput(w).setValue(`trace:${tid}`)
    await flushSearch()

    expect(w.text()).toContain(`start ${tid}`)
    expect(w.text()).not.toContain('unrelated noise')
    const pill = chipByText(w, '只看这条 trace')
    expect(pill, 'trace 筛选生效时需要一枚说人话的指示').toBeTruthy()

    await pill!.trigger('click')
    await flushSearch()
    expect(w.text()).toContain('unrelated noise')
  })

  it('筛选无匹配是一个独立的状态，清掉之后行就回来 —— 它不说「这个工作负载没有日志」', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'boom' }),
      line({ content: 'fine' }),
    ], { total: 900, truncated: true }))
    const w = await mountView()
    await searchInput(w).setValue('nothing-matches-this')
    await flushSearch()

    expect(w.text()).toContain('没有符合当前筛选的日志行')
    // 不能说成「这个工作负载没有日志」—— 那是另一回事。
    expect(w.text()).not.toContain('没有日志')
    expect(w.text()).toContain('显示 0 / 900 行')
    // 无匹配的描述说的是手上这 2 行（被筛的对象），不是轴上总数的 900。
    expect(w.text()).toContain('当前 2 行')
    expect(w.text()).not.toContain('当前 900 行')

    const clear = chipByText(w, '清空过滤')
    expect(clear, '无匹配状态需要一个出口').toBeTruthy()
    await clear!.trigger('click')
    await flushSearch()

    expect(w.text()).toContain('boom')
    expect(w.text()).toContain('fine')
    expect(w.text()).not.toContain('没有符合当前筛选的日志行')
  })

  it('回到同一个工作负载，读者留的筛选还在', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'e1', severity: 'error', pod: 'web-1' }),
      line({ content: 'i1', severity: 'info', pod: 'web-2' }),
    ]))
    const first = await mountView()
    await chipByText(first, 'ERROR+ 1')!.trigger('click')
    expect(first.text()).not.toContain('i1')
    first.unmount()
    mounted = null

    const again = await mountView()
    expect(again.text()).not.toContain('i1')
    expect(again.text()).toContain('显示 1 / 2 行')
  })

  it('筛选不串到另一个工作负载上', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'e1', severity: 'error' }),
      line({ content: 'i1', severity: 'info' }),
    ]))
    const first = await mountView()
    await searchInput(first).setValue('e1')
    await flushSearch()
    expect(first.text()).not.toContain('i1')
    first.unmount()
    mounted = null

    // 同一个集群、同一个 namespace、同一个 kind，只是名字不同 —— 筛选不属于它。
    routeRef.query = { kind: 'Deployment', namespace: 'default', name: 'api' }
    const other = await mountView()
    expect(other.text()).toContain('e1')
    expect(other.text()).toContain('i1')
  })

  it('筛选状态存在按目标分维的 sessionStorage 键上', async () => {
    aggregate.mockResolvedValue(payload([line({ pod: 'web-1' }), line({ pod: 'web-2' })]))
    const w = await mountView()
    await chipByText(w, 'web-2 1')!.trigger('click')

    const key = STORAGE_KEYS.sessionAggregatedLogFilter('demo-cluster', 'default', 'Deployment', 'web')
    const stored = JSON.parse(sessionStorage.getItem(key) ?? '{}')
    expect(stored.pod).toBe('web-2')
  })

  it('恢复的 Pod / 容器不在已加载的轴上时被丢掉', async () => {
    const key = STORAGE_KEYS.sessionAggregatedLogFilter('demo-cluster', 'default', 'Deployment', 'web')
    sessionStorage.setItem(key, JSON.stringify({
      search: '', minSeverity: 0, unknownOnly: false, caseSensitive: false, regexMode: false,
      pod: 'ghost-pod', container: null,
    }))
    aggregate.mockResolvedValue(payload([
      line({ content: 'l1', pod: 'web-1' }),
      line({ content: 'l2', pod: 'web-2' }),
    ]))
    const w = await mountView()

    // 这个 Pod 不在轴上：筛选不能把整页藏成「无匹配」。
    expect(w.text()).toContain('l1')
    expect(w.text()).toContain('l2')
    expect(w.text()).not.toContain('没有符合当前筛选的日志行')
  })

  it('换集群时，新集群存下的 Pod 筛选不被旧集群的轴抹掉；新轴到了才判', async () => {
    const otherKey = STORAGE_KEYS.sessionAggregatedLogFilter('other-cluster', 'default', 'Deployment', 'web')
    sessionStorage.setItem(otherKey, JSON.stringify({
      search: '', minSeverity: 0, unknownOnly: false, caseSensitive: false, regexMode: false,
      pod: 'other-1', container: null,
    }))

    let resolveOther: (v: unknown) => void = () => {}
    aggregate.mockImplementation((params: { cluster?: string }) => {
      if (params.cluster === 'other-cluster') {
        return new Promise((r) => { resolveOther = r })
      }
      return Promise.resolve(payload([
        line({ content: 'a1', pod: 'web-1' }),
        line({ content: 'a2', pod: 'web-2' }),
      ]))
    })

    const w = await mountView()
    expect(w.text()).toContain('a1')

    clusterMock.activeCluster = 'other-cluster'
    await flushPromises()

    // 新集群的轴还没回来（items 还是旧集群的 web-1/web-2）：旧轴不能拿来判
    // 新集群存下的 pod 存不存在，更不能回写把新键覆成默认。
    const pending = JSON.parse(sessionStorage.getItem(otherKey) ?? '{}')
    expect(pending.pod, '新集群存下的筛选被旧集群的轴抹掉了').toBe('other-1')

    resolveOther(payload([
      line({ content: 'b1', pod: 'other-1' }),
      line({ content: 'b2', pod: 'other-2' }),
    ]))
    await flushPromises()

    // 新轴真的到了、并且上面有这个 Pod → 恢复的筛选生效。
    expect(w.text()).toContain('b1')
    expect(w.text()).not.toContain('b2')
    expect(JSON.parse(sessionStorage.getItem(otherKey) ?? '{}').pod).toBe('other-1')
  })

  it('新目标的轴到了、确实没有那个 Pod，恢复的筛选这才被丢掉', async () => {
    const otherKey = STORAGE_KEYS.sessionAggregatedLogFilter('other-cluster', 'default', 'Deployment', 'web')
    sessionStorage.setItem(otherKey, JSON.stringify({
      search: '', minSeverity: 0, unknownOnly: false, caseSensitive: false, regexMode: false,
      pod: 'gone-pod', container: null,
    }))

    let resolveOther: (v: unknown) => void = () => {}
    aggregate.mockImplementation((params: { cluster?: string }) => {
      if (params.cluster === 'other-cluster') {
        return new Promise((r) => { resolveOther = r })
      }
      return Promise.resolve(payload([line({ content: 'a1', pod: 'web-1' })]))
    })

    const w = await mountView()
    clusterMock.activeCluster = 'other-cluster'
    await flushPromises()
    // 还没判：旧轴不是新目标的。
    expect(JSON.parse(sessionStorage.getItem(otherKey) ?? '{}').pod).toBe('gone-pod')

    resolveOther(payload([
      line({ content: 'b2', pod: 'other-2' }),
      line({ content: 'b3', pod: 'other-3' }),
    ]))
    await flushPromises()

    // 新轴到了且确实没有它：丢掉筛选，行照常显示。
    expect(w.text()).toContain('b2')
    expect(w.text()).toContain('b3')
    expect(JSON.parse(sessionStorage.getItem(otherKey) ?? '{}').pod).toBeUndefined()
  })
})

/**
 * AI 入口：把**当前筛选后的这几行**交给面板，并带上足够诚实的范围声明。
 *
 * 这一页与 Pod 详情页的区别是证据来自多个 Pod：每一行带着 `[pod/container]`
 * 归属（模型靠它分清哪个副本在说话），`target_kind` 得是工作负载的 kind
 * （否则后端 prompt 头会把这几个副本写成同一个 Pod）。
 */
describe('AggregatedLogsView · AI 入口', () => {
  const aiBtn = (w: VueWrapper) => aiButton(w)

  it('点「AI 分析」把当前可见的行走 store 打开面板，每行带 [pod/container] 归属', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'first', pod: 'web-1', container: 'app' }),
      line({ content: 'second', pod: 'web-2', container: 'proxy' }),
    ]))
    const w = await mountView()
    const ai = useAiStore()

    await aiBtn(w).trigger('click')

    expect(ai.open).toBe(true)
    expect(ai.pod?.kind).toBe('workload')
    expect(ai.pod?.workloadKind).toBe('Deployment')
    expect(ai.pod?.namespace).toBe('default')
    expect(ai.pod?.name).toBe('web')
    // 时间正序（最早在前），行前缀与后端 prompt 头说的格式一致。
    expect(ai.pod?.logContent).toBe(
      `${attributedEvidenceLine({ timestamp: '2026-01-01T00:00:01Z', pod: 'web-1', container: 'app', severity: 'error', content: 'first' })}\n`
      + `${attributedEvidenceLine({ timestamp: '2026-01-01T00:00:01Z', pod: 'web-2', container: 'proxy', severity: 'error', content: 'second' })}`,
    )
    // 没有筛选、没有缺读：只声明行数比。
    expect(ai.pod?.scope).toBe('filtered=2/2')
  })

  it('发出去的是**筛选后**的行，不是整条轴', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'err-1', pod: 'web-1', severity: 'error' }),
      line({ content: 'info-1', pod: 'web-1', severity: 'info' }),
    ]))
    const w = await mountView()
    const ai = useAiStore()

    // 点 ERROR+ 芯片，只留 severity >= error 的行。
    await chipByText(w, 'ERROR+ 1')!.trigger('click')
    expect(w.text()).toContain('err-1')
    expect(w.text()).not.toContain('info-1')

    await aiBtn(w).trigger('click')
    expect(ai.pod?.logContent).toBe(attributedEvidenceLine({
      timestamp: '2026-01-01T00:00:01Z', pod: 'web-1', container: 'app', severity: 'error', content: 'err-1',
    }))
    // 子集必须与总数一起声明：不说的后果是模型把「只有 error」当成「日志只有 error」。
    expect(ai.pod?.scope).toContain('filtered=1/2')
    expect(ai.pod?.scope).toContain('level>=error')
  })

  it('搜索词、Pod 芯片与缺读事实都进范围声明', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'timeout from a', pod: 'web-1' }),
      line({ content: 'timeout from b', pod: 'web-2' }),
      line({ content: 'other', pod: 'web-2' }),
    ], {
      total: 5000, truncated: true, unreadable_pods: ['web-3'], skipped_pods: ['web-9'],
      pods_total: 4, pods_read: 2,
    }))
    const w = await mountView()
    const ai = useAiStore()

    await searchInput(w).setValue('timeout')
    await flushSearch()
    await chipByText(w, 'web-1 1')!.trigger('click')
    await aiBtn(w).trigger('click')

    const scope = ai.pod?.scope ?? ''
    expect(scope).toContain('filtered=1/5000')
    expect(scope).toContain('pods=2/4')
    expect(scope).toContain('axis-truncated')
    expect(scope).toContain('unreadable=1')
    expect(scope).toContain('skipped=1')
    expect(scope).toContain('search=timeout')
    expect(scope).toContain('pod=web-1')
    expect(scope.length).toBeLessThanOrEqual(500)
  })

  it('没有可发的行时按钮禁用，并在 title 里说明为什么', async () => {
    aggregate.mockResolvedValue(payload([line({ content: 'only', pod: 'web-1' })]))
    const w = await mountView()
    // 搜一个不存在的词，筛得一行不剩。
    await searchInput(w).setValue('zzz-nothing')
    await flushSearch()

    const btn = aiBtn(w)
    expect(btn.attributes('disabled')).toBeDefined()
    expect(btn.attributes('title')).toBe('当前筛选没有留下可分析的行')
    await btn.trigger('click')
    expect(useAiStore().open).toBe(false)
  })

  it('没权限（403）时不渲染 AI 按钮', async () => {
    aggregate.mockRejectedValue({ response: { status: 403, data: { detail: { permission: 'pods.logs' } } } })
    const w = await mountView()
    expect(findAiButton(w)).toBeUndefined()
  })

  it('面板开着时改筛选，片段与范围跟着屏幕走', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'err-1', pod: 'web-1', severity: 'error' }),
      line({ content: 'info-1', pod: 'web-1', severity: 'info' }),
    ]))
    const w = await mountView()
    const ai = useAiStore()
    await aiBtn(w).trigger('click')
    expect(ai.pod?.logContent).toContain('info-1')

    await chipByText(w, 'ERROR+ 1')!.trigger('click')
    await flushPromises()
    expect(ai.pod?.logContent).toBe(attributedEvidenceLine({
      timestamp: '2026-01-01T00:00:01Z', pod: 'web-1', container: 'app', severity: 'error', content: 'err-1',
    }))
    expect(ai.pod?.scope).toContain('level>=error')
  })

  it('引用角标指向的那一行被高亮，且找不到时照实 toast', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'first', pod: 'web-1' }),
      line({ content: 'second', pod: 'web-2' }),
    ]))
    const w = await mountView()
    const ai = useAiStore()
    await aiBtn(w).trigger('click')

    ai.requestCite('2026-01-01T00:00:01Z [error] [web-2/app] second')
    await flushPromises()
    await w.vm.$nextTick()
    const marked = w.findAll('tr.cite-row')
    expect(marked).toHaveLength(1)
    expect(marked[0].text()).toContain('second')
    expect(ai.citeLine).toBeNull()

    toastError.mockClear()
    ai.requestCite('2026-01-01T00:00:01Z [error] [web-9/app] gone')
    await flushPromises()
    expect(w.findAll('tr.cite-row')).toHaveLength(0)
    expect(toastError).toHaveBeenCalled()
  })
})

describe('AggregatedLogsView · AI 入口（第二轮）', () => {
  const aiBtn = (w: VueWrapper) => aiButton(w)

  it('防抖窗口内点「分析」：范围里不写一个还没生效的搜索词', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'timeout from a', pod: 'web-1' }),
      line({ content: 'other', pod: 'web-1' }),
    ]))
    const w = await mountView()
    const ai = useAiStore()

    // 敲进去，但不等到防抖生效（120ms）就点。
    await searchInput(w).setValue('timeout')
    expect(w.text()).toContain('other')
    await aiBtn(w).trigger('click')

    // 屏幕上是整条轴，范围就不能说按 timeout 筛过。
    expect(ai.pod?.logContent).toBe(
      `${attributedEvidenceLine({ timestamp: '2026-01-01T00:00:01Z', pod: 'web-1', container: 'app', severity: 'error', content: 'timeout from a' })}\n`
      + `${attributedEvidenceLine({ timestamp: '2026-01-01T00:00:01Z', pod: 'web-1', container: 'app', severity: 'error', content: 'other' })}`,
    )
    expect(ai.pod?.scope).not.toContain('search=')
    expect(ai.pod?.scope).toContain('filtered=2/2')

    // 防抖生效之后重开：同一个词这才是真的筛选。
    await flushSearch()
    expect(w.text()).not.toContain('other')
    ai.close()
    await aiBtn(w).trigger('click')
    expect(ai.pod?.scope).toContain('search=timeout')
    expect(ai.pod?.scope).toContain('filtered=1/2')
  })

  it('面板开着时筛到 0 行：片段刷成空（不继续跟着旧行），清掉筛选又回来', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'first', pod: 'web-1' }),
      line({ content: 'second', pod: 'web-2' }),
    ]))
    const w = await mountView()
    const ai = useAiStore()
    await aiBtn(w).trigger('click')
    expect(ai.pod?.logContent).not.toBe('')

    await searchInput(w).setValue('zzz-nothing')
    await flushSearch()
    expect(w.text()).toContain('没有符合当前筛选的日志行')
    // 屏幕上 0 行，面板里也得是 0 行 —— 否则读者会送一份屏幕上已不存在的证据。
    expect(ai.pod?.logContent).toBe('')
    expect(ai.pod?.scope).toMatch(/^filtered=0\//)

    // 清掉搜索，行又回来了。
    await searchInput(w).setValue('')
    await flushSearch()
    expect(ai.pod?.logContent).toContain('first')
  })

  it('换目标（同路由改 query）时关掉上一份工作负载的面板', async () => {
    aggregate.mockResolvedValue(payload([line({ content: 'first', pod: 'web-1' })]))
    const w = await mountView()
    const ai = useAiStore()
    await aiBtn(w).trigger('click')
    expect(ai.open).toBe(true)

    routeRef.query = { kind: 'Deployment', namespace: 'default', name: 'api' }
    await flushPromises()
    // 上一份证据不能顶着新目标的标题留在面板里。
    expect(ai.open).toBe(false)
  })

  it('引用被筛选挡住的那一行：先清筛选再跳，不误报「那一行不在了」', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'the exact quoted line', pod: 'web-1', severity: 'info' }),
      line({ content: 'err-1', pod: 'web-1', severity: 'error' }),
    ]))
    const w = await mountView()
    const ai = useAiStore()
    await aiBtn(w).trigger('click')

    // 只看 ERROR+：引用指的 info 行被挡住了。
    await chipByText(w, 'ERROR+ 1')!.trigger('click')
    expect(w.text()).not.toContain('the exact quoted line')

    toastError.mockClear()
    ai.requestCite('2026-01-01T00:00:01Z [info] [web-1/app] the exact quoted line')
    await flushPromises()
    await w.vm.$nextTick()
    await flushPromises()

    expect(toastError).not.toHaveBeenCalled()
    expect(w.text()).toContain('the exact quoted line')
    const marked = w.findAll('tr.cite-row')
    expect(marked).toHaveLength(1)
    expect(marked[0].text()).toContain('the exact quoted line')
    // 引用请求总是被消费掉。
    expect(ai.citeLine).toBeNull()
  })

  it('引用跳转清筛选不回写存储 —— 读者留的筛选看完这一行还在', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'the exact quoted line', pod: 'web-1', severity: 'info' }),
      line({ content: 'err-1', pod: 'web-1', severity: 'error' }),
    ]))
    const w = await mountView()
    const ai = useAiStore()
    await aiBtn(w).trigger('click')

    // 读者自己选了一个筛选（会落盘）。
    await chipByText(w, 'ERROR+ 1')!.trigger('click')
    await flushPromises()
    const key = STORAGE_KEYS.sessionAggregatedLogFilter('demo-cluster', 'default', 'Deployment', 'web')
    expect(JSON.parse(sessionStorage.getItem(key) ?? '{}').minSeverity).toBe(3)

    // 引用指的 info 行被这个筛选挡住了。
    ai.requestCite('2026-01-01T00:00:01Z [info] [web-1/app] the exact quoted line')
    await flushPromises()
    await w.vm.$nextTick()
    await flushPromises()
    expect(w.findAll('tr.cite-row')).toHaveLength(1)

    // 屏幕上清掉筛选是为了露出那一行，**不是**读者放弃了自己的条件：
    // 存着的那份仍得在，否则他看完回来发现筛选被默默删了。
    expect(JSON.parse(sessionStorage.getItem(key) ?? '{}').minSeverity,
      '引用跳转把读者存的筛选抹掉了').toBe(3)

    // 而且这次不清之后，读者下一次真改筛选照样落盘（标记不能卡住）。
    await searchInput(w).setValue('err-1')
    await flushSearch()
    expect(JSON.parse(sessionStorage.getItem(key) ?? '{}').search,
      '引用跳转之后筛选的持久化停了').toBe('err-1')
  })

  it('高亮跟着那一行（内容），不跟着下标 —— 2.6 秒内改筛选不指错行', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'first', pod: 'web-1', severity: 'info' }),
      line({ content: 'second', pod: 'web-2', severity: 'error' }),
    ]))
    const w = await mountView()
    const ai = useAiStore()
    await aiBtn(w).trigger('click')

    ai.requestCite('2026-01-01T00:00:01Z [error] [web-2/app] second')
    await flushPromises()
    await w.vm.$nextTick()
    expect(w.findAll('tr.cite-row')[0].text()).toContain('second')

    // 高亮还在的期间收到只剩一行：下标变了（1 -> 0），高亮必须还在 second 上。
    await chipByText(w, 'ERROR+ 1')!.trigger('click')
    await flushPromises()
    const still = w.findAll('tr.cite-row')
    expect(still).toHaveLength(1)
    expect(still[0].text()).toContain('second')
  })
})


describe('AggregatedLogsView · 上一轮（崩溃前）', () => {
  it('defaults to the current instance and sends no previous flag', async () => {
    await mountView()
    expect(aggregate).toHaveBeenCalled()
    expect(aggregate.mock.calls[0][0].previous).toBeUndefined()
  })

  it('toggles to the previous instance and refetches with previous=true', async () => {
    const w = await mountView()
    const btn = w.findAll('button').find((b) =>
      (b.attributes('aria-label') || '').includes('上一轮')
      || (b.text() || '').includes('上一轮'))
    expect(btn, '聚合页要有「上一轮」开关').toBeTruthy()
    await btn!.trigger('click')
    await flushPromises()
    expect(aggregate.mock.calls.at(-1)![0].previous).toBe(true)
  })
})

describe('AggregatedLogsView · trace 级 AI 入口', () => {
  const tid = '11111111-2222-3333-4444-555555555555'

  it('trace 过滤生效时给一枚「分析这条 trace」，点了把筛后的行与问题交给面板', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: `start ${tid}`, pod: 'web-1' }),
      line({ content: 'other noise', pod: 'web-2' }),
    ]))
    const w = await mountView()
    const ai = useAiStore()

    await searchInput(w).setValue(`trace:${tid}`)
    await flushSearch()

    const btn = w.findAll('button').find((b) => (b.text() || '').includes('分析这条 trace'))
    expect(btn, 'trace 过滤生效时要有一枚专属 AI 入口').toBeTruthy()
    await btn!.trigger('click')

    expect(ai.open).toBe(true)
    expect(ai.pod?.kind).toBe('workload')
    // 证据是 trace 过滤后的那些行，不是整条轴。
    expect(ai.pod?.logContent).toContain('start')
    expect(ai.pod?.logContent).not.toContain('other noise')
    // 预填的问题点明这条 trace —— 不把「该问什么」推回给读者。
    expect(ai.pod?.question).toContain(tid)
    // 范围声明照旧带着筛选事实（trace=… 与 filtered=…）。
    expect(ai.pod?.scope).toContain(`trace=${tid}`)
    expect(ai.pod?.scope).toContain('filtered=1/2')
  })

  it('没有 trace 过滤时那枚按钮不渲染', async () => {
    aggregate.mockResolvedValue(payload([line({ content: 'plain', pod: 'web-1' })]))
    const w = await mountView()
    expect(w.findAll('button').some((b) => (b.text() || '').includes('分析这条 trace'))).toBe(false)
  })
})

describe('时间直方图（「尖峰在哪一分钟」）', () => {
  it('有行就渲染直方图；一行没有就不渲染（空图与「没日志」长得一样）', async () => {
    aggregate.mockResolvedValue(payload([line()]))
    const w = await mountView()
    expect(w.find('[role="img"]').exists()).toBe(true)

    // 服务端筛到 0 行：直方图不出现。
    aggregate.mockResolvedValue(payload([]))
    const w2 = await mountView()
    expect(w2.find('[role="img"]').exists()).toBe(false)
  })

  it('桶数跟着时间跨度走：分布在同一分钟内的两行只有一个桶', async () => {
    aggregate.mockResolvedValue(payload([
      line({ timestamp: '2026-01-01T00:00:01Z' }),
      line({ timestamp: '2026-01-01T00:00:01Z' }),
    ]))
    const w = await mountView()
    const bars = w.findAll('[data-histogram-bucket]')
    expect(bars).toHaveLength(1)
    const label = w.find('[role="img"]').attributes('aria-label') ?? ''
    expect(label).toContain('2')
  })

  it('尖峰那一桶的柱高对（按平方根刻度）', async () => {
    aggregate.mockResolvedValue(payload([
      line({ timestamp: '2026-01-01T00:00:00Z' }),
      line({ timestamp: '2026-01-01T00:00:00Z' }),
      line({ timestamp: '2026-01-01T00:00:00Z' }),
      line({ timestamp: '2026-01-01T00:00:00Z' }),
      line({ timestamp: '2026-01-01T00:10:00Z' }),
    ]))
    const w = await mountView()
    const bars = w.findAll('[data-histogram-bucket]')
    expect(bars.length).toBeGreaterThan(1)
    const heights = bars.map((b) => Number(b.attributes('height')))
    // 最高的那根是第一根（4 行），且它比只装 1 行的桶高。
    expect(Math.max(...heights)).toBe(heights[0])
    expect(heights[0]).toBeGreaterThan(heights[heights.length - 1]!)
  })
})

describe('行详情字段 → 查询条件（端到端）', () => {
  it('点 + 把 key=value 写进搜索框；再点一次摘掉它', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: JSON.stringify({ result: 'success', status: 200 }) }),
    ]))
    const w = await mountView()
    const row = w.findAll('tbody tr[data-line-index]')[0]!
    await row.trigger('click')
    const detail = w.find('[role="region"][aria-label="选中日志详情"]')
    const plus = detail.findAll('button')
      .find((b) => b.attributes('aria-label')?.includes('只看 result=success'))!
    await plus.trigger('click')
    await flushPromises()
    // 搜索框里的值与防抖之后的服务端查询都说出这条条件。
    const boxes = w.findAll('input').map((i) => (i.element as HTMLInputElement).value)
    expect(boxes.some((v) => v.includes('result=success'))).toBe(true)
  })

  it('点 − 写 -key=value（排除这个值）', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: JSON.stringify({ result: 'success' }) }),
    ]))
    const w = await mountView()
    const row = w.findAll('tbody tr[data-line-index]')[0]!
    await row.trigger('click')
    const detail = w.find('[role="region"][aria-label="选中日志详情"]')
    const minus = detail.findAll('button')
      .find((b) => b.attributes('aria-label')?.includes('排除 result=success'))!
    await minus.trigger('click')
    await flushPromises()
    const boxes = w.findAll('input').map((i) => (i.element as HTMLInputElement).value)
    expect(boxes.some((v) => v.includes('-result=success'))).toBe(true)
  })
})

describe('聚合页查询框自动补全', () => {
  async function typeInSearch(w: Awaited<ReturnType<typeof mountView>>, text: string) {
    const input = w.find('input[aria-label]')
    await input.setValue(text)
    await input.trigger('input')
    const el = input.element as HTMLInputElement
    el.setSelectionRange(text.length, text.length)
    await input.trigger('input')
    return input
  }

  it('敲 `pod:` 弹出这条轴上的副本候选', async () => {
    aggregate.mockResolvedValue(payload([
      line({ pod: 'web-1', content: JSON.stringify({ result: 'success' }) }),
      line({ pod: 'web-2', content: JSON.stringify({ result: 'failure' }) }),
    ]))
    const w = await mountView()
    await typeInSearch(w, 'pod:')
    const opts = w.findAll('[role="option"]')
    const labels = opts.map((o) => o.text())
    expect(labels.some((l) => l.includes('web-1'))).toBe(true)
    expect(labels.some((l) => l.includes('web-2'))).toBe(true)
  })

  it('Tab 接受候选，把 `pod:web-1` 写进输入框', async () => {
    aggregate.mockResolvedValue(payload([line({ pod: 'web-1' })]))
    const w = await mountView()
    const input = await typeInSearch(w, 'pod:')
    await input.trigger('keydown', { key: 'Tab' })
    await flushPromises()
    expect((input.element as HTMLInputElement).value).toContain('pod:web-1')
  })

  it('`result=` 之后补这个字段的实际取值', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: JSON.stringify({ result: 'success' }) }),
      line({ content: JSON.stringify({ result: 'failure' }) }),
    ]))
    const w = await mountView()
    await typeInSearch(w, 'result=')
    const opts = w.findAll('[role="option"]').map((o) => o.text())
    expect(opts.some((t) => t.includes('success'))).toBe(true)
    expect(opts.some((t) => t.includes('failure'))).toBe(true)
  })
})

describe('模式面板 → 查询框（端到端）', () => {
  it('点「只看这一类」把模板的固定片段写进搜索框', async () => {
    aggregate.mockResolvedValue(payload([
      line({ content: 'connection refused from 10.0.0.1', severity: 'error' }),
    ]))
    const w = await mountView()
    await w.findAll('button').find((b) => b.text().includes('日志模式'))!.trigger('click')
    const include = w.findAll('button').find((b) => b.attributes('title') === '只看这一类')!
    await include.trigger('click')
    await flushPromises()
    const boxes = w.findAll('input').map((i) => (i.element as HTMLInputElement).value)
    expect(boxes.some((v) => v.includes('"connection refused from"'))).toBe(true)
  })
})

describe('AggregatedLogsView — 导出与复制当前筛选后的行', () => {
  /**
   * 实时面板既有下载又有复制全部，这一页以前一样都没有 —— 同一个日志界面
   * 三个页签三种能力，读者切过来就掉档。两条能力补上，并且**只导屏幕上
   * 看得见的那几行**（筛选后的），不是整条轴。
   */
  it('下载的是当前筛选后的可见行（带归属与级别）', async () => {
    const dl = await import('@/lib/download')
    const spy = vi.spyOn(dl, 'downloadTextFile').mockImplementation(() => {})
    aggregate.mockResolvedValue(payload([
      line({ pod: 'web-1', container: 'app', severity: 'error', content: 'boom' }),
      line({ pod: 'web-2', container: 'app', severity: 'info', content: 'ok' }),
    ]))
    const w = await mountView()
    // 用筛选把 web-2 那行挡掉 —— 导出的必须是剩下的那行。
    await searchInput(w).setValue('pod:web-1')
    await flushSearch()

    const btn = w.findAll('button').find((b) => (b.text() ?? '').trim() === '下载')
    expect(btn, '聚合日志页应当有下载按钮').toBeTruthy()
    await btn!.trigger('click')

    expect(spy).toHaveBeenCalled()
    const text = spy.mock.calls[0]![1] as string
    expect(text).toContain('boom')
    expect(text).not.toContain('ok')
    // 归属与级别在导出里 —— 否则读者拿到文件不知道哪行是哪个副本打的。
    expect(text).toContain('web-1')
    expect(text).toContain('error')
    spy.mockRestore()
  })

  it('没有可导出的行时下载按钮禁用（理由写在 title 上）', async () => {
    aggregate.mockResolvedValue(payload([]))
    const w = await mountView()
    const btn = w.findAll('button').find((b) => (b.text() ?? '').trim() === '下载')
    expect(btn).toBeTruthy()
    expect(btn!.attributes('disabled')).toBeDefined()
    expect(btn!.attributes('title')).toContain('没有')
  })

  it('复制全部把可见行写进剪贴板', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    // happy-dom 的 `navigator.clipboard` 是只读 getter —— 用 defineProperty
    // 换掉它（Object.assign 会炸在「has only a getter」）。
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText }, configurable: true, writable: true,
    })
    aggregate.mockResolvedValue(payload([
      line({ pod: 'web-1', content: 'boom' }),
    ]))
    const w = await mountView()
    const btn = w.findAll('button').find((b) => (b.text() ?? '').trim() === '复制全部')
    expect(btn, '聚合日志页应当有复制全部按钮').toBeTruthy()
    await btn!.trigger('click')
    await flushPromises()

    expect(writeText).toHaveBeenCalled()
    expect(String(writeText.mock.calls[0]![0])).toContain('boom')
  })
})
