<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { RefreshCw, ArrowLeft, ScrollText, Search, X, Bot, Radio, Download, Copy } from '@lucide/vue'
import PageHeader from '@/components/common/PageHeader.vue'
import LoadingState from '@/components/common/LoadingState.vue'
import ErrorState from '@/components/common/ErrorState.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import PermissionDenied from '@/components/common/PermissionDenied.vue'
import { Button } from '@/components/ui/button'
import AggregatedFilterBar from '@/components/log/AggregatedFilterBar.vue'
import AggregatedLogStage from '@/components/log/AggregatedLogStage.vue'
import LogHistogram from '@/components/log/LogHistogram.vue'
import WorkloadTargetPicker from '@/components/log/WorkloadTargetPicker.vue'
import { logsApi } from '@/api/endpoints'
import { useClusterStore } from '@/stores/cluster'
import { useCachedFetch } from '@/composables/useCachedFetch'
import { useRefreshOnVisible } from '@/composables/useRefreshOnVisible'
import { onOnline } from '@/composables/useOnline'
import { useStaleNotice } from '@/composables/useStaleNotice'
import { useAggregatedLogFilter } from '@/composables/useAggregatedLogFilter'
import { useAggregatedLogStream } from '@/composables/useAggregatedLogStream'
import { useLogCitationReveal } from '@/composables/useLogCitationReveal'
import { useLogKeyboardShortcuts } from '@/composables/useLogKeyboardShortcuts'
import { useAiStore } from '@/stores/ai'
import { buildAggregatedScope } from '@/lib/aggregatedLogScope'
import { parseLogQuery } from '@/lib/logQuery'
import { attributedEvidenceLine } from '@/domain/services/aiCitations'
import { timeRangeLabelKey } from '@/lib/timeRanges'
import { STORAGE_KEYS } from '@/storage-keys'
import { formatNumber } from '@/lib/utils'
import { buildTimeHistogram } from '@/lib/logHistogram'
import { patternQueryTokens } from '@/lib/logPatterns'
import { downloadTextFile } from '@/lib/download'
import { toast } from 'vue-sonner'
import type { AggregatedLineOut, AggregatedLogsOut } from '@/api/types'

/**
 * 工作负载聚合日志页：数据装载、筛选持久化、范围声明与 AI 入口。
 * 渲染交给 AggregatedLogStage；pod_read/unreadable/skipped/筛后行数必须同时如实声明。
 */
const cluster = useClusterStore()
const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const ai = useAiStore()

const data = ref<AggregatedLogsOut | null>(null)
const loading = ref(true)
const error = ref<string | null>(null)
const errorStatus = ref<number | null>(null)
const errorPermission = ref<string | null>(null)
const stale = useStaleNotice()

const kind = computed(() => String(route.query.kind || 'Deployment'))
const name = computed(() => String(route.query.name || ''))
const namespace = computed(() => String(route.query.namespace || cluster.activeNamespace || ''))

/**
 * 回填的时间窗（`null` = 不限）。
 *
 * **故意不进持久化的筛选状态**（同 PodDetailView 的 logSince）：它与筛选是
 * 两回事 —— 窗口是**证据的边界**（服务端每个 Pod 各自切过的哪一段日志
 * 回来了），而持久化的筛选是「这条轴上的哪些行要显示」。窗口跟着读者走，
 * 下次进页不小心带着一个 5 分钟窗口去看「没有日志」，就是一句假事实。
 */
const since = ref<string | null>(null)

/**
 * 时间窗的上界（ISO 时间戳；`null` = 读到最新）。
 *
 * 与 `since` 同一层：证据的边界，不是筛选，不进持久化。两个上/下界一起决定
 * 「服务端回填了哪一段日志」。
 */
const until = ref<string | null>(null)

/**
 * 读**上一个实例**（崩溃前那一轮）——`kubectl logs --previous`。
 *
 * 与 `since`/`until` 同一层：这是**证据的边界**，不是筛选。一个
 * Deployment 整体 CrashLoopBackOff 时，根因在崩溃前那一轮输出里，而当前
 * 实例可能只说了句「starting」。
 *
 * 不进持久化（同窗口）：下次进页不小心带着「上一轮」去看，屏幕上是一份
 * 死掉的进程的输出，而读者以为是现在的。
 */
const previousInstance = ref(false)

const fetchHandle = useCachedFetch<AggregatedLogsOut | null>({
  key: '',
  fetcher: () => logsApi.aggregate({
    cluster: cluster.activeCluster,
    namespace: namespace.value,
    name: name.value,
    kind: kind.value,
    // null = 不限；发出去时不带这个参数（同 container）。
    since: since.value ?? undefined,
    until: until.value ?? undefined,
    // **查询下推到服务端**：轴是每个 Pod 的 tail，筛选在服务端做，
    // 所以 `total` 是「符合条件且读到的行数」。
    //
    // 正则 / 区分大小写两个开关一起下推 —— 后端认这两档（与前端同一个判定），
    // 否则开着开关时只能筛已经读回来的窗口。
    query: serverQuery.value || undefined,
    regex: regexMode.value || undefined,
    caseSensitive: caseSensitive.value || undefined,
    previous: previousInstance.value || undefined,
  }),
  data,
  loading,
  error,
  errorStatus,
  errorPermission,
  errorFallback: t('state.error'),
  ttlMs: 15_000,
})

const permissionDenied = computed(() => errorStatus.value === 403)
const items = computed(() => data.value?.items ?? [])

/**
 * 服务端筛选把轴筛空了 —— 0 行是「当前条件没命中」，不是「这个工作负载没有日志」。
 *
 * 服务端筛选（`query`）返回的 `items` 就是**筛后**的行：命中 0 行时
 * `items.length === 0`，直接落到「没有日志」那个空态分支——而那句话是
 * 关于工作负载的断言。同一个页面上「没有符合当前筛选的日志行」那个分支
 * 只在 `items.length > 0` 时才可能走到，所以服务端筛选 0 命中时永远
 * 没有筛选栏，也没有清空条件的出口。
 *
 * 条件：有 `serverQuery`（服务端真筛过）且 `items` 为空。此时要给读者
 * 筛选无匹配的空态 + 清空按钮（而不是「没有日志」）。
 */
const filteredEmpty = computed(
  () => items.value.length === 0 && !!data.value && !!serverQuery.value,
)

/**
 * 筛选属于**这一个工作负载目标**。键里带齐四个维度：`default/web` 在几乎每个
 * 集群里都存在，少一维就两个集群的同一个 Deployment 互相覆盖读者的筛选。
 */
const filterKey = computed(() => (
  !cluster.activeCluster || !name.value
    ? null
    : STORAGE_KEYS.sessionAggregatedLogFilter(
        cluster.activeCluster, namespace.value, kind.value, name.value,
      )
))

/**
 * 手上这份日志轴属于哪个目标 —— `null` = 还不知道（没读过 / 刚换了目标）。
 *
 * 筛选的「恢复后的 Pod/容器在不在轴上」判定与回写都必须是针对**当前目标**
 * 的轴：换了目标、新目标的请求还没回来时，`items` 是空的（旧轴已被丢掉，见
 * `load()`），此时不能拿一个不是这个目标的轴去判读数里存着的筛选。
 */
const axisKey = ref<string | null>(null)

const filter = useAggregatedLogFilter(items, filterKey, axisKey)
const {
  visibleLines, clearAllFilters,
  appliedSearch, caseSensitive, regexMode, traceIdOf,
  /** 发给服务端的查询（空 = 不筛）。见组合式里的说明。 */
  serverQuery,
} = filter

/**
 * 实时跟读（`GET /logs/aggregate/stream`）。
 *
 * 默认**关**：观众打开聚合页要的是「现在这条轴」，不是自动滚动的流。
 * 读者按「实时」才开始跟；暂停是关掉这条流，屏幕上那份仍是最后一份真数。
 *
 * 参数与服务端快照**同一套**（含 `serverQuery`——正则/大小写开着时不推给
 * 服务端，那种模式下由前端自己筛，与快照同一条纪律）；换目标/换窗口/换
 * `previous` 都会重开流。
 */
const live = ref(false)
const streamParams = computed(() => (
  !cluster.activeCluster || !name.value
    ? null
    : {
        cluster: cluster.activeCluster,
        namespace: namespace.value,
        name: name.value,
        kind: kind.value,
        since: since.value ?? undefined,
        until: until.value ?? undefined,
        query: serverQuery.value || undefined,
        regex: regexMode.value || undefined,
        caseSensitive: caseSensitive.value || undefined,
        previous: previousInstance.value || undefined,
      }
))
const liveStream = useAggregatedLogStream({
  data,
  enabled: live,
  params: streamParams,
})

// ── 舞台交互状态 ─────────────────────────────────────────────────
const selectedLines = ref<Set<AggregatedLineOut>>(new Set())

const filterBarRef = ref<{ focusSearch: () => void; blurSearch: () => void } | null>(null)
const stageRef = ref<{
  jumpError: (dir: 1 | -1) => void
  jumpToHit: (dir: 1 | -1) => void
  moveSelection: (dir: 1 | -1) => void
  scrollToLine: (index: number) => void
} | null>(null)

/**
 * 日志量随时间的直方图 —— 「尖峰在哪一分钟」。
 *
 * 喂的是**当前可见的行**（筛选与归属筛完之后），不是整条轴：读者把筛选收窄
 * 到某个 Pod 之后，图上的尖峰就是他正在看的那部分。图上没有行就没有图 ——
 * 空图与「这段时间没日志」长得一样，会撒谎。
 */
const histogram = computed(() => (
  visibleLines.value.length ? buildTimeHistogram(visibleLines.value) : null
))

/** 点一个时间桶 → 跳到那一桶的第一行（那一桶可能是空的，那就没有可跳的）。 */
function onHistogramPick(bucketIndex: number): void {
  const bucket = histogram.value?.buckets[bucketIndex]
  if (!bucket || bucket.firstIndex < 0) return
  stageRef.value?.scrollToLine(bucket.firstIndex)
}
function focusSearch(): void { filterBarRef.value?.focusSearch() }
function blurSearch(): void { filterBarRef.value?.blurSearch() }
function nextHit(): void { stageRef.value?.jumpToHit(1) }
function prevHit(): void { stageRef.value?.jumpToHit(-1) }

// `/` 聚焦搜索、`e`/`g` 下一个错误、`n`/`N` 命中、F3 命中、j/k 行选择。
useLogKeyboardShortcuts({
  focusSearch,
  blurSearch,
  jumpErrorOnE: () => stageRef.value?.jumpError(1),
  jumpError: (dir) => stageRef.value?.jumpError(dir),
  jumpHit: (dir) => stageRef.value?.jumpToHit(dir),
  jumpLine: (dir) => stageRef.value?.moveSelection(dir),
})

function onFilterTrace(traceId: string): void {
  filter.search.value = `trace:${traceId}`
  filter.appliedSearch.value = `trace:${traceId}`
}

/**
 * 当前生效的 trace 过滤的 id（`trace:<uuid>` 条件里的那个）——「分析这条
 * trace」按钮要用它写问题。解析走共用解析器，与筛选引擎同一口径。
 */
const activeTraceId = computed(() => {
  const parsed = parseLogQuery(filter.appliedSearch.value)
  const term = parsed.terms.find((x) => x.field === 'trace' && !x.exclude)
  return term && term.field === 'trace' ? term.value : null
})

/**
 * 「分析这条 trace」—— 把当前 trace 过滤下的行交给 AI。
 *
 * 证据与范围声明跟 `openWorkloadAI` **同一份**：屏幕上剩哪几行就发哪几行
 * （trace 过滤已经在 `visibleLines` 里生效），范围里照旧写着 filtered/缺读
 * 那些事实。差别只有预填的问题 —— 读者点的是一枚专说「分析这条 trace」的
 * 按钮，问题却停在一句泛泛的「分析这些日志」，等于把「该问什么」推回给他。
 */
function openTraceAI(): void {
  if (!visibleLines.value.length) return
  ai.openAnalyze({
    kind: 'workload',
    workloadKind: kind.value,
    namespace: namespace.value,
    name: name.value,
    logContent: visibleLines.value.map(attributedLine).join('\n'),
    scope: currentScope(),
    question: activeTraceId.value
      ? t('pod.traceAiQuestion', { traceId: activeTraceId.value })
      : t('pod.traceAiQuestionAny'),
  })
}

function onFilterAttribution(pod: string, container: string): void {
  filter.selectedPod.value = pod
  filter.selectedContainer.value = container
}

/**
 * 行详情里对某个字段值加条件 / 排除条件 —— 写进查询串的同一门语法。
 *
 * 与 `LogViewer.applyFieldValueFilter` 同一个形状：`key=value` 加条件、
 * `-key=value` 排除；再点一次（同一个 token 已经在串里）就把它摘掉 ——
 * 「按这个值筛」与「撤销这一步」走同一枚按钮。
 *
 * 值的合法性（不能带空白/引号）由 `LogStageDetail` 把关 —— 它只给出能写成
 * 一个 token 的字段；这里不再校验第二遍。
 */
/**
 * 模式面板的「只看这一类 / 排除这一类」→ 写进查询串。
 *
 * 模板 → token 的翻译在 `lib/logPatterns.ts` 的 `patternQueryTokens`（纯函数，
 * 单独可测）；这里只负责把 token 并进搜索框，已有条件原样保留。
 */
function onFilterPattern(template: string, exclude: boolean): void {
  const tokens = patternQueryTokens(template, exclude)
  if (!tokens.length) return
  const q = filter.search.value.trim()
  const existing = q ? q.split(/\s+/) : []
  // 把已有条件保留，把这一类的片段追加进去；已经存在的词不重复加。
  const add = tokens.filter((t) => !existing.includes(t))
  if (!add.length) return
  filter.search.value = q ? `${q} ${add.join(' ')}` : add.join(' ')
}

function onFilterField(key: string, value: string, exclude: boolean): void {
  const token = `${exclude ? '-' : ''}${key}=${value}`
  const q = filter.search.value.trim()
  const tokens = q ? q.split(/\s+/) : []
  const lower = token.toLowerCase()
  const already = tokens.some((t) => t.toLowerCase() === lower)
  filter.search.value = already
    ? tokens.filter((t) => t.toLowerCase() !== lower).join(' ')
    : (q ? `${q} ${token}` : token)
}

/**
 * 「分析选中的这几行」—— 与 Pod 详情页的选中分析同一规则：
 * 片段发选中的行（按时间正序），范围声明写 `selection=N`，并带上
 * 完整的 Pod/缺读背景，不说成「这条链路/这个时间窗只有这些行」。
 */
function openSelectionAI(lines: readonly AggregatedLineOut[]): void {
  if (!lines.length) return
  const byTime = [...lines].sort((a, b) => (a.timestamp < b.timestamp ? -1 : a.timestamp > b.timestamp ? 1 : 0))
  const scope = [
    currentScope(),
    t('aggregatedLogs.selectionScope', { n: lines.length }),
  ].join(' ')
  ai.openAnalyze({
    kind: 'workload',
    workloadKind: kind.value,
    namespace: namespace.value,
    name: name.value,
    logContent: byTime.map(attributedLine).join('\n'),
    scope: scope.slice(0, 500),
    // 与 Pod 详情页同一条纪律（`explicitSelection: useSelection`）：读者框选
    // 的那几行是**特意选出来**的一段，不按摘录档位保尾切掉。不标记的话，
    // 选 800 行只发最后 200 行 —— 而 scope 里的 `selection=` 还被改写成
    // 实发行数，读者连少了 600 行都看不出来。
    explicitSelection: true,
  })
}

async function load() {
  // 无目标不是加载中：复位 loading 并显示选择器。
  if (!cluster.activeCluster || !name.value) {
    loading.value = false
    axisKey.value = null
    data.value = null
    return
  }
  const targetKey = filterKey.value
  // 同一目标刷新失败保留旧轴归属；只有换目标才清旧轴与时刻，防止串集群显示。
  const sameTarget = axisKey.value === targetKey
  // 时间窗（起点与上界）进缓存键：「5m」的快照不能水合给「不限时间」，
  // 「读到 10:00」的快照也不能水合给「读到最新」。没设上界时键保持原样。
  const sinceKey = since.value ?? 'all'
  const windowKey = until.value ? `${sinceKey}:u=${until.value}` : sinceKey
  // `previous` 进缓存键：「上一轮」的快照不能水合给「当前」—— 那会让读者
  // 把死掉的进程的输出当成现在的状态。
  const modeKey = previousInstance.value ? ':prev' : ''
  // **查询也进缓存键**（与时间窗同一类理由，而且更严重）。
  //
  // 筛选下推在服务端做，所以「不筛」与「按 boom 筛过」是**两次不同的读取**：
  // 回来的轴不同，`total` / `pods_read` / `unreadable_pods` 都不同。键里少了
  // 这一维时，换查询后的 `hydrateFromCache()` 会把上一个查询的轴水合回来，
  // 而副标题已经写着新查询（`按「boom」筛过`）—— 一句关于证据的假事实。新
  // 请求失败时这份错轴还不会下屏（`ErrorState` 只在 `!items.length` 时出现），
  // 于是「加载失败 · 数据更新于 0 秒前」顶着一份不属于这个查询的轴常驻。
  //
  // `serverQuery` 而不是 `appliedSearch`：正则 / 区分大小写开着时服务端不筛
  // （`serverQuery` 为空），那种模式下两次读取拿回的是同一份轴，本就该共用
  // 一个槽。`encodeURIComponent` 是因为查询里有空格、引号、冒号。
  const queryKey = serverQuery.value ? `:q=${encodeURIComponent(serverQuery.value)}` : ''
  fetchHandle.rekey(
    `agglogs:${cluster.activeCluster}:${namespace.value}:${kind.value}:${name.value}:${windowKey}${modeKey}${queryKey}`,
  )
  if (!sameTarget) {
    // 换目标先丢旧轴，避免新标题下挂着上一个集群/工作负载的行。
    data.value = null
    axisKey.value = null
    stale.reset()
  }
  const hydrated = fetchHandle.hydrateFromCache()
  if (hydrated) {
    // 水合到了**本目标**的快照：这份轴与它的时刻都属于本目标。
    axisKey.value = targetKey
    stale.markLoadedAt(fetchHandle.loadedAt.value || Date.now())
  }
  const ok = await fetchHandle.load()
  if (ok && filterKey.value === targetKey) {
    axisKey.value = targetKey
    stale.markLoaded()
  } else if (
    // 最新请求失败且屏幕仍是本目标轴：如实报失败（不盖到别的目标上）。
    !ok && error.value !== null && items.value.length > 0 && axisKey.value === targetKey
  ) {
    stale.markFailed(error.value)
  }
}

useRefreshOnVisible({ refresh: () => load() })
onOnline(() => load())
onMounted(load)
watch(() => cluster.activeCluster, load)
watch(() => [name.value, namespace.value, kind.value], () => { void load() }, { flush: 'post' })

/**
 * 换查询 = 换一份证据（不是把已经回来的行再筛一遍）。
 *
 * **为什么必须重新拉**：筛选现在在**服务端**做。屏幕上的那几行是上一次
 * 那个查询的结果 —— 留着它们就是把「按旧条件找到的行」摆在「按新条件筛
 * 过」的页面下，一句关于证据的假事实。
 *
 * 顺带把轴丢掉（`data.value = null`）：旧轴的行不属于新查询。
 *
 * `axisKey` 一起清掉 —— 与换时间窗是同一条路。
 *
 * **服务端筛过的条件才是轴的口径**：所以触发器看的是 `serverQuery` 与两个
 * 开关（正则 / 区分大小写）的组合 —— 开关一变，服务端的筛选就变了，必须
 * 重新拉一次；否则屏幕上留着的是按旧开关找到的行，摆在按新开关筛过的
 * 页面下，就是一句关于证据的假事实。
 */
watch([serverQuery, regexMode, caseSensitive], (v, old) => {
  if (v[0] === old?.[0] && v[1] === old?.[1] && v[2] === old?.[2]) return
  data.value = null
  axisKey.value = null
  stale.reset()
  void load()
}, { flush: 'post' })

/**
 * 换时间窗 = 换一份证据（不是把已经回来的行再筛一遍）。
 *
 * 屏幕上那几行属于**旧窗口**，不能留在新窗口的副标题下 —— 一句关于时间的
 * 假事实。同目标切换（`load()` 里的 `sameTarget`）：先丢掉轴、再拉。
 *
 * `axisKey` 一起清掉：新轴还没回来时，手上那份旧窗口的轴不该拿来判读/回写
 * 筛选（筛选的持久化键与目标都没变，但「这份轴属于本目标」还得等新轴落地）
 * —— 这与换目标走的是同一条路。
 */
function setSince(v: string | null): void {
  if (v === since.value) return
  since.value = v
  data.value = null
  axisKey.value = null
  stale.reset()
  void load()
}

/** 换时间窗上界 = 换一份证据（同 `setSince`）：旧窗口的行不能留在新窗口的副标题下。 */
function setUntil(v: string | null): void {
  if (v === until.value) return
  until.value = v
  data.value = null
  axisKey.value = null
  stale.reset()
  void load()
}

/** 换实例 = 换一份证据（同 `setSince`）：上一轮的行不能留在当前实例的标题下。 */
function setPrevious(v: boolean): void {
  if (v === previousInstance.value) return
  previousInstance.value = v
  data.value = null
  axisKey.value = null
  stale.reset()
  void load()
}

/** 把一段本地可读的时刻写出来；解析不了就原样显示（不编一个看似精确的时间）。 */
function formatUntil(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** 当前窗口在界面上的叫法 —— 走共用的档位文案（不是一个裸 token `5m`）。 */
const windowLabel = computed(() => {
  const sinceKey = timeRangeLabelKey(since.value)
  // 「不限」是没设下界时的档位名 —— 它不是下界，不能拼进「X 至 Y」。
  const sinceLabel = since.value ? (sinceKey ? t(sinceKey) : since.value) : ''
  const untilLabel = until.value ? formatUntil(until.value) : ''
  if (sinceLabel && untilLabel) {
    return t('aggregatedLogs.windowBetween', { from: sinceLabel, to: untilLabel })
  }
  if (untilLabel) return t('aggregatedLogs.windowUntil', { until: untilLabel })
  return sinceLabel
})

const subtitle = computed(() => {
  if (permissionDenied.value) return t('aggregatedLogs.subtitleDenied')
  if (!name.value) return t('aggregatedLogs.needsTarget')
  if (!data.value) return ''
  const parts: string[] = [t('aggregatedLogs.subtitlePods', {
    read: data.value.pods_read, total: data.value.pods_total,
  })]
  // 切了窗口就得说出来 —— 不说的话「2/2 个 Pod 有日志 · 显示 12 / 12 行」
  // 读起来像整条轴，而它只是最近 5 分钟那一段。
  if (since.value || until.value) {
    parts.push(t('aggregatedLogs.subtitleWindow', { window: windowLabel.value }))
  }
  // 上一轮**必须**在副标题里说出来 —— 读者要一眼看出手里这些是死掉的
  // 那个进程的输出，不是现在的状态。
  if (previousInstance.value) {
    parts.push(t('aggregatedLogs.subtitlePrevious'))
  }
  // 「筛后剩几行 / 符合条件的一共几行」与四个 Pod 计数并列 —— 一个筛选后的
  // 子集被读成整条轴，和「只读了 2 个副本」说的是同一类谎。
  //
  // 分母是 `data.total`：**没有查询时**它是轴上总行数（截断**前**），**有
  // 查询时**它是「符合条件且读到的行数」（服务端筛过的那个数）。用
  // `items.length` 的话，截断时页面会写「显示 1 / 1 行」再说「只显示最近
  // 1 行」—— 前半句是假事实。
  parts.push(t('aggregatedLogs.subtitleLines', {
    shown: formatNumber(visibleLines.value.length),
    total: formatNumber(data.value.total),
  }))
  // 有查询时，分母说的是「符合条件的行数」，不是「轴上一共多少行」——
  // 两者不同，不说清楚就成了另一句假事实。
  if (serverQuery.value) {
    parts.push(t('aggregatedLogs.subtitleFiltered', { query: serverQuery.value }))
  }
  if (data.value.unreadable_pods?.length) {
    parts.push(t('aggregatedLogs.subtitleUnreadable', { n: data.value.unreadable_pods.length }))
  }
  if (data.value.skipped_pods?.length) {
    parts.push(t('aggregatedLogs.subtitleSkipped', { n: data.value.skipped_pods.length }))
  }
  if (data.value.truncated) {
    parts.push(t('aggregatedLogs.subtitleTruncated', { shown: items.value.length }))
  }
  // 蔽了几处是一个可核对的数 —— 只在真的蔽了时出现。
  if (data.value.redacted_count > 0) {
    parts.push(t('aggregatedLogs.redactedNotice', { count: data.value.redacted_count }))
  }
  return parts.join(' · ')
})

function back() {
  void router.push('/workloads')
}

/**
 * 一行在轴上归属于谁 —— 就是这个前缀让模型能分清哪个副本在说话。
 *
 * 格式 `<ISO 时间戳> [<LEVEL>] [<pod>/<container>] <原始内容>`，与后端 prompt
 * 头里说的那个前缀（`built_user_prompt` 的工作负载那一档）一致。两处必须
 * 同时变：后端告诉模型「行可能带这个前缀」，这里就是那个前缀。
 *
 * 以前只发了 `[pod/container] content` —— 没有时间戳也没有级别，而 prompt
 * 要求模型判级别。**行数与行序不变**（角标的坐标系是客户端列表下标）。
 */
function attributedLine(l: {
  timestamp: string
  pod: string
  container: string
  content: string
  severity?: string | null
}): string {
  return attributedEvidenceLine(l)
}

/**
 * 当前屏幕上这几行的范围声明。
 *
 * 每次调用现算（不存 ref）：筛选/数据一变它就是新的一句，而打开面板与
 * 面板开着时的刷新要的是**同一句** —— 两处各写一遍就会漂。
 */
function currentScope(): string {
  return buildAggregatedScope({
    // 防抖**之后**的那个词 —— `visibleLines` 是按它筛出来的。用输入框的实时
    // 值会写成一句「已按 X 筛过」而实际没筛的假话（敲完立刻点「分析」）。
    search: filter.appliedSearch.value,
    minSeverity: filter.minSeverity.value,
    unknownOnly: filter.unknownOnly.value,
    caseSensitive: filter.caseSensitive.value,
    regexMode: filter.regexMode.value,
    pod: filter.selectedPod.value,
    container: filter.selectedContainer.value,
    // 窗口与服务端回填的轴同属一份证据 —— 不说，模型会把窗内的 2 行当成
    // 「这个工作负载就这么少日志」。
    since: since.value,
    until: until.value,
    shown: visibleLines.value.length,
    total: data.value?.total ?? 0,
    truncated: data.value?.truncated ?? false,
    unreadable: data.value?.unreadable_pods?.length ?? 0,
    skipped: data.value?.skipped_pods?.length ?? 0,
    podsRead: data.value?.pods_read ?? 0,
    podsTotal: data.value?.pods_total ?? 0,
    // 「上一轮」模式：副标题已经说了，发给模型的那句范围也得说 ——
    // 否则它拿到的是死掉的进程的输出却以为是现在的状态。
    previousInstance: previousInstance.value,
  })
}

/** 把当前筛选后的行交给 AI，并在 scope 里写明筛选范围。 */
function openWorkloadAI(): void {
  if (!visibleLines.value.length) return
  ai.openAnalyze({
    kind: 'workload',
    workloadKind: kind.value,
    namespace: namespace.value,
    name: name.value,
    // 屏幕上是最旧在前的时间正序（轴上按时间升序），与 prompt 的 most recent
    // last 一致 —— 不反转。
    logContent: visibleLines.value.map(attributedLine).join('\n'),
    scope: currentScope(),
  })
}

const { citedKey, citedSeq } = useLogCitationReveal({ items, visibleLines, clearAllFilters })

// 后台刷新替换整批行对象后，旧引用不再属于当前轴；清掉避免选择栏计数与实际高亮不符。
watch(items, () => { if (selectedLines.value.size) selectedLines.value = new Set() })

const hasVisibleLines = computed(() => visibleLines.value.length > 0)

/**
 * 导出 / 复制当前筛选后的可见行。
 *
 * 与实时面板同一个格式与同一个叫法（`attributedEvidenceLine`）：时间正序、
 * 带归属与级别。**不**导未筛选的整条轴 —— 读者看到什么就拿到什么，否则他
 * 以为导的是屏幕上那几行。
 *
 * 以前这一页既不能下载也不能复制（实时面板两样都有）—— 同一个日志界面
 * 三个页签三种能力，读者从实时面板切过来会明确地感到掉档。
 */
function visibleText(): string {
  return visibleLines.value.map(attributedEvidenceLine).join('\n') + '\n'
}

function downloadLogs(): void {
  if (!visibleLines.value.length) return
  const text = visibleText()
  // 局部变量不能叫 `name`：外面那个 `name` 是 computed（工作负载名），
  // 同层重名会遮蔽它。
  const fileName = `culprit-aggregated-${namespace.value}-${name.value}.log`
  downloadTextFile(fileName, text, 'text/plain;charset=utf-8')
  toast.success(t('toast.logsDownloaded', { count: visibleLines.value.length }))
}

async function copyAll(): Promise<void> {
  if (!visibleLines.value.length) return
  try {
    await navigator.clipboard.writeText(visibleText())
    toast.success(t('toast.logsCopied', { count: visibleLines.value.length }))
  } catch (err) {
    console.error('clipboard', err)
    toast.error(t('toast.logsCopyFailed'))
  }
}

// 筛选变化时同步刷新 AI 片段（筛到 0 行也要刷成空，不传旧行）。
// 行回到「本目标 + 本窗口」再刷新面板：切窗在飞或失败时 `data` 为 null，
// 此时 `currentScope()` 会算出 `filtered=0/0 · since=5m` —— 那是一句假话
// （轴没读到，不是轴上没行），还会顶掉读者手上那份旧证据。面板保留上一份
// 证据，页面这边已经明写加载中 / 失败，读者看得见。
watch([visibleLines, data], () => {
  if (!ai.open || !data.value) return
  ai.refreshAnalyzeSource(
    namespace.value,
    name.value,
    visibleLines.value.map(attributedLine).join('\n'),
    currentScope(),
    kind.value,
  )
})

// 页内切目标（route.name 不变）时关掉上一个工作负载的 AI 面板。
watch([namespace, name, kind], () => {
  selectedLines.value = new Set()
  if (ai.open && ai.pod?.kind === 'workload') ai.close()
})

</script>

<template>
  <div class="space-y-5">
    <PageHeader :title="t('aggregatedLogs.title', { name })" :subtitle="subtitle">
      <template #actions>
        <span
          v-if="stale.visible()"
          class="text-xs text-warning"
          role="status"
          aria-live="polite"
        >{{ stale.failure() }} · {{ stale.age() }}</span>
        <Button variant="outline" size="sm" @click="back" :aria-label="t('aggregatedLogs.back')">
          <template #icon>
            <ArrowLeft :size="14" :stroke-width="1.75" />
          </template>
          {{ t('aggregatedLogs.back') }}
        </Button>
        <Button
          v-if="!permissionDenied"
          variant="outline" size="sm"
          :disabled="!hasVisibleLines && !ai.open"
          :aria-pressed="ai.open"
          :aria-label="hasVisibleLines || ai.open ? t('aggregatedLogs.aiAnalyze') : t('aggregatedLogs.aiAnalyzeEmpty')"
          :title="hasVisibleLines || ai.open ? undefined : t('aggregatedLogs.aiAnalyzeEmpty')"
          @click="ai.open ? ai.close() : openWorkloadAI()"
        >
          <template #icon>
            <Bot :size="14" :stroke-width="1.75" />
          </template>
          {{ t('aggregatedLogs.aiAnalyze') }}
        </Button>
        <!--
          实时跟读：与服务端快照是同一个轴，区别是持续把新行推过来。
          默认关 —— 读者要的时候才开（自动滚动在值班读日志时是干扰）。
        -->
        <Button
          v-if="!permissionDenied"
          variant="outline" size="sm"
          :aria-pressed="live"
          :disabled="!streamParams"
          :aria-label="live ? t('aggregatedLogs.pauseLive') : t('aggregatedLogs.resumeLive')"
          :title="live ? t('aggregatedLogs.pauseLiveTitle') : t('aggregatedLogs.resumeLiveTitle')"
          @click="live = !live"
        >
          <template #icon>
            <Radio :size="14" :stroke-width="1.75" :class="live && liveStream.connected.value ? 'text-success' : undefined" />
          </template>
          {{ live ? t('aggregatedLogs.liveOn') : t('aggregatedLogs.live') }}
        </Button>
        <!--
          导出 / 复制当前筛选后的可见行。实时面板两样都有，这一页以前一样
          都没有 —— 同一个日志界面三个页签三种能力，切过来就掉档。
          没有可导出的行时按钮禁用，理由写在 title 上（不靠一个点不动的按钮）。
        -->
        <Button
          variant="outline" size="sm"
          :disabled="!hasVisibleLines"
          :title="hasVisibleLines ? undefined : t('aggregatedLogs.downloadEmpty')"
          :aria-label="t('aggregatedLogs.download')"
          @click="downloadLogs"
        >
          <template #icon>
            <Download :size="14" :stroke-width="1.75" />
          </template>
          {{ t('aggregatedLogs.download') }}
        </Button>
        <Button
          variant="outline" size="sm"
          :disabled="!hasVisibleLines"
          :title="hasVisibleLines ? undefined : t('aggregatedLogs.copyEmpty')"
          :aria-label="t('aggregatedLogs.copyAll')"
          @click="copyAll"
        >
          <template #icon>
            <Copy :size="14" :stroke-width="1.75" />
          </template>
          {{ t('aggregatedLogs.copyAll') }}
        </Button>
        <Button variant="outline" size="sm" :loading="loading" @click="load" :aria-label="t('aggregatedLogs.refresh')">
          <template #icon>
            <RefreshCw :size="14" :stroke-width="1.75" />
          </template>
          {{ t('aggregatedLogs.refresh') }}
        </Button>
      </template>
    </PageHeader>

    <!-- 读不到的 / 被跳过的 Pod。读不到 ≠ 没有日志。 -->
    <div
      v-if="!permissionDenied && (data?.unreadable_pods?.length || data?.skipped_pods?.length || data?.no_previous_instance_pods?.length)"
      class="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-xs text-foreground space-y-1"
      role="status"
    >
      <div v-if="data?.unreadable_pods?.length">
        <span class="font-medium">{{ t('aggregatedLogs.unreadableTitle', { n: data.unreadable_pods.length }) }}</span>
        <span class="text-muted-foreground"> · {{ data.unreadable_pods.join('、') }}</span>
      </div>
      <div v-if="data?.skipped_pods?.length">
        <span class="font-medium">{{ t('aggregatedLogs.skippedTitle', { n: data.skipped_pods.length }) }}</span>
        <span class="text-muted-foreground"> · {{ data.skipped_pods.join('、') }}</span>
      </div>
      <!--
        「从未重启过」是**读成功**，答案是「没有上一轮」—— 不能混进
        `unreadableTitle`（那会让读者去查一个不存在的权限/网络问题）。
      -->
      <div v-if="data?.no_previous_instance_pods?.length">
        <span class="font-medium">{{ t('aggregatedLogs.noPreviousTitle', { n: data.no_previous_instance_pods.length }) }}</span>
        <span class="text-muted-foreground"> · {{ data.no_previous_instance_pods.join('、') }}</span>
      </div>
    </div>

    <!-- selector 读不到：不能说「这个工作负载没有 Pod」 -->
    <div
      v-if="!permissionDenied && data && data.selector_readable === false"
      class="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-xs text-foreground"
      role="status"
    >{{ t('aggregatedLogs.selectorUnreadable') }}</div>

    <PermissionDenied
      v-if="permissionDenied"
      :permission="errorPermission"
      :title="t('aggregatedLogs.permissionTitle')"
      :description="t('aggregatedLogs.permissionDescription')"
      :hint="t('aggregatedLogs.permissionHint')"
    />

    <!-- 没有目标工作负载：就地给出可搜索的工作负载选择器，不让读者退回去找。 -->
    <div v-else-if="!name" class="space-y-3">
      <p class="text-xs text-muted-foreground" role="status">{{ t('aggregatedLogs.needsTargetTitle') }} — {{ t('aggregatedLogs.needsTarget') }}</p>
      <WorkloadTargetPicker
        :cluster="cluster.activeCluster"
        :namespace="namespace || null"
        @select="(target) => router.push({ path: '/logs/aggregate', query: { kind: target.kind, namespace: target.namespace, name: target.name } })"
      />
    </div>

    <ErrorState v-else-if="error && !items.length" :message="error" @retry="load" />

    <!--
      服务端筛到 0 行也要带筛选栏：读者得能看见自己敲的条件、能一键清掉。
      不渲染它的话，这个状态与「这个工作负载没有日志」长得一模一样。
    -->
    <template v-else-if="items.length || filteredEmpty">
      <!--
        筛选栏。搜索词与级别芯片照旧是日志面板那一套（同一个引擎、同一套语法，
        连 placeholder / 正则开关 / 无效正则提示都是同一批文案）；Pod / 容器是
        这一页多出来的两个维度。
      -->
      <AggregatedFilterBar
        ref="filterBarRef"
        :filter="filter"
        :since="since"
        :until="until"
        :previous-instance="previousInstance"
        @update:since="setSince"
        @update:until="setUntil"
        @update:previous-instance="setPrevious"
        :trace-ai-available="hasVisibleLines"
        @next-hit="nextHit"
        @prev-hit="prevHit"
        @analyze-trace="openTraceAI"
      />

      <!-- 时间直方图：只在有行时出现（空图与「这段时间没日志」长得一样）。 -->
      <LogHistogram
        v-if="histogram"
        :histogram="histogram"
        @pick="onHistogramPick"
      />

      <AggregatedLogStage
        v-if="visibleLines.length"
        ref="stageRef"
        :lines="visibleLines"
        :cited-key="citedKey"
        :cited-seq="citedSeq"
        :search="appliedSearch"
        :case-sensitive="caseSensitive"
        :regex-mode="regexMode"
        :trace-id-of="traceIdOf"
        :selected-lines="selectedLines"
        @update:selected-lines="selectedLines = $event"
        @filter-trace="onFilterTrace"
        @filter-attribution="onFilterAttribution"
        @filter-field="onFilterField"
        @filter-pattern="onFilterPattern"
        @analyze-selection="openSelectionAI"
      />

      <!--
        轴上有行、筛选一行没留住 —— 这与「这个工作负载没有日志」是两个事实，用词
        不能共用：后者是关于工作负载的一句断言，前者只关于读者刚敲的条件。

        `filteredEmpty`：服务端筛选筛到 0 行（`items` 本身就是筛后的行）。
        分母是筛选栏里的条件，不是「轴线一共几行」—— 服务端没有告诉过我们
        未筛的行数。
      -->
      <EmptyState
        v-else
        :title="t('aggregatedLogs.noMatchTitle')"
        :description="filteredEmpty
          ? t('aggregatedLogs.noMatchServerDescription', { query: serverQuery })
          : t('aggregatedLogs.noMatchDescription', { total: formatNumber(items.length) })"
      >
        <template #icon>
          <Search :size="32" :stroke-width="1.5" class="text-muted-foreground" />
        </template>
        <template #action>
          <Button variant="outline" size="xs" class="text-xs" @click="clearAllFilters()">
            <template #icon>
              <X :size="12" :stroke-width="2" />
            </template>
            {{ t('log.clearFilters') }}
          </Button>
        </template>
      </EmptyState>
    </template>

    <LoadingState v-else-if="loading && !data" :message="t('aggregatedLogs.loading')" />

    <!--
      切了时间窗却 0 行 —— 这不是「这个工作负载没有日志」（那句断言说的是窗外
      也不存在）。窗口内没行只说明这一段里没有，并且要给一条看全部时间的路。
    -->
    <EmptyState
      v-else-if="since || until"
      :title="t('aggregatedLogs.emptyWindowTitle')"
      :description="t('aggregatedLogs.emptyWindowDescription', { window: windowLabel })"
    >
      <template #icon>
        <ScrollText :size="32" :stroke-width="1.5" class="text-muted-foreground" />
      </template>
      <template #action>
        <Button
          variant="outline" size="xs" class="text-xs"
          @click="setSince(null); setUntil(null)"
        >
          {{ t('aggregatedLogs.emptyWindowAction') }}
        </Button>
      </template>
    </EmptyState>

    <EmptyState
      v-else
      :title="t('aggregatedLogs.emptyTitle')"
      :description="t('aggregatedLogs.emptyDescription')"
    >
      <template #icon>
        <ScrollText :size="32" :stroke-width="1.5" class="text-muted-foreground" />
      </template>
    </EmptyState>
  </div>
</template>
