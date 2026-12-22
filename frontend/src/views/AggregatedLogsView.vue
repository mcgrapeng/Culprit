<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { toast } from 'vue-sonner'
import { RefreshCw, ArrowLeft, ScrollText, Search, X, Bot } from '@lucide/vue'
import PageHeader from '@/components/common/PageHeader.vue'
import LoadingState from '@/components/common/LoadingState.vue'
import ErrorState from '@/components/common/ErrorState.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import PermissionDenied from '@/components/common/PermissionDenied.vue'
import { Button } from '@/components/ui/button'
import AggregatedFilterBar from '@/components/log/AggregatedFilterBar.vue'
import { logsApi } from '@/api/endpoints'
import { useClusterStore } from '@/stores/cluster'
import { useCachedFetch } from '@/composables/useCachedFetch'
import { useRefreshOnVisible } from '@/composables/useRefreshOnVisible'
import { onOnline } from '@/composables/useOnline'
import { useStaleNotice } from '@/composables/useStaleNotice'
import { useAggregatedLogFilter } from '@/composables/useAggregatedLogFilter'
import { useAiStore } from '@/stores/ai'
import { buildAggregatedScope } from '@/lib/aggregatedLogScope'
import { timeRangeLabelKey } from '@/lib/timeRanges'
import { STORAGE_KEYS } from '@/storage-keys'
import { formatNumber } from '@/lib/utils'
import dayjs from '@/utils/dayjs'
import type { AggregatedLogsOut } from '@/api/types'

/**
 * 一个工作负载的聚合日志 —— 多副本合成一条轴，每行带归属。
 *
 * 这一页存在的理由：一个有 4 个副本的 Deployment 在报错时，被重启的那个
 * Pod 的日志里只有它自己那一小段，真正的原因常常在**另一个**副本里。
 *
 * 三个数字必须同时看得见，它们各自都能让这一页说假话：
 * - `pods_read` / `pods_total`：只读了 2 个副本的轴不是整个工作负载；
 * - `unreadable_pods`：读不到 ≠ 没有日志；
 * - `skipped_pods`：超过上限被跳过（没读，不是读不到）。
 * 第四个是筛选之后的：**筛后剩几行 / 轴上一共几行** —— 少了它，一个筛选后的
 * 子集会被当成整条轴。
 *
 * 筛选与日志面板共用同一套查询语法（`useLogFilters`）。Pod / 容器这两个维度
 * 不进语法：它们是这一页独有的轴（聚合的轴就是**多个** Pod），加进语法就会和
 * 芯片行变成同一个维度的两处控件。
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

const fetchHandle = useCachedFetch<AggregatedLogsOut | null>({
  key: '',
  fetcher: () => logsApi.aggregate({
    cluster: cluster.activeCluster,
    namespace: namespace.value,
    name: name.value,
    kind: kind.value,
    // null = 不限；发出去时不带这个参数（同 container）。
    since: since.value ?? undefined,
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
const { visibleLines, clearAllFilters } = filter

async function load() {
  // 没有 name（直接敲 `/logs/aggregate`、旧书签、从命令面板进入）时
  // **不是加载中，是没东西可加载**。之前这里直接 return，而 `loading` 的初值
  // 是 true —— 页面永久停在「Reading aggregated logs…」，既不报错也不给
  // 出路。这一页必须先说清「你要看哪个工作负载」，并给一个回列表的入口。
  if (!cluster.activeCluster || !name.value) {
    loading.value = false
    axisKey.value = null
    data.value = null
    return
  }
  const targetKey = filterKey.value
  // 「手上这份轴属于谁」与「这一次请求成不成功」是两件事。对**同一个**目标
  // 刷新时（还是那批行，只是又请求了一次）失败不该让一份已经属于本目标的轴
  // 失去归属 —— 那会让筛选的持久化静默停摆（axisMatchesTarget 恒 false）；
  // 也不该把它的「读到的时刻」抹掉 —— 那会让读者看不出屏幕上的数据有多旧。
  // 只有换了目标才需要把这两样清掉。
  const sameTarget = axisKey.value === targetKey
  // 窗口也进缓存键：15 秒 TTL 的 localStorage 快照是「不限时间」那一次的
  // 结果，把它水合到「5 分钟」窗口下就是一句假事实（同一条轴上，两个窗口是
  // 两份不同的证据）。
  fetchHandle.rekey(
    `agglogs:${cluster.activeCluster}:${namespace.value}:${kind.value}:${name.value}:${since.value ?? 'all'}`,
  )
  if (!sameTarget) {
    // 换了目标（另一个集群 / 另一个工作负载）：上一个目标的轴**先丢掉**。
    // 留着它的话，新目标的请求在飞、或者新目标读不到时，屏幕上会顶着新目标的
    // 标题显示另一个集群的行 —— 一句关于集群的假事实（PRODUCT.md 原则 2：
    // 读不到要说读不到）。丢掉之后，请求在飞时走 `loading && !data` 的
    // LoadingState，失败时走 `error && !items.length` 的 ErrorState（带重试）。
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
    // error 非空 = 失败的是最新一次请求（被取代的那次不改 error）。
    // axisKey 仍等于 targetKey = 屏幕上还是本目标的轴，失败照实说；
    // 换了目标的失败不能盖章在本目标的时间戳上（水合没命中时它就是 null）。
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

/** 当前窗口在界面上的叫法 —— 走共用的档位文案（不是一个裸 token `5m`）。 */
const windowLabel = computed(() => {
  const key = timeRangeLabelKey(since.value)
  return key ? t(key) : (since.value ?? '')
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
  if (since.value) {
    parts.push(t('aggregatedLogs.subtitleWindow', { window: windowLabel.value }))
  }
  // 「筛后剩几行 / 轴上一共几行」与四个 Pod 计数并列 —— 一个筛选后的子集被读成
  // 整条轴，和「只读了 2 个副本」说的是同一类谎。
  //
  // 分母是 `data.total`（截断**前**的轴上总行数）：用 `items.length` 的话，
  // 截断时页面会写「显示 1 / 1 行」再说「只显示最近 1 行」—— 前半句是假事实。
  parts.push(t('aggregatedLogs.subtitleLines', {
    shown: formatNumber(visibleLines.value.length),
    total: formatNumber(data.value.total),
  }))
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

function relative(at: string): string {
  const m = dayjs(at)
  return m.isValid() ? m.format('HH:mm:ss') : at
}

function severityClass(sev: string): string {
  if (sev === 'error' || sev === 'critical' || sev === 'fatal') return 'text-error'
  if (sev === 'warn' || sev === 'warning') return 'text-warning'
  return 'text-muted-foreground'
}

function back() {
  void router.push('/workloads')
}

/**
 * 一行在轴上归属于谁 —— 就是这个前缀让模型能分清哪个副本在说话。
 *
 * 格式 `[pod/container] content` 与后端 prompt 头里说的那个前缀（`built_user_prompt`
 * 的工作负载那一档）一致。两处必须同时变：后端告诉模型「行可能带这个前缀」，
 * 这里就是那个前缀。
 */
function attributedLine(l: { pod: string; container: string; content: string }): string {
  return `[${l.pod}/${l.container}] ${l.content}`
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
    shown: visibleLines.value.length,
    total: data.value?.total ?? 0,
    truncated: data.value?.truncated ?? false,
    unreadable: data.value?.unreadable_pods?.length ?? 0,
    skipped: data.value?.skipped_pods?.length ?? 0,
    podsRead: data.value?.pods_read ?? 0,
    podsTotal: data.value?.pods_total ?? 0,
  })
}

/**
 * 把当前筛选后的这几行交给 AI 面板。
 *
 * **发的是屏幕上的那几行，不是整条轴** —— 读者刚刚筛了什么，模型就该看到什么；
 * 而且 `scope` 把它们是怎么选出来的都说清楚，不说的后果是模型把「只有 error
 * 行」当成「这个工作负载只有 error」。
 */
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

/**
 * AI 答案里的引用角标 → 跳到屏幕上那一行。
 *
 * 引用只能对上**发出去的那份片段里的一行**（整行精确相等，见 aiCitations.ts），
 * 而这里发的是 `[pod/container] content`。
 *
 * 找不到时先照 LogViewer 的先例在**整条轴**里找一遭：那行可能只是被读者自己
 * 的筛选挡住了 —— 此时说「那一行已经不在当前的日志里了」是假话（它就在
 * 下面，只是被筛掉了）。真的不在轴上了，才 toast 说它不在了。
 */
const citedKey = ref<string | null>(null)
let citedTimer: ReturnType<typeof setTimeout> | null = null
watch(() => ai.citeSeq, (n) => {
  if (!n || !ai.citeLine) return
  const needle = ai.citeLine.trim()
  ai.clearCite()
  // 新的一次引用先把上一次的高亮清掉 —— 没找到时留着旧行的高亮，
  // 读者会以为新的引用指的是那一行。
  citedKey.value = null
  if (citedTimer) { clearTimeout(citedTimer); citedTimer = null }

  const findVisible = () => visibleLines.value.find((l) => attributedLine(l).trim() === needle)
  let hit = findVisible()
  if (!hit) {
    // 被筛选挡住了：清掉筛选再找一次（同 LogViewer 的做法）。清之前先确认
    // 整条轴里确实有它 —— 否则会把读者的筛选清掉却什么也没找到。
    const inAxis = items.value.some((l) => attributedLine(l).trim() === needle)
    if (inAxis) {
      // 「不写入存储」的那一档：读者点角标是要看那一行，不是要丢掉自己留的
      // 筛选。照常回写就把 sessionStorage 里的条件删了，他看完了回来发现
      // 筛选没了。
      clearAllFilters({ persist: false })
      hit = findVisible()
    }
  }
  if (!hit) {
    toast.error(t('log.citeLineGone'))
    return
  }
  // 高亮按**行内容**记，不按下标：2.6 秒内读者改了筛选，同一个下标会落到
  // 另一行上 —— 高亮指错行比不高亮更槽。同一内容的多行共享同一个 key，
  // 它们长得一模一样，高亮哪一行都对。
  citedKey.value = attributedLine(hit)
  citedTimer = setTimeout(() => { citedKey.value = null }, 2600)
  void nextTick(() => {
    // 用 `data-cite-key`（内容）找，不用下标：一个下标在重渲染后可能对应
    // 另一行。逐个比属性字符串，避开 CSS 属性选择器的转义坑（日志行里什么
    // 引号反斜杠都有）。
    const el = Array.from(document.querySelectorAll('tr[data-cite-key]'))
      .find((r) => r.getAttribute('data-cite-key') === citedKey.value) as HTMLElement | undefined
    // 可选调用：测试环境（happy-dom）下不保证有 scrollIntoView，而一次
    // 缺失的滚动不该让整次跳转挂掉 —— 高亮已经挂在那一行上了。
    el?.scrollIntoView?.({ block: 'center', behavior: 'smooth' })
  })
})

const hasVisibleLines = computed(() => visibleLines.value.length > 0)

// 面板开着时筛选变了 —— 发出去的片段与范围声明跟着屏幕走（同 PodDetailView）。
//
// 筛到一行不剩时也刷（`logContent: ''`）：停下的话面板会继续预览、并允许提交
// 屏幕上已经不存在的行 —— 页面副标题写「显示 0 / N 行」而面板说「2 行」。
// 空片段下 AIPanel 的 canSubmit 自然为假。
//
// 工作负载这一页只有同一个工作负载的刷新能改它（`refreshAnalyzeSource` 的
// 第五个参数就是用来分辨「Deployment web」与「Pod web」的）。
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

// 页内切目标（同路由改 query）后，上一份工作负载的面板不能继续开着：
// `/logs/aggregate` 只有一个路由记录，App.vue 只在 `route.name` 变时关面板，
// 而 `refreshAnalyzeSource` 按名字不匹配拒绝了刷新 —— 面板会拿着上一个
// 工作负载的证据顶着新目标的标题。关掉，让读者在新目标上重新点「分析」。
// 切集群不管：AIPanel 自己用 `scopeStale` 拦提交。
watch([namespace, name, kind], () => {
  if (ai.open && ai.pod?.kind === 'workload') ai.close()
})

onUnmounted(() => {
  if (citedTimer) clearTimeout(citedTimer)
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
      v-if="!permissionDenied && (data?.unreadable_pods?.length || data?.skipped_pods?.length)"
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

    <!-- 没有目标工作负载（直接敲地址 / 旧书签）：先说清要什么，不是「空日志」。 -->
    <EmptyState
      v-else-if="!name"
      :title="t('aggregatedLogs.needsTargetTitle')"
      :description="t('aggregatedLogs.needsTarget')"
    >
      <template #icon>
        <ScrollText :size="32" :stroke-width="1.5" class="text-muted-foreground" />
      </template>
    </EmptyState>

    <ErrorState v-else-if="error && !items.length" :message="error" @retry="load" />

    <template v-else-if="items.length">
      <!--
        筛选栏。搜索词与级别芯片照旧是日志面板那一套（同一个引擎、同一套语法，
        连 placeholder / 正则开关 / 无效正则提示都是同一批文案）；Pod / 容器是
        这一页多出来的两个维度。
      -->
      <AggregatedFilterBar :filter="filter" :since="since" @update:since="setSince" />

      <div v-if="visibleLines.length" class="rounded-md border border-border bg-card overflow-hidden">
        <div class="max-h-[70vh] overflow-auto">
          <table class="w-full text-xs font-mono">
            <tbody>
              <tr
                v-for="(l, idx) in visibleLines"
                :key="`${l.timestamp}:${l.pod}:${l.container}:${idx}`"
                :data-cite-key="attributedLine(l)"
                :class="[
                  'border-t border-border first:border-t-0 align-top',
                  citedKey === attributedLine(l) && 'cite-row',
                ]"
              >
                <td class="px-2 py-1 text-muted-foreground whitespace-nowrap tabular-nums">{{ relative(l.timestamp) }}</td>
                <td class="px-2 py-1 text-foreground whitespace-nowrap">
                  <span class="text-info">{{ l.pod }}</span>
                  <span class="text-muted-foreground">/{{ l.container }}</span>
                </td>
                <td class="px-2 py-1 whitespace-pre-wrap break-all" :class="severityClass(l.severity)">{{ l.content }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!--
        轴上有行、筛选一行没留住 —— 这与「这个工作负载没有日志」是两个事实，用词
        不能共用：后者是关于工作负载的一句断言，前者只关于读者刚敲的条件。
      -->
      <EmptyState
        v-else
        :title="t('aggregatedLogs.noMatchTitle')"
        :description="t('aggregatedLogs.noMatchDescription', { total: formatNumber(items.length) })"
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
      v-else-if="since"
      :title="t('aggregatedLogs.emptyWindowTitle')"
      :description="t('aggregatedLogs.emptyWindowDescription', { window: windowLabel })"
    >
      <template #icon>
        <ScrollText :size="32" :stroke-width="1.5" class="text-muted-foreground" />
      </template>
      <template #action>
        <Button variant="outline" size="xs" class="text-xs" @click="setSince(null)">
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
