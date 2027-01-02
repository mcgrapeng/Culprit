<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { RefreshCw, Activity, AlertTriangle, ChevronRight, Inbox, Box } from '@lucide/vue'
import { podsApi } from '@/api/endpoints'
import { useClusterStore } from '@/stores/cluster'
import { useCachedFetch } from '@/composables/useCachedFetch'
import { usePodList } from '@/composables/usePodList'
import { useRefreshOnVisible } from '@/composables/useRefreshOnVisible'
import { useRelativeTime } from '@/composables/useRelativeTime'
import PageHeader from '@/components/common/PageHeader.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import ReasonChip from '@/components/common/ReasonChip.vue'
import ActionSubline from '@/components/common/ActionSubline.vue'
import PodStatusPill from '@/components/pod/PodStatusPill.vue'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import NumberFlow from '@number-flow/vue'
import { motion } from 'motion-v'
import { useLiftMotion } from '@/composables/useLiftMotion'
import { useChangePulse } from '@/composables/useChangePulse'
import { useClusterMetrics } from '@/composables/useMetrics'
import MetricsPanel from '@/components/common/MetricsPanel.vue'
import { cn, formatNumber } from '@/lib/utils'
import { isNoisyRestarts } from '@/lib/restart'
import { restartCountOf, verdictBuckets, podAcuityClass, podNeedsStatusChip, podVerdictRank, podVerdictTone, podCulpritOf } from '@/lib/podVerdict'
import { shortenMiddle } from '@/lib/podName'
import PhaseBar, { type PhaseSlice } from '@/components/common/PhaseBar.vue'
import RestartList from '@/components/common/RestartList.vue'
import type { DashboardOut } from '@/api/types'
import LoadingState from '@/components/common/LoadingState.vue'
import ErrorState from '@/components/common/ErrorState.vue'
import dayjs from '@/utils/dayjs'
import { useI18n } from 'vue-i18n'

const { t, locale } = useI18n()

// ponytail: 相对时间格式化之前在这个文件里另写了一份（和 Events / PodDetail
// 重复三遍）。现在统一走 useRelativeTime。
const { formatRel } = useRelativeTime()

const cluster = useClusterStore()
const stats = ref<DashboardOut | null>(null)
// The cluster/namespace the snapshot on screen belongs to.
const statsTarget = ref<string>('')
const loading = ref(true)
const error = ref<string | null>(null)
// ponytail: 刷新失败单独一个错误位，不复用 error。
//
// error 绑在 <ErrorState> 上，而 ErrorState 会把整个仪表盘换成一张错误页。
// 之前后台轮询失败时，useCachedFetch 把异常写进 error，页面于是从「287 个
// Pod」变成「加载失败」—— 一句代码注释承诺的「保留上一次成功读到的那一版」
// 一次也没兑现。夜里 apiserver 抖一下，整块屏幕就没了。
//
// 现在：error 只管「第一次就没数据」，refreshError 管「有数据但刷新失败」。
const refreshError = ref<string | null>(null)
// ponytail: 「一屏数据都没有」的消息另有一个位置。
//
// `error` 是 useCachedFetch 的（opts.error）：它在每次 load 开头清空自己，
// 后台静默轮询也算一次 —— 所以写进去的消息一分钟后就自己没了，
// 而 stats 已经被集群切换清空，模板三个分支一个都不匹配，页面就成了一片空白。
// 这个 ref 不归那个组合式函数管。
const loadError = ref<string | null>(null)
const refreshing = ref(false)
const lastRefreshed = ref<Date | null>(null)

// ponytail: 仪表盘自己会刷新。
//
// 之前这一页只有三种刷新：进页面、切集群/命名空间、手点「刷新」。开着的
// 页面可以一整天不动 —— 而右上角写着「更新于 几秒前」。那不是刷新，是
// 一句没人维护的谎。
//
// 60 秒一轮，和侧边栏徽标的轮询同频。后端对 dashboard 快照有 5 秒 TTL，
// 所以每分钟只有一次真的打 apiserver（4 个 list 调用），不至于把集群
// 压出褶子；60 秒也够短 —— on-call 的人不会盯着一个一分钟前的数字
// 找罪魁。
const AUTO_REFRESH_MS = 60_000
let autoTimer: ReturnType<typeof setInterval> | null = null

/**
 * 静默刷新：不转刷新按钮，不弹错误。
 *
 * 失败的时候不更新 lastRefreshed —— 「更新于 3 分钟前」本身就是那个
 * 失败的事实，比一个一闪而过的红条诚实。屏幕上的数字是上一次成功读到
 * 的那一版，时间戳告诉读者它有多旧。
 *
 * 静默还意味着不写 error：这个页面的 error 绑着 <ErrorState>，而
 * ErrorState 会把整块仪表盘换成错误页。后台轮询失败一次就丢一屏数据，
 * 是这个产品最不能犯的错。
 */
async function autoRefresh() {
  if (!cluster.activeCluster) return
  const ok = await statsFetch.refresh(true)
  if (ok) {
    lastRefreshed.value = new Date()
    refreshError.value = null
  } else {
    // 静默的是「不弹错误页」，不是「不告诉读者」。快照留着，时刻停在
    // 上一次成功刷新的那一秒。
    refreshError.value = t('dashboard.refreshFailed')
  }
}

const statsFetch = useCachedFetch<DashboardOut>({
  key: '',
  fetcher: () => podsApi.stats(cluster.activeCluster!, cluster.activeNamespace),
  data: stats as unknown as import('vue').Ref<DashboardOut | null>,
  loading,
  error,
  // axios 的原始英文（"Network Error"）不该出现在中文界面上。
  errorFallback: t('state.error'),
  ttlMs: 30_000,
})

// ── 资源用量（metrics.k8s.io）────────────────────────────────────
//
// **这是三处里唯一用图表的地方**：读者在这里要比的是**多个节点之间**
// 的用量（哪个节点最忙），一个数字加一个比例答不了「谁最忙」——
// 那要并排看。节点卡片与 Pod 详情各只显示自己的用量，摘要就够。
//
// 读不到是常态（metrics-server 常常没装），所以这一块不参与整页的
// 加载态：读不到时它自己显示「读不到」，不影响上面那些数字。
const clusterMetrics = useClusterMetrics(
  computed(() => cluster.activeCluster),
  computed(() => cluster.activeNamespace),
)

/**
 * 各节点的用量行（给对比图用）。读不到的节点是 null，**不是** 0。
 *
 * **读不到的节点也要在图上占一格**（值是 null，类目名后面带「读不到」的
 * 标记）—— 把它过滤掉的话，图会显得「这个集群就这几个节点」，而读者
 * 不知道还有一个节点的数据没进来。
 */
const nodeUsageRows = computed(() => {
  const snap = clusterMetrics.data.value
  if (!snap || !snap.readable) return []
  return snap.nodes.map((n) => ({
    label: n.node_name,
    cpu: n.readable ? n.usage.cpu_cores ?? null : null,
    cpuLimit: n.readable ? n.usage.cpu_limit_cores ?? null : null,
    memory: n.readable ? n.usage.memory_bytes ?? null : null,
    memoryLimit: n.readable ? n.usage.memory_limit_bytes ?? null : null,
  }))
})

/** 「几个节点上报」—— 图能回答而装饰柱形答不了的问题。 */
const usageAriaLabel = computed(() => {
  const s = clusterMetrics.data.value?.summary
  if (!s || s.nodes_reporting === null || s.nodes_total === null) {
    return t('metrics.chartLabelUnknown')
  }
  return t('metrics.nodesReporting', {
    reporting: s.nodes_reporting,
    total: s.nodes_total,
  })
})

/**
 * 行动行的判定汇总。**必须**从 Pod 列表算，不从 stats 算。
 *
 * 板子回答「先看谁」，列表回答「谁需要看」—— 两个答案必须出自同一个
 * 函数，否则同一个 Pod 在两处意见不一。之前行动行用的是
 * `phaseCounts.failed`（裸 phase）加 `isNoisyRestarts`（只有重启轴），于是
 * 一个 ImagePullBackOff、重启不到 10 次的 Pod 哪一行都上不了，而列表把它
 * 染红、算进「只看待处理」。
 *
 * 代价是一次 `/pods`：gzip 后 21KB（310 个 Pod，实测），而 `usePodList`
 * 自带 30 秒 localStorage 缓存、与 Pods 页共享同一个键，所以首屏一次、
 * 切页不重付。把计数搬到后端则会复制一份判定策略，那才是真的贵。
 */
const podSearch = ref('')
const podList = usePodList({
  cluster: computed(() => cluster.activeCluster),
  namespace: computed(() => cluster.activeNamespace),
  search: podSearch,
})
const verdict = computed(() => verdictBuckets(podList.data.value.items))

/**
 * 「现在在跑」—— 健康态下这一屏真正读的东西。
 *
 * 分诊板回答「先看谁」；答案是「没有人」的时候，读者接下来要的是「那现在
 * 什么在跑」。以前这一屏的回答是两个安静盒子加一整屏黑 —— 2026-12-12
 * 用户看了截图说「首页信息很空 很丑」。空态本身没错，错的是空态之外什么
 * 都没有。
 *
 * 零新增请求：这份清单就是 `podList`（行动行的判定已经取过的那份 /pods，
 * 与 Pods 页共享 30 秒缓存），只是排个序截前 8。行语言和 Pod 列表同一套
 * （The Verdict Cell Rule）：一枚判定格子 + 名字（shortenMiddle 保尾，
 * 名字是读者拿去敲 kubectl 的字面量）+ 状态胶囊只在有话可说时出 + 重启
 * 数等宽数字。
 */
const runningPods = computed(() => {
  const list = [...podList.data.value.items]
  list.sort((a, b) =>
    podVerdictRank(b) - podVerdictRank(a) ||
    restartCountOf(b) - restartCountOf(a) ||
    a.name.localeCompare(b.name),
  )
  return list.slice(0, 8)
})
const runningTotal = computed(() => podList.data.value.items.length)
/** 加载中不报「没有 Pod」—— 读不到 ≠ 没有。 */
const runningQuiet = computed(() => !podList.loading.value && runningPods.value.length === 0)

/**
 * 屏幕上那份快照是不是正在被换成另一个范围。
 *
 * 换**集群**必须清空快照：集群 A 的数字挂在集群 B 的名字下是一句假话，
 * 而且切换本身就是在说「我要看另一个集群」。
 *
 * 换**命名空间**不清空：同集群内换命名空间，读者要看的是「这个范围里还有
 * 什么」，而旧快照和那个问题的答案往往相关（他刚才看到 3 个 Pod 在重启，
 * 现在想知道换个 namespace 情况如何）。清空它会让整屏瞬间变成空白 ——
 * 而 `usePodList` 刻意不这么做（「Do NOT empty `data` here」，同一个论证）。
 * 所以这里保留快照，用这个 ref 把它标成「正在换成 X」。
 *
 * 非 null 时界面上那份快照**不属于**当前顶栏选中的范围，必须说出来 ——
 * 否则读者会把上一个 namespace 的数字当成现在这个的。
 *
 * 存的是**旧**范围的 namespace（提示要说的是「下面仍是 X 的数据」），不是新
 * 目标 —— 写反了提示就指向了读者刚切过去的那个范围。
 */
const staleScope = ref<string | null>(null)

// ponytail: load() now ACTUALLY USES useCachedFetch. Cache hit → 0 network,
// miss → fetch + cache. silent=true → bypass cache (user wants fresh).
async function load(silent = false) {
  if (!cluster.activeCluster) {
    // 零集群：落定标志，否则 loading 永远为真 —— 读者盯着一个永不结束的
    // 转圈（模板里没有 stats 就只剩 LoadingState）。空态分支说出原因
    // （04-P2-3）。
    loading.value = false
    return
  }
  // Rekey here, not at setup: a `computed(...).value` captured at store setup
  // freezes at 'none' and serves one cluster's dashboard for every other one.
  // 命名空间也进键：快照是按命名空间的，键里没有它就会串。
  const target = `dashboard:${cluster.activeCluster}:${cluster.activeNamespace || '_all'}`
  statsFetch.rekey(target)
  error.value = null
  refreshError.value = null
  const targetChanged = target !== statsTarget.value
  // `statsTarget` 是 `dashboard:<cluster>:<ns>`，所以要按段比 —— 集群名在
  // **第二段**。写成 `startsWith(cluster + ':')` 会恒为 false（开头是
  // 'dashboard:'），于是每次切换都被当成换集群，而换集群的分支会清空快照：
  // 换命名空间时整屏空白又回来了。
  const prevCluster = statsTarget.value.split(':')[1] ?? ''
  const clusterChanged = statsTarget.value !== '' && prevCluster !== cluster.activeCluster
  if (targetChanged) {
    // 只在换集群时清空（见 staleScope 的注释）。换命名空间保留快照。
    if (clusterChanged) {
      stats.value = null
      lastRefreshed.value = null
      staleScope.value = null
    } else if (stats.value !== null) {
      // 屏幕上真有快照才需要标 —— 没快照时界面已经是 loading / 错误页。
      // 记下旧范围的 namespace：`statsTarget` 还是旧的（下面才覆盖）。
      const oldNs = statsTarget.value.split(':')[2] ?? '_all'
      staleScope.value = oldNs === '_all' ? t('namespace.all') : oldNs
    }
    statsTarget.value = target
  }
  if (silent) {
    refreshing.value = true
    try {
      // silent: a failed refresh keeps the snapshot on screen. Only the
      // staleness of `lastRefreshed` says anything went wrong.
      const ok = await statsFetch.refresh(true)
      if (ok) {
        lastRefreshed.value = new Date()
        loadError.value = null
        staleScope.value = null
      } else if (stats.value === null) {
        // No snapshot on screen: this has to be the error page. `refreshError`
        // is rendered only inside the `stats` branch, so a failure without a
        // snapshot must not go there (blank page).
        //
        // `stats === null` rather than the targetChanged flag: that flag is
        // one-shot, and switching a cluster fires TWO loads (the cluster
        // watcher and the namespace one), so the first of them already
        // consumed it.
        loadError.value = t('state.error')
      } else {
        refreshError.value = t('dashboard.refreshFailed')
      }
    } finally {
      refreshing.value = false
    }
  } else {
    loading.value = true
    try {
      const v = await statsFetch.loadOrHydrate()
      // A failed first load returns null: the composable has already put
      // the reason in `error`, and the page shows the error state.
      if (v) {
        stats.value = v
        // 时刻用数据自己的：loadOrHydrate 可能命中一份几分钟前的缓存，
        // 盖 new Date() 就是把「旧的」说成「刚拉的」（04-P2-1）。
        // 真拉取时 loadedAt 就是此刻，两种情况同一行。
        lastRefreshed.value = new Date(statsFetch.loadedAt.value)
        loadError.value = null
        staleScope.value = null
      }
    } finally {
      loading.value = false
    }
  }
}

onMounted(() => {
  load()
  autoTimer = setInterval(autoRefresh, AUTO_REFRESH_MS)
})
onUnmounted(() => {
  if (autoTimer) clearInterval(autoTimer)
})

// 切回标签页时补刷。后台标签页的定时器会被浏览器节流到 1 分钟甚至更久，
// 切走 20 分钟回来时右上角写的仍是那个旧的绝对时刻 —— 而它是这一屏唯一的
// 新鲜度信号。`autoRefresh` 是静默的：失败时快照留在屏幕上，只把「更新于」
// 停在最后一次成功的那一秒。
useRefreshOnVisible({ refresh: autoRefresh })
watch(() => cluster.activeCluster, () => load())
watch(() => cluster.activeNamespace, () => load(true))

const phaseCounts = computed(() => {
  const s = stats.value
  if (!s) return { running: 0, pending: 0, failed: 0, succeeded: 0 }
  return {
    running: s.running, pending: s.pending, failed: s.failed, succeeded: s.succeeded
  }
})

// ponytail: 阶段分布。DashboardOut 一直带着 running/pending/failed/succeeded，
// 但之前只有 failed 被读到 —— 258 个 running 和 17 个 pending 从来没显示过，
// 一个 287 Pod 的集群在界面上就是四个平级数字。
const phaseSlices = computed<PhaseSlice[]>(() => {
  const c = phaseCounts.value
  return [
    { key: 'running', label: t('phase.Running'), value: c.running, color: 'hsl(var(--success))' },
    // ponytail: 琥珀色只留给「需要处理」。Pending 是「在等调度」，集群的正常
    // 状态 —— 把它染成琥珀等于把「没出故障」说成「需要注意」。
    //
    // 颜色也从「文本色」改成「表面色」：之前用 --muted-foreground（#52525B），
    // 那是给字用的深灰，铺在 12px 高的条上是一块接近黑的实心板，比 258 个
    // Running 的绿块还重。17 个待调度的 Pod 是集群的正常状态，不该是全条
    // 第二抢眼的东西。Pending 和 Succeeded 走两级表面灰，条上只留绿和红
    // 两个有含义的颜色。
    // 三个灰必须两两不同：Succeeded 之前用了 --muted，而 PhaseBar 的底槽
    // 就是 bg-muted —— 那一段画出来和底槽一个颜色，等于没画，而
    // aria-label 里还报着「Succeeded 12」。
    { key: 'pending', label: t('phase.Pending'), value: c.pending, color: 'hsl(var(--muted-foreground) / 0.35)' },
    { key: 'failed', label: t('phase.Failed'), value: c.failed, color: 'hsl(var(--error))' },
    // Succeeded 比 Pending 更淡一级：两级灰在同一根条上要分得开。
    // 实测暗色（主主题）：底槽 rgb(39,39,42)、--border rgb(49,49,53) ——
    // 只差 10/255，等于没画。换成 --muted-foreground 的 18%：两级灰与底槽
    // 在两个主题下都是等距三级（暗 39 / 61 / 82，亮 244 / 215 / 187）。
    { key: 'succeeded', label: t('phase.Succeeded'), value: c.succeeded, color: 'hsl(var(--muted-foreground) / 0.18)' },
  ]
})

/**
 * The phases that actually have pods in them — the legend's job.
 *
 * Zero-valued phases used to take a slot each, and "失败 Failed 0" came
 * with a red dot: the only red on the first screen, marking nothing.
 * Red means failed in this product; the failure count is already in the
 * subtitle, and that is where a zero belongs.
 */
const nonZeroPhases = computed(() => phaseSlices.value.filter((s) => s.value > 0))

// ponytail: noisyRestarts hoisted out of template. Previous version ran
// `stats.restart_top.filter(p => p.restarts > 5).slice(0, 5)` twice per render
// (once for v-if, once for v-for) — now computed once.
//
// 阈值从 `> 5` 换成 isNoisyRestarts（>= 10），跟 hero 用的那一个对齐。
// 之前这张卡的标题写着「频繁重启」，里面却躺着 6 次、7 次、9 次重启的
// Pod，而同一屏的 hero 说「2 个 Pod 频繁重启」—— 同一个词，两个门槛。
// 接到真实集群上一看更明显：重启次数是 157 / 12 / 9 / 9 / 9，卡片列了
// 5 个，hero 说 2 个。
const noisyRestarts = computed(() => {
  const all = stats.value?.restart_top ?? []
  return all.filter(p => isNoisyRestarts(p.restarts)).slice(0, 5)
})

type ActionLink =
  | { name: 'pods'; query?: Record<string, string> }
  | { name: 'events'; query?: Record<string, string> }
  | { name: 'nodes'; query?: Record<string, string> }

/**
 * 这个桶里最该看的那个对象 —— 副行要点名它。
 *
 * 选法在 `lib/podVerdict.ts` 的 `podCulpritOf`（判定相关的唯一入口）。
 * 这里只把它包成副行要用的形状：**只有名字**。
 *
 * **为什么副行要点名。** 行动行给的是「有多少」，不是「是谁」：主位那个
 * 284 是单个 Pod 的重启次数，可没有任何地方说这是谁的，读者第一眼会读
 * 成「284 个 Pod」。而这一屏的定位是「先看谁」——给了量却省了身份，等于把
 * 这个问题又推回给读者。真正的答案在同一页往下 300px 的「现在在跑」清单
 * 第一行。
 *
 * **为什么只有名字。** 次数留在主位（那个数字就是它的次数，同一个桶的最
 * 高值），副行再说一遍就是同一页出现两次 284。命名空间不显示 —— 标题已经
 * 说了是几个 Pod，名字是最强的那个标识。
 */
function culpritOf(pods: Parameters<typeof podCulpritOf>[0]): { name: string } | undefined {
  const c = podCulpritOf(pods)
  if (!c?.name) return undefined
  return { name: c.name }
}

const actionItems = computed<Array<{
  severity: 'critical' | 'warning'
  label: string
  detail: string
  link: ActionLink
  /** The number that earns the hero slot on the first screen. */
  metric: { value: string; unit: string; raw: number }
  /**
   * 这个桶里最该看的那个对象 —— 副行要点名它。
   *
   * 之前副行只说「点了会看到什么」（“Pods 页已自动过滤「坏了」”、“按重启
   * 次数倒序，罪魁在前”），于是行动行给的是「有多少」而不是「是谁」：主位
   * 那个 284 是单个 Pod 的重启次数，可没有任何地方说这是谁的，读者第一眼
   * 会读成「284 个 Pod」。而这一屏的定位是「先看谁”—— 给了量却省了身份，
   * 等于把这个问题又推回给读者。
   *
   * 真正的答案在同一页往下 300px 的「现在在跑」清单第一行。
   */
  culprit?: { name: string }
}>>(() => {
  const items: Array<{
    severity: 'critical' | 'warning'; label: string; detail: string; link: ActionLink
    metric: { value: string; unit: string; raw: number }
    culprit?: { name: string }
  }> = []

  // ponytail: 这一行数的是**判定桶**，不是 phase。
  //
  // 原来是 `phaseCounts.failed`，而那是一个字段计数穿上了判定的颜色。真正
  // 坏掉的 Pod 往往 phase 还是 Running（CrashLoopBackOff），或者从没跑到
  // Failed（ImagePullBackOff）—— 按 phase 数就数不到它们，而列表看得见。
  // phase 计数只留在「阶段分布」那根条里，那里明确标注它说的是 phase。
  //
  // 链接是 ?status=error（判定桶），不是 ?status=Failed（phase）。后者的兼容
  // 路径仍留在 lib/podVerdict.ts 里 —— 旧书签不该断。
  const broken = verdict.value.error.length
  if (broken > 0) {
    items.push({
      severity: 'critical',
      label: t('dashboard.actionBrokenPods', { count: broken }),
      detail: t('dashboard.actionBrokenPodsDetail'),
      link: { name: 'pods', query: { status: 'error' } },
      metric: {
        value: formatNumber(broken),
        unit: t('dashboard.unitBrokenPods'),
        raw: broken,
      },
      // 点名最该看的那个。坏掉的 Pod 里可能是好几个不同原因，而「3 个
      // Pod 坏了」这句话不说是哪个 —— 读者得点进列表才知道要看谁。
      culprit: culpritOf(verdict.value.error),
    })
  }

  if (stats.value?.nodes_ready != null && (stats.value.nodes_total ?? 0) > 0) {
    const notReady = stats.value.nodes_total! - stats.value.nodes_ready
    if (notReady > 0) {
      items.push({
        severity: 'critical',
        label: t('dashboard.actionNodesNotReady', { count: notReady }),
        detail: t('dashboard.actionNodesNotReadyDetail', {
          ready: stats.value.nodes_ready,
          total: stats.value.nodes_total,
        }),
        link: { name: 'nodes' },
        metric: { value: formatNumber(notReady), unit: t('dashboard.unitNotReadyNodes'), raw: notReady },
      })
    }
  }

  // ponytail: 这一行是**整个 warning 判定桶**，不只是重启多的那几个。
  //
  // 原来只数 `isNoisyRestarts`（>= 10），于是「在跑但没就绪」（就绪探针
  // 挂了 62 天那种）重启次数安静，它哪一行行动行都上不了 —— 而列表把它
  // 标成「需要人看一眼」。同一个问题，两个答案。
  //
  // 频繁重启排在告警事件前面。两者严重级别相同（都是 warning），排序是
  // 稳定的，所以谁先入队谁排前面。「N 个 Pod 需要人看一眼（最高 284 次）」
  // 点名了要看的对象，「N 个 Warning 事件」只是一个计数 —— 而告警计数里
  // 往往就是同一个崩溃循环，换个单位说了一遍。
  const attention = verdict.value.warning
  if (attention.length > 0) {
    const worst = Math.max(...attention.map(p => restartCountOf(p)))
    // 这一行数的是**整个 warning 判定桶**（容器没就绪 或 重启多）。
    // 主位数字与链接方向必须跟着真正说了话的那条轴走：worst === 0 时
    // 桶里全是「在跑但没就绪」，显示「0 次重启 · 最高」+ 按重启倒序
    // 是一句关于这组 Pod 的假话（05-P2-1：就绪探针挂了 62 天、重启 0 次）。
    const readinessAxis = worst === 0
    const notReadyContainers = readinessAxis
      ? attention.reduce(
          (n, p) => n + (p.containers ?? []).filter(c => !c.ready).length, 0)
      : 0
    items.push({
      severity: 'warning',
      label: t('dashboard.actionNeedsAttention', { count: attention.length }),
      detail: readinessAxis ? t('dashboard.actionNeedsAttentionReadyDetail') : '',
      link: readinessAxis
        ? { name: 'pods', query: { attention: '1', sort: 'containers', dir: 'asc' } }
        : { name: 'pods', query: { attention: '1', sort: 'restarts', dir: 'desc' } },
      // 重启轴主位是单个 Pod 的最高重启次数（单位标「最高」）；就绪轴
      // 主位是未就绪容器总数，单位说清是什么计数。
      metric: readinessAxis
        ? {
            value: formatNumber(notReadyContainers),
            unit: t('dashboard.unitNotReadyContainers'),
            raw: notReadyContainers,
          }
        : { value: formatNumber(worst), unit: t('dashboard.unitRestarts'), raw: worst },
      culprit: culpritOf(attention),
    })
  }

  if (stats.value?.warning_events && stats.value.warning_events > 0) {
    // ponytail: 「有几条告警」和「这条告警吵了多少次」是两个数。
    //
    // 真实集群上只有 1 条 Warning（FailedToRetrieveImagePullSecret），
    // 从 9 月 8 日起已经重复了 49,002 次。仪表盘只写「1 个 Warning
    // 事件」，读者读到的是「发生过一次」—— 那个 1 回答的是「几件事
    // 不对」，不是「多吵」。一个六周没停过的告警写着「1」，读起来
    // 像已经翻篇了。
    //
    // 两个数一起给：主位是「几件事」（1），副位是「多吵」（49,002）。
    // 没有重复次数（count = 1）的时候就不加这半句。
    const repeats = Math.max(0, ...(stats.value.recent_warns ?? []).map(w => w.count ?? 1))
    items.push({
      severity: 'warning',
      label: t('dashboard.actionWarningEvents', { count: stats.value.warning_events }),
      detail: repeats > 1
        ? t('dashboard.actionWarningEventsRepeated', { count: formatNumber(repeats) })
        : t('dashboard.actionWarningEventsDetail'),
      link: { name: 'events', query: { type: 'Warning' } },
      metric: {
        value: formatNumber(stats.value.warning_events),
        unit: t('dashboard.unitWarningEvents'),
        raw: stats.value.warning_events,
      },
    })
  }

  return items.sort((a, b) => {
    if (a.severity !== b.severity) return a.severity === 'critical' ? -1 : 1
    return 0
  })
})

// ponytail: 首屏主位是「最该管的一件事」，不是一个永远不会变红的健康分。
// 重启 21,320 次的 Pod phase 仍然是 Running，健康分照旧是 94% —— 一个说不了
// 「坏」的数字会持续把注意力从故障上拿走。所以健康分降级成阶段条下面一行
// 事实说明，判定句（「一切正常」这类）整段删掉。
//
// 主位放的是这一项的数字，配短语太浪费 —— 「3 个 Pod 频繁
// 重启」七个中文字在手机上折两行，把整屏往下推。
const heroAction = computed(() => actionItems.value[0] ?? null)

const heroTitle = computed(() => heroAction.value?.label ?? t('dashboard.heroAllClear'))
const heroDetail = computed(() => heroAction.value?.detail ?? t('dashboard.heroAllClearHint'))
const heroMetric = computed(() => heroAction.value?.metric ?? null)
const heroTone = computed(() => {
  if (!heroAction.value) return 'text-success'
  return heroAction.value.severity === 'critical' ? 'text-error' : 'text-warning'
})
const heroPulse = useChangePulse(() => heroMetric.value?.raw ?? null)
const { hover: liftHover, transition: liftTransition } = useLiftMotion()

// 值变化由 NumberFlow 原地滚动数字（内部尊重 prefers-reduced-motion），
// 不再换元素重放进场动画。第一次渲染同样不播；后续刷新值变化时 wrapper
// 的 number-pulse 再给一个短促的放大 + 高亮，让 308 这样的主位数字不会
// 悄悄换掉。

// ponytail: 主位讲第一件事，下面这张卡讲剩下的。以前两张卡讲的是同一句
// 话（actionItems[0]），中间只隔 60px —— 看的人会当成渲染 bug。
const restItems = computed(() => actionItems.value.slice(1))

const compactStats = computed(() => {
  const s = stats.value
  if (!s) return ''
  // 节点读不到时说「不可读」，不显示 0/null：那是关于集群的假事实。
  const nodes =
    s.nodes_ready === null || s.nodes_ready === undefined ||
    s.nodes_total === null || s.nodes_total === undefined
      ? t('dashboard.nodesUnreadable')
      : t('dashboard.nodesReadyCount', { ready: s.nodes_ready, total: s.nodes_total })
  return t('dashboard.compactStats', {
    total: formatNumber(s.total_pods),
    nodes,
  })
})

const eventsUnreadable = computed(() => stats.value?.recent_warns === null)

const recentActivity = computed(() => {
  // 同一件事发生在多个对象上只占一行（与 EventsView 的折叠键一致）。
  // 真实集群里一条 FindingPod 会在 8 个 backup 上来一遍；逐条列出同一句话
  // 8 遍，把另外的告警挤出这张卡。
  const groups = new Map<string, {
    lastSeen: string
    label: string
    names: string[]
  }>()
  for (const ev of stats.value?.recent_warns ?? []) {
    if (!ev.last_seen) continue
    const key = [ev.type, ev.reason, ev.namespace, ev.involved_kind, ev.message].join('\u0000')
    const name = `${ev.namespace}/${ev.involved_name}`
    const g = groups.get(key)
    if (g) {
      g.names.push(name)
      if (ev.last_seen > g.lastSeen) g.lastSeen = ev.last_seen
    } else {
      groups.set(key, { lastSeen: ev.last_seen, label: ev.reason, names: [name] })
    }
  }
  return [...groups.values()].slice(0, 8).map((g) => ({
    time: formatRel(g.lastSeen),
    icon: 'warn',
    label: g.label,
    pod: g.names.length > 1 ? `${g.names[0]} +${g.names.length - 1}` : g.names[0],
    detail: g.names.join('\n'),
  }))
})
</script>

<template>
  <LoadingState v-if="!stats && loading" />
  <!-- ponytail: 只有「一屏数据都没有」才整页换成错误页。有数据的时候，
       刷新失败只更新 refreshError，快照留在屏幕上。 -->
  <ErrorState v-else-if="(error || loadError) && !stats" :message="error || loadError || ''" @retry="load" />
  <div v-else-if="stats">

    <PageHeader :title="t('route.dashboard')" :subtitle="compactStats">
      <template #actions>
        <!--
          ponytail: 可见的是绝对时刻，相对时间做 title。
          相对时间是一句关于「现在」的话，读者要信浏览器的时钟；绝对时刻
          是一个能复述的事实 —— 凌晨三点跟人确认「你看到的是哪一版」的时候，
          要的是后者。上一轮审计的建议就是这个方向，之前实现反了。
        -->
        <span
          class="text-xs text-muted-foreground tabular-nums hidden sm:inline"
          :title="lastRefreshed ? t('dashboard.updatedTitle', {
            stamp: dayjs(lastRefreshed).format('YYYY-MM-DD HH:mm:ss'),
            rel: formatRel(lastRefreshed.toISOString()),
          }) : undefined"
        >
          {{ lastRefreshed ? t('dashboard.updatedAt', { time: dayjs(lastRefreshed).format('HH:mm:ss') }) : '' }}
        </span>
        <!-- ponytail: 刷新失败是一条小字，不是整页错误。快照还在屏幕上，
             「更新于 3 分钟前」已经说明它有多旧。 -->
        <span v-if="refreshError" class="text-xs text-warning" role="status">
          {{ refreshError }}
        </span>
        <Button variant="outline" size="sm" :loading="refreshing" @click="load(true)" :aria-label="t('dashboard.refresh')">
          <template #icon>
            <RefreshCw :size="14" :stroke-width="1.75" />
          </template>
          {{ t('dashboard.refresh') }}
        </Button>
      </template>
    </PageHeader>

    <!--
      ponytail: 换命名空间时旧快照留在屏上（见 staleScope），而它不属于顶栏
      选中的范围了。必须说清「下面这些数字属于哪个范围」，否则读者会把上一
      个 namespace 的数当成刚切过去的那个 —— 和「把权限问题说成 0 个 Pod」
      是同一类错误：界面上有一个真数字，但它说的不是读者以为的那件事。
    -->
    <div
      v-if="staleScope"
      class="mb-3 flex items-center gap-2 rounded-md border border-warning-border bg-warning-bg px-3 py-2 text-xs text-warning"
      role="status"
      aria-live="polite"
    >
      <RefreshCw :size="13" :stroke-width="1.75" class="shrink-0 animate-spin" aria-hidden="true" />
      <span>{{ t('dashboard.switchingScope', { scope: staleScope }) }}</span>
    </div>

    <!--
      分诊板：这一屏只回答「先看谁」。

      原来是两张卡：一张 48px 大数字的 hero（左边数字、右边阶段条，中间空
      一大片），一张行动项卡。分诊板把它们合成一块板 —— 下一个动作在最上面，
      唯一的光标 + 被灯照亮的那一行；其余行动项按严重度排在下面；阶段分布
      收成板底的一条。密度上去了，焦点更准。

      分诊板是数据表面，按 Glass Boundary Rule 用不透明 `bg-card` 承载：
      玻璃/环境光只做控件层与状态板，不垫在「先看谁」的数字下面；也避免
      live 玻璃的 WebGL 首屏长时间阻塞（实测无 GPU 下 3–4s 长任务）。
    -->
    <motion.section
      :while-hover="liftHover"
      :transition="liftTransition"
      class="relative mb-4 rounded-card overflow-hidden"
      :class="staleScope && 'stale-dim'"
    >
      <div class="relative z-10 rounded-card border border-border bg-card text-card-foreground">
      <div v-if="heroAction" class="relative flex items-stretch border-b border-border lamp-row">
        <router-link
          :to="heroAction.link"
          class="relative flex flex-1 min-w-0 items-center gap-3 px-4 py-4 transition-colors ease-app dur-fast hover:bg-state-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring after:absolute after:inset-0 after:content-[''] max-sm:flex-wrap"
        >
          <!--
            窄屏两行，不是挤成一团。

            390 上判定句原来被挤成三行折行、支撑句截成「Sorted b…」，而
            284 + 次重启 + 去看看 + 问 AI 占着同一行 —— 这一行的职责是说
            *是什么*，被切掉的恰恰是那个数字的含义。

            所以 sm 以下：第一行是判定句（身份那行），第二行是数字 + 单位 +
            动作。灯边和严重度格子留在第一行。判定句不截断（sm:truncate），
            宁可换行也不少字。
          -->
          <div class="flex flex-1 min-w-0 items-center gap-2">
            <span class="next-cursor" aria-hidden="true" />
            <span
              class="acuity-cell shrink-0"
              :class="heroAction.severity === 'critical' ? 'bg-error' : 'bg-warning'"
              aria-hidden="true"
            />
            <div class="flex-1 min-w-0">
              <div class="text-base font-semibold text-foreground">{{ heroTitle }}</div>
              <ActionSubline
                :culprit="heroAction?.culprit"
                :detail="heroDetail"
                class="sm:truncate"
              />
            </div>
          </div>
          <div class="flex items-center gap-2 shrink-0 max-sm:basis-full max-sm:pl-6">
            <span
              v-if="heroMetric"
              class="relative inline-flex items-baseline shrink-0"
              :class="heroPulse && 'number-pulse'"
            >
              <span class="sr-only">{{ heroMetric.value }}</span>
              <NumberFlow
                aria-hidden="true"
                :value="heroMetric.raw"
                :locales="locale"
                :format="{ maximumFractionDigits: 0 }"
                class="font-mono tabular-nums text-2xl md:text-3xl font-bold tracking-tight"
                :class="heroTone"
              />
            </span>
            <span v-if="heroMetric" class="text-xs text-muted-foreground shrink-0">{{ heroMetric.unit }}</span>
            <span class="inline-flex items-center gap-1 text-xs font-medium text-foreground shrink-0">
              {{ t('dashboard.heroOpen') }}
              <ChevronRight :size="14" :stroke-width="2" aria-hidden="true" />
            </span>
          </div>
        </router-link>
      </div>
      <div v-else class="px-4 py-3 border-b border-border">
        <div class="text-base font-semibold" :class="heroTone">{{ heroTitle }}</div>
        <p class="text-xs text-muted-foreground mt-0.5">{{ heroDetail }}</p>
      </div>

      <router-link
        v-for="(item, i) in restItems"
        :key="i"
        :to="item.link"
        class="flex items-center gap-3 px-4 py-2 border-b border-border transition-colors ease-app dur-fast hover:bg-state-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
      >
        <span
          class="acuity-cell"
          :class="item.severity === 'critical' ? 'bg-error' : 'bg-warning'"
          aria-hidden="true"
        />
        <div class="flex-1 min-w-0">
          <div class="text-base">{{ item.label }}</div>
          <ActionSubline :culprit="item.culprit" :detail="item.detail" />
        </div>
        <span class="font-mono tabular-nums text-base font-medium shrink-0">{{ item.metric.value }}</span>
        <ChevronRight class="shrink-0 text-muted-foreground" :size="14" :stroke-width="1.75" aria-hidden="true" />
      </router-link>

      <div class="px-4 py-3 bg-muted/30">
        <div class="mb-2 text-xs text-muted-foreground tracking-wide">{{ t('dashboard.phaseDistribution') }}</div>
        <PhaseBar :slices="phaseSlices" height="12px" />
        <div class="mt-2 flex flex-wrap gap-x-5 gap-y-1.5">
          <div v-for="s in nonZeroPhases" :key="s.key" class="flex items-center gap-1.5 text-xs">
            <span class="size-2 rounded-full shrink-0" :style="{ background: s.color }" aria-hidden="true" />
            <span class="text-muted-foreground">{{ s.label }}</span>
            <span class="inline-flex items-baseline font-mono tabular-nums font-medium">
              <span class="sr-only">{{ formatNumber(s.value) }}</span>
              <NumberFlow
                aria-hidden="true"
                :value="s.value"
                :locales="locale"
                :format="{ maximumFractionDigits: 0 }"
              />
            </span>
          </div>
        </div>
      </div>
      </div>
    </motion.section>

    <!--
      「现在在跑」清单。

      健康态下分诊板的回答是「没有人」，下一个问题是「那现在什么在跑」——
      以前答完前半个屏幕就空了（两个安静盒子 + 一整屏黑）。这里把真实的
      负载清单放上来：数据就是 podList（行动行已经取过的那份 /pods），零
      新增请求。它不是被删掉的那三张数字卡的复活：数字卡是把上面已经说
      过的数字再念一遍，这里说的是每一行工作负载自己。
    -->
    <section class="mb-6" :class="staleScope && 'stale-dim'">
      <h2 class="text-base font-semibold mb-3 flex items-center gap-2">
        <Box :size="16" :stroke-width="1.75" aria-hidden="true" />
        {{ t('dashboard.nowRunning') }}
        <router-link
          v-if="runningTotal"
          to="/pods"
          class="ml-auto inline-flex items-center gap-0.5 min-h-6 px-1 -mr-1 rounded-sm text-xs font-normal text-muted-foreground transition-colors ease-app dur-fast hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          {{ t('dashboard.nowRunningAll', { count: formatNumber(runningTotal) }) }}
          <ChevronRight :size="12" :stroke-width="1.75" aria-hidden="true" />
        </router-link>
      </h2>
      <motion.div
        v-if="runningPods.length"
        :while-hover="liftHover"
        :transition="liftTransition"
        class="rounded-card"
      >
        <Card class="p-0 overflow-hidden transition-[border-color,box-shadow] duration-200 ease-app hover:border-foreground/15 hover:shadow-md">
        <CardContent class="p-0 divide-y divide-border">
          <router-link
            v-for="p in runningPods"
            :key="`${p.namespace}/${p.name}`"
            :to="{ name: 'pod-detail', params: { namespace: p.namespace, name: p.name } }"
            class="flex items-center gap-3 px-4 py-2 transition-colors ease-app dur-fast hover:bg-state-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
          >
            <!-- 判定格子：与 Pod 列表、病历条、日志行同一套四色。 -->
            <span class="acuity-cell shrink-0" :class="podAcuityClass(p)" aria-hidden="true" />
            <!-- 名字不截尾：读者要拿去敲 kubectl（shortenMiddle 两头都保）。 -->
            <span class="min-w-0 flex-1 truncate font-mono text-base text-foreground" :title="p.name">{{ shortenMiddle(p.name, 32) }}</span>
            <!-- 健康行不出声：胶囊只在有话可说时出（含 phase 不是 Running 的）。 -->
            <PodStatusPill
              v-if="podNeedsStatusChip(p)"
              :phase="p.phase"
              :tone-override="podVerdictTone(p)"
              class="shrink-0"
            />
            <span
              v-if="restartCountOf(p) > 0"
              class="shrink-0 tabular-nums text-base"
              :class="podVerdictRank(p) > 0 ? 'text-warning font-semibold' : 'text-muted-foreground'"
            >×{{ restartCountOf(p) }}</span>
            <span class="hidden shrink-0 font-mono text-xs text-muted-foreground md:inline">{{ p.node ? shortenMiddle(p.node, 24) : '—' }}</span>
            <span class="shrink-0 text-xs tabular-nums text-muted-foreground">{{ p.age ?? '—' }}</span>
          </router-link>
        </CardContent>
        </Card>
      </motion.div>
      <!-- 空态一行，不是大空盒；加载中不说「没有」。 -->
      <div v-else-if="runningQuiet" class="flex items-center gap-2 py-3 text-base text-muted-foreground">
        <Inbox :size="16" :stroke-width="1.75" aria-hidden="true" />
        {{ t('dashboard.nowRunningEmpty') }}
      </div>
    </section>

    <!--
      集群资源用量（metrics.k8s.io）。

      放在「现在在跑」之后：那一块说「哪些 Pod 在跑」，这一块说「集群现在
      被占了多少」—— 两件都是「现在」的事，挨着读顺。而 Recent Activity
      说的是「最近发生了什么」，那是另一条时间线，所以用量在它前面。

      **不占用下面那个被刻意留空的槽位**：那个槽位的理由是「首屏该回答
      『现在最该管的是什么』」—— 而用量不是「该管的事」，它是一张背景
      事实。抢那个位置会让分诊板的答案变弱。

      读不到时这块自己显示「读不到」（metrics-server 常常没装），
      **不影响上面那些数字** —— 用量读不到不是「集群有问题」。
    -->
    <section class="mb-4">
      <MetricsPanel
        :rows="nodeUsageRows"
        :unreadable-reason="clusterMetrics.unreadableReason.value"
        :error-status="clusterMetrics.errorStatus.value"
        :loading="clusterMetrics.loading.value"
        :title="t('metrics.clusterUsage')"
        :aria-label="usageAriaLabel"
      />
    </section>

    <!--
      ponytail: 两张 StatCard 整行删掉。

      「告警 25」和上面行动卡里的「25 个 Warning 事件」是同一件事，只隔了
      60px，一个在 26px 一个在 14px；「节点 3/3」和副标题里的「3/3 节点」
      也是同一件事。四个数字里有两个是重复的，剩下两个（告警、节点）在
      真实集群上又都是非信号 —— 一个集群只有 1 条告警、3 个节点全 Ready。

      数字去重之后，这一行就没有内容了。空出来的地方不补东西：首屏该
      回答「现在最该管的是什么」，多摆两张卡只会让那个答案更不响。
      节点和告警的细节分别在 Nodes 页和 Events 页。
    -->

    <!-- Section 3: Recent Activity + Top Noisy -->
    <!--
      ponytail: 两张卡各占一半，各按内容高。
      之前是 2/3 + 1/3，比例是拍的：真实集群上「最近活动」只有 1 行
      （Warning 只有一条，一直在重复触发），于是 2/3 那张卡里六成是空白，
      而 1/3 那张卡挤着 2 根条。items-start 让每张卡按自己的内容高，
      忙的集群上活动多，左边自然长一点。
    -->
    <div class="grid grid-cols-1 lg:grid-cols-2 gap-4 mb-6 items-start">
      <!-- Recent activity -->
      <motion.div :while-hover="liftHover" :transition="liftTransition" class="rounded-card">
        <Card class="p-0 transition-[border-color,box-shadow] duration-200 ease-app hover:border-foreground/15 hover:shadow-md">
        <CardContent class="p-4">
          <h2 class="text-base font-semibold mb-3 flex items-center gap-2">
            <Activity :size="16" :stroke-width="1.75" />
            {{ t('dashboard.recentActivity') }}
            <span class="text-xs text-muted-foreground ml-auto">{{ t('dashboard.recentActivityWindow') }}</span>
          </h2>
          <!-- ponytail: 空态收成一行。共享的 EmptyState 是 40px 图标 + py-16 的
               居中大块，在「没有事件」时占了整个下半屏的四成面积，说的却只是
               没有事件。真正的信号（重启次数）在右边的条形图里。 -->
          <div
            v-if="eventsUnreadable"
            class="flex items-center gap-2 py-3 text-base text-muted-foreground"
          >
            <AlertTriangle :size="16" :stroke-width="1.75" aria-hidden="true" />
            {{ t('dashboard.recentActivityUnreadable') }}
          </div>
          <div
            v-else-if="recentActivity.length === 0"
            class="flex items-center gap-2 py-3 text-base text-muted-foreground"
          >
            <Inbox :size="16" :stroke-width="1.75" aria-hidden="true" />
            {{ t('dashboard.recentActivityEmpty') }}
          </div>
          <ol v-else class="space-y-1.5" data-testid="recent-activity">
            <!--
              ponytail: 窄屏上 Pod 名换到第二行。

              390 宽时这一行放不下：FailedToRetrieveImagePullSecret 这样的
              长 reason 有 237px，加上格子 + 时间就已经顶出卡片 4px，Pod 名
              一列被挤到 0。芯片在窄屏封顶 180px（弹层和 title 里仍是全文），
              Pod 名整行落到下面，缩进 108px 对齐芯片左沿 —— 20 格子 + 12
              间距 + 64 时间 + 12 间距。sm 以上一切照旧。
            -->
            <li
              v-for="(item, i) in recentActivity"
              :key="i"
              class="flex flex-wrap items-start gap-x-3 gap-y-1 text-base py-1"
            >
              <span
                class="shrink-0 w-5 flex justify-center pt-1.5"
                aria-hidden="true"
              >
                <!-- 事件类型用格子，和事件页、Pod 详情的事件页签是同一个东西。 -->
                <span
                  class="acuity-cell"
                  :class="item.icon === 'warn' ? 'bg-warning' : 'bg-muted-foreground/40'"
                />
              </span>
              <span class="shrink-0 text-xs text-muted-foreground w-16 whitespace-nowrap tabular-nums">{{ item.time }}</span>
              <!--
                这是事件的 reason，和事件页那枚是同一个词。事件页那枚可以
                点开看解释，这枚不能——同样的外观、不同的行为，读者只能
                靠试才知道哪个能点。统一走 ReasonChip。

                同时它不能截断。Raw Term Rule：reason 是 K8s 的字段值，
                读者要能把它原样复制去敲 kubectl / 去搜。之前这里套了
                `max-w-[180px] truncate`，于 390px 上把
                `FailedToRetrieveImagePullSecret` 切成
                `FailedToRetrieveImagePull…` —— 看到的词敲不出来。

                宽度其实有的是：同一行的 pod 名在窄屏本来就是 w-full 独占
                一行（见下一行的 max-sm:pl-[108px]），芯片那行只剩图标、
                时间和芯片自己。

                极长的词在窄屏换行而不是被切：chip.ts 的 `whitespace-nowrap`
                是给「运行中 Running」这种双词徽章定的（折行后读起来像两个
                标签），而单个标识符断行仍然是同一个标识符，不产生歧义。
                一个词宁可折行，也不能少一个字符。
              -->
              <ReasonChip
                :term="item.label"
                :context="item.pod"
                size="xs"
                tone="neutral"
                class="shrink-0 max-w-full font-mono text-foreground max-sm:whitespace-normal max-sm:break-all"
              />
              <!--
                pod 名也不截断：它和 reason 一样是读者要拿去敲 kubectl 的字面量，
                而 `app-pg/pg-main-daily-202612…` 丢了尾部 —— 同一个工作负载
                滚动一次就换尾，截了尾就认不出是哪一次。

                窄屏它本来就在自己那一行（w-full + 左侧 108px 缩进对齐时间），
                所以换行不推挤任何东西；sm 以上才与芯片同行，那时让芯片先占位、
                它去截断（min-w-0 truncate 仍在，作为兑底）。
              -->
              <span class="w-full sm:w-auto sm:flex-1 min-w-0 font-mono text-xs max-sm:pl-[108px] max-sm:break-all sm:truncate" :title="item.detail">{{ item.pod }}</span>
            </li>
          </ol>
        </CardContent>
        </Card>
      </motion.div>

      <!-- Top noisy (1/3 width on lg) -->
      <motion.div :while-hover="liftHover" :transition="liftTransition" class="rounded-card">
        <Card class="p-0 transition-[border-color,box-shadow] duration-200 ease-app hover:border-foreground/15 hover:shadow-md">
        <CardContent class="p-4">
          <h2 class="text-base font-semibold mb-3 flex items-center gap-2">
            <AlertTriangle :size="16" :stroke-width="1.75" />
            {{ t('verdict.frequentRestarts') }}
          </h2>
          <!-- 空态和左边卡同一款：一行安静语。共享 EmptyState 的 py-16 大块
               在这里就是截图里那个丑盒子 —— 左卡早就改了，这卡漏了。 -->
          <div
            v-if="noisyRestarts.length === 0"
            class="flex items-center gap-2 py-3 text-base text-muted-foreground"
          >
            <Inbox :size="16" :stroke-width="1.75" aria-hidden="true" />
            {{ t('dashboard.frequentRestartsEmpty') }}
          </div>
          <RestartList v-else :items="noisyRestarts" />
        </CardContent>
        </Card>
      </motion.div>
    </div>

  </div>

  <!--
    零集群（token 登录 / Teleport 里没有可达集群）：以前这一块是整页空白 ——
    没有「没有可访问的集群」、没有下一步，读者只能猜「页面挂了」还是「还在
    加载」（04-P2-3）。「读不到」有自己的样子。
  -->
  <EmptyState
    v-else
    :title="t('dashboard.noCluster')"
    :description="t('dashboard.noClusterHint')"
  />
</template>
