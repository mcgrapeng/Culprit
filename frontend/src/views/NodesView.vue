<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { RefreshCw, Server, Search, X, Box, Cpu, MemoryStick, Bot } from '@lucide/vue'
import PageHeader from '@/components/common/PageHeader.vue'
import LoadingState from '@/components/common/LoadingState.vue'
import ErrorState from '@/components/common/ErrorState.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import StatusChip from '@/components/common/StatusChip.vue'
import PermissionDenied from '@/components/common/PermissionDenied.vue'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { cn, parseCPU, parseMemory, formatMillicores, formatMiB } from '@/lib/utils'
import { aiApi, nodesApi } from '@/api/endpoints'
import { useClusterStore } from '@/stores/cluster'
import { useAiStore } from '@/stores/ai'
import { useCachedFetch } from '@/composables/useCachedFetch'
import { useRefreshOnVisible } from '@/composables/useRefreshOnVisible'
import { onOnline } from '@/composables/useOnline'
import { useStaleNotice } from '@/composables/useStaleNotice'
import { useClusterMetrics } from '@/composables/useMetrics'
import UsageSummary from '@/components/common/UsageSummary.vue'
import type { NodeMetricsOut, NodeOut } from '@/api/types'

const cluster = useClusterStore()
const ai = useAiStore()
const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const nodes = ref<NodeOut[]>([])
const loading = ref(true)
const error = ref<string | null>(null)
const errorStatus = ref<number | null>(null)
const errorPermission = ref<string | null>(null)
/** 「屏幕上的数据有多旧」—— 断网后这一页以前什么都不说。 */
const stale = useStaleNotice()

const nodesFetch = useCachedFetch<NodeOut[]>({
  key: '',
  fetcher: () => nodesApi.list(cluster.activeCluster!),
  data: nodes,
  loading,
  error,
  errorStatus,
  errorPermission,
  errorFallback: t('state.error'),
  ttlMs: 60_000,
})

/**
 * 403 = 节点列表被访问控制裁掉了，不是「集群没有节点」。
 *
 * 这两件事必须分开：前者是权限问题，重试不会变好，而且它会伪装成
 * 「集群是空的」——对一个运维工具来说，把权限问题说成事实比报错
 * 危险得多，读者会以为集群健康。后端在节点列表为空但 Pod 明明引用了
 * 节点时抛 403（见 adapter.list_nodes），这里把它翻译成一句话，
 * 并且不给出无用的「重试」按钮。
 */
const permissionDenied = computed(() => errorStatus.value === 403)

async function load() {
  if (!cluster.activeCluster) return
  // Rekey here, not at setup: `computed(...).value` captured above would be
  // frozen at 'none' and serve one cluster's nodes for every other cluster.
  nodesFetch.rekey(`nodes:${cluster.activeCluster}`)
  // 换了一个集群：旧时间戳不属于新范围（「更新于 3 分钟前」说的是上一份数据）。
  stale.reset()
  nodesFetch.hydrateFromCache()
  if (nodes.value.length > 0) {
    // 从缓存填上了数据：那份数据是 `loadedAt` 那一刻读到的，不是刚刚。
    stale.markLoadedAt(nodesFetch.loadedAt.value || Date.now())
  }
  // Through useCachedFetch, not a direct `nodesApi.list`: it carries the
  // supersede guard (a slow cluster A must not overwrite a fast cluster B)
  // and it writes the cache — the TTL was a no-op while the view filled
  // `nodes` by hand.
  const ok = await nodesFetch.load()
  if (ok) stale.markLoaded()
  else if (nodes.value.length > 0) stale.markFailed(error.value)
}

// 切回标签页补刷（03-P2-7）：这一页没有轮询，后台标签页会停更 —— 切走
// 再回来，节点容量还是旧的且无提示。load 是静默形态（hydrate + 后台换）。
useRefreshOnVisible({ refresh: () => load() })
onOnline(() => load())

onMounted(load)
watch(() => cluster.activeCluster, load)

const ready = computed(() => nodes.value.filter((n) => n.status === 'Ready').length)
// 读不到 Pod 数（null）的节点不参与合计：把它当 0 会把「没读到」说成「没 Pod」。
const totalPods = computed(() => nodes.value.reduce((sum, n) => sum + (n.pod_count ?? 0), 0))
const subtitle = computed(() => {
  // 权限被拒时不说节点数量：0 个节点不是「尚无节点」这个事实，
  // 而是没读到这个列表。副标题在这里重复那个假陈述，比什么都不说更糟。
  if (permissionDenied.value) return t('nodes.subtitleDenied')
  const total = nodes.value.length
  if (!total) return t('nodes.subtitleEmpty')
  const pct = Math.round((ready.value / total) * 100)
  return t('nodes.subtitle', { total, ready: ready.value, pods: totalPods.value, pct })
})

// ── 筛选：状态 + 名称搜索 ────────────────────────────────────────────────
//
// 这一页以前一个筛选器都没有：50 个节点的集群里找那个 NotReady 的，只能
// 滚。而「哪个节点没就绪」恰恰是值班时来这一页的理由 —— 顶部那张卡已经
// 写着「2 个没就绪」，却没有任何动作能直接看到它们。
//
// 两个都进 URL（`?status=` / `?q=`）：和 Pod 列表、事件页同一个理由 ——
// 「集群里 worker-07 没就绪」这句话得能复制给同事。
//
// **不改 `ready` / `notReady` / `totalPods` / `subtitle`**：那四个数说的是
// 整个集群。筛选只决定「卡片区显示哪几个」，顶部那三张卡必须继续说集群的
// 事实 —— 否则「筛选出 2 个」会被读成「集群只有 2 个节点」。
const VALID_STATUS = new Set(['all', 'ready', 'notready'])
const statusFilter = computed<string>({
  get() {
    const v = (route.query.status as string | undefined)?.toLowerCase()
    return v && VALID_STATUS.has(v) ? v : 'all'
  },
  set(v) {
    const newQuery = { ...route.query }
    if (v === 'all') delete newQuery.status
    else newQuery.status = v
    router.replace({ query: newQuery })
  },
})

const searchQuery = computed<string>({
  get() {
    return (route.query.q as string) || ''
  },
  set(v) {
    const newQuery = { ...route.query }
    if (v) newQuery.q = v
    else delete newQuery.q
    router.replace({ query: newQuery })
  },
})

/** 搜的是读者会想到的字段：节点名、角色、OS 镜像。 */
function nodeMatchesQuery(n: NodeOut, q: string): boolean {
  if (n.name.toLowerCase().includes(q)) return true
  if ((n.roles ?? []).some((r) => r.toLowerCase().includes(q))) return true
  if ((n.os_image ?? '').toLowerCase().includes(q)) return true
  return false
}

const visibleNodes = computed(() => {
  let list = nodes.value
  if (statusFilter.value === 'ready') list = list.filter((n) => n.status === 'Ready')
  else if (statusFilter.value === 'notready') list = list.filter((n) => n.status !== 'Ready')
  const q = searchQuery.value.trim().toLowerCase()
  if (q) list = list.filter((n) => nodeMatchesQuery(n, q))
  return list
})

/**
 * 状态芯片的选项与计数。
 *
 * 计数必须受**搜索词**约束，不受状态档位约束 —— 芯片的整个作用是「点了会
 * 看到几行」。所以先按搜索词过滤，再数各状态；否则搜「worker」时「没就绪 2」
 * 说的是整个集群，而点了它得到 1 行。
 */
const statusOptions = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  const pool = q ? nodes.value.filter((n) => nodeMatchesQuery(n, q)) : nodes.value
  const readyCount = pool.filter((n) => n.status === 'Ready').length
  return [
    { value: 'all', label: t('nodes.filterAll'), count: pool.length },
    { value: 'ready', label: t('nodes.filterReady'), count: readyCount },
    { value: 'notready', label: t('nodes.filterNotReady'), count: pool.length - readyCount },
    // 计数为 0 的筛选项不渲染（DESIGN.md 的 Don't）。一枚写着「未就绪 0」
    // 的芯片什么也筛不出来，它只是一颗噪音。「全部」永远在 —— 它是退出
    // 筛选的那条路。
  ].filter((o) => o.value === 'all' || o.count > 0)
})

// ponytail: 归一化为同单位，避免 "64322Mi / 128Gi" 视觉对齐问题
const cpuMc = (s: string) => parseCPU(s)
const memMib = (s: string) => parseMemory(s)

// 算 allocatable / capacity 比例，仅作文本标注，不画 bar（没有 metrics-server，
// CPU/内存 bar 无法表达真实使用率，画上去反而误导）。
function allocRatio(alloc: string, cap: string, parser: (s: string) => number): number {
  const total = parser(cap)
  if (!total) return 0
  return Math.round((parser(alloc) / total) * 100)
}

// Pre-parse all the strings once per nodes change — was 2 regex parses per
// node per render before; with 50+ nodes and 4 re-renders per refresh
// that's 400+ useless parse calls. Now O(N) per refresh.
// ── 资源用量（metrics.k8s.io）────────────────────────────────────
//
// **一次请求，不是一节点一个。** 集群快照里带着所有节点的用量，卡片按
// 名字取自己那一份 —— 50 个节点的集群因此是 1 个请求而不是 50 个。
const clusterMetrics = useClusterMetrics(
  computed(() => cluster.activeCluster),
  computed(() => null),
)

/** 节点名 → 它自己的用量。读不到的节点不在表里。 */
const usageByNode = computed(() => {
  const map = new Map<string, NodeMetricsOut>()
  for (const n of clusterMetrics.data.value?.nodes ?? []) map.set(n.node_name, n)
  return map
})

const nodeDisplays = computed(() =>
  visibleNodes.value.map((n) => {
    const cpuAllocMc = cpuMc(n.cpu_allocatable)
    const cpuCapMc = cpuMc(n.cpu_capacity)
    const memAllocMib = memMib(n.memory_allocatable)
    const memCapMib = memMib(n.memory_capacity)
    // 当前用量（metrics.k8s.io）。读不到就是 null —— 不是 0。
    const usage = usageByNode.value.get(n.name)
    return {
      node: n,
      cpu: {
        alloc: formatMillicores(cpuAllocMc),
        cap: formatMillicores(cpuCapMc),
        allocRatio: cpuCapMc ? Math.round((cpuAllocMc / cpuCapMc) * 100) : 0,
      },
      mem: {
        alloc: formatMiB(memAllocMib),
        cap: formatMiB(memCapMib),
        allocRatio: memCapMib ? Math.round((memAllocMib / memCapMib) * 100) : 0,
      },
      usage: usage && usage.readable
        ? {
            cpu: usage.usage.cpu_cores ?? null,
            cpuLimit: usage.usage.cpu_limit_cores ?? null,
            memory: usage.usage.memory_bytes ?? null,
            memoryLimit: usage.usage.memory_limit_bytes ?? null,
          }
        : null,
    }
  }),
)

// ── 判定：后端算，前端读字段 ──────────────────────────────────────
//
// 判定**只有一份**：后端的 `domain/services/node_verdict.py`。
//
// 前端原来自己判（`nodeIssue()` / `podOverloaded()`），而那份实现不会
// 跟着后端走 —— 于是读者在节点页看到的与节点级 AI 通路看到的会是两件
// 事：一个节点在页面上是绿的，模型说它有问题。
//
// 判定维度也从「只有 Ready condition」扩到了：没就绪的**原因**、资源
// 压力、网络、Pod 密度、余量。

/** 严重度格子的颜色 —— 与 Pod 行、病历条、日志行同一套四色。
 *
 * DESIGN.md 的 Verdict Cell Rule：同一个对象的严重度格子在全局只有一种
 * 颜色，不允许某处用胶囊、另一处用圆点。
 */
/**
 * 读不到的维度。
 *
 * **列表可能整个不存在** —— 一个旧版本的后端（还没算判定）就不发这个
 * 字段。模板里直接 `.length` 会让整个节点页崩掉（一张卡渲染失败 = 整页
 * 空白）。这里兜一层：没有就是「没有读不到的维度」。
 */
function unknownDims(n: NodeOut): string[] {
  return n.verdict_unknown_dimensions ?? []
}

function nodeAcuityClass(d: typeof nodeDisplays.value[number]): string {
  // 判定**读后端的**。前端不自己算 —— 算出来的那个不会跟着后端走，
  // 于是读者在节点页看到的与模型看到的会是两件事。
  //
  // 判定字段可能整个不存在（滚动升级时前端比后端新）。那时退回按 status
  // 判断 —— 不是最理想，但比整页崩掉好。
  const tone = d.node.verdict_tone
  if (tone === 'error') return 'bg-error'
  if (tone === 'warning') return 'bg-warning'
  // tone 说 success 但仍有读不到的维度：不是「稳定」—— 落到灰（与其它三页同一个函数）。
  if (unknownDims(d.node).length > 0) return 'bg-muted-foreground/65'
  if (tone) return 'bg-success'
  return d.node.status === 'Ready' ? 'bg-success' : 'bg-error'
}

/**
 * 节点的主要告警 —— 读后端的判定，不再自己判一遍。
 *
 * `verdict_issue` 是判定的**主因**（一个节点只报最严重的那一个），而
 * 告警文案要带上具体的数字与原因。
 */
type Issue =
  | { kind: 'critical'; label: string }
  | { kind: 'warning'; label: string }
  | null

function nodeIssue(d: typeof nodeDisplays.value[number]): Issue {
  const n = d.node
  switch (n.verdict_issue) {
    case 'not_ready':
      return { kind: 'critical', label: t('nodes.issueNotReady') }
    case 'resource_pressure': {
      const which = [
        n.memory_pressure ? t('nodes.pressureMemory') : null,
        n.disk_pressure ? t('nodes.pressureDisk') : null,
        n.pid_pressure ? t('nodes.pressurePid') : null,
      ].filter(Boolean)
      return {
        kind: 'critical',
        label: t('nodes.issueResourcePressure', {
          which: which.length ? which.join(', ') : t('nodes.pressureUnknown'),
        }),
      }
    }
    case 'network':
      return { kind: 'critical', label: t('nodes.issueNetwork') }
    case 'pod_over_capacity':
      return { kind: 'warning', label: t('nodes.issuePodOverCapacity', { count: podOverCount(n) }) }
    case 'not_ready_pods':
      return {
        kind: 'warning',
        label: t('nodes.issueNotReadyPods', { count: n.not_ready_pod_count ?? 0 }),
      }
    default:
      break
  }
  // 没有主因，但余量不多 —— 后端把它算成 warning 而不带主因。
  if (n.verdict_tone === 'warning') {
    const cpu = n.cpu_headroom_pct
    const mem = n.memory_headroom_pct
    if (cpu !== null && cpu !== undefined && cpu < 20) {
      return { kind: 'warning', label: t('nodes.issueCpuHeadroom', { pct: cpu }) }
    }
    if (mem !== null && mem !== undefined && mem < 20) {
      return { kind: 'warning', label: t('nodes.issueMemoryHeadroom', { pct: mem }) }
    }
  }
  return null
}

// 节点上限是集群事实（kubelet --max-pods，取自 allocatable.pods），不是
// 常量。拿不到就没有上限 —— 不编一个 110 再当成事实断言（各集群 30/110/
// 250 不等，「超出上限，调度器会拒绝」在错的数字上就是假事实）。
//
// 百分比由**后端**算（`pod_capacity_pct`）：前端那版把「上限读不到」
// 当成 0% —— 一个关于节点的假事实（读起来像「这个节点一个 Pod 都没有」）。
function podPct(n: NodeOut): number {
  return n.pod_capacity_pct ?? 0
}
function podOverloaded(n: NodeOut): boolean {
  return n.verdict_issue === 'pod_over_capacity'
}
/** 只在 podOverloaded() 为真时进模板 —— 那时上限一定已知。 */
function podOverCount(n: NodeOut): number {
  return (n.pod_count ?? 0) - (n.allocatable_pods ?? 0)
}

/**
 * 节点级提问：把**后端组装的**节点事实交给模型。
 *
 * 事实清单由后端读（`/ai/nodes/context`）—— 前端不拼。前端拼的那份会
 * 与节点页看到的判定对不上，而那正是这个入口的全部意义：读者看到的与
 * 模型看到的是同一件事。
 *
 * 读不到节点事实时**不开面板**：面板一开就是一个「基于事实的提问」，
 * 而事实并不存在 —— 那会让模型凭节点名编。界面直接说读不到。
 */
const nodeAiError = ref<string | null>(null)
const nodeAiLoading = ref(false)

async function askAiAboutNode(n: NodeOut): Promise<void> {
  nodeAiError.value = null
  nodeAiLoading.value = true
  try {
    const ctx = await aiApi.nodeContext(cluster.activeCluster, n.name)
    const unreadable = ctx.unavailable_summary ?? []
    if (ctx.total_nodes === null || ctx.focus_missing) {
      // 读不到节点列表（或聚焦节点不在列表里）—— 不开面板。
      nodeAiError.value = unreadable.length
        ? unreadable.join('; ')
        : t('nodes.aiUnavailable')
      return
    }
    const notReady = ctx.not_ready_nodes
    ai.openNode({
      kind: 'node',
      namespace: '',
      name: n.name,
      question: notReady
        ? t('nodes.aiQuestionNotReady', { count: notReady })
        : t('nodes.aiQuestionGeneral'),
      logContent: '',
      // 后端读出来的**核实过的**事实，不是调用者自带的文本。
      context: ctx.prompt,
      contextIsUserSupplied: false,
      contextSummary: t('nodes.aiSummary', {
        total: ctx.total_nodes ?? '—',
        ready: ctx.ready_nodes ?? '—',
        notReady: ctx.not_ready_nodes ?? '—',
      }),
      scope: `nodes=${ctx.total_nodes ?? 'unreadable'} focus=${n.name}`,
    })
  } catch (e: any) {
    nodeAiError.value = e?.response?.data?.detail?.message
      ?? e?.response?.data?.detail
      ?? t('nodes.aiUnavailable')
  } finally {
    nodeAiLoading.value = false
  }
}
// ponytail: 仅 Pod 利用率有真实数据（pod_count / allocatable_pods），保留 bar；
// CPU/内存没有 metrics-server，画 bar 反而误导用户以为在展示使用率。
</script>

<template>
  <div class="space-y-5">
    <PageHeader :title="t('route.nodes')" :subtitle="subtitle">
      <template #actions>
        <span
          v-if="stale.visible()"
          class="text-xs text-warning"
          role="status"
          aria-live="polite"
        >{{ stale.failure() }} · {{ stale.age() }}</span>
        <Button variant="outline" size="sm" :loading="loading" @click="load" :aria-label="t('nodes.refresh')">
          <template #icon>
            <RefreshCw :size="14" :stroke-width="1.75" />
          </template>
          {{ t('nodes.refresh') }}
        </Button>
      </template>
    </PageHeader>

    <!--
      筛选：状态 + 名称搜索。
      这一页以前一个筛选器都没有 —— 50 个节点的集群里找那个 NotReady 的只能
      滚，而顶部那张卡已经写着「2 个没就绪」却没有任何动作能直接看到它们。

      没权限读的时候不显示：每个计数都从一份没读到的数据算出来。

      **不能放进下面那个 `v-if` / `v-else-if` 链里** —— 一个独立的 `v-if` 会把
      链打断，后面的卡片区和空态全部变成不可达（实测：卡片区消失，只剩
      筛选条和顶部统计）。
    -->
    <div
      v-if="!permissionDenied && !error && nodes.length"
      class="flex flex-wrap items-center gap-2"
      role="search"
      :aria-label="t('nodes.filtersLabel')"
    >
      <div class="glass-toolbar inline-flex items-center rounded-md border" role="group" :aria-label="t('nodes.filterByStatus')">
        <button
          v-for="opt in statusOptions"
          :key="opt.value"
          type="button"
          :aria-pressed="statusFilter === opt.value"
          :class="cn(
            'inline-flex items-center gap-2 h-8 px-3 text-xs font-medium transition-colors ease-app dur-fast first:rounded-l-md last:rounded-r-md',
            'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background',
            statusFilter === opt.value
              ? 'bg-foreground text-background dark:bg-accent dark:text-accent-foreground'
              : 'glass-chip text-muted-foreground hover:bg-state-hover',
          )"
          @click="statusFilter = opt.value"
        >
          <span>{{ opt.label }}</span>
          <span :class="cn(
            'tabular-nums text-xs px-1.5 py-0.5 rounded-sm',
            statusFilter === opt.value ? 'bg-background/20' : 'bg-muted text-muted-foreground',
          )">{{ opt.count }}</span>
        </button>
      </div>
      <div class="relative min-w-[180px] flex-1 max-w-xs">
        <Search :size="14" class="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground pointer-events-none" :stroke-width="1.75" aria-hidden="true" />
        <Input
          variant="glass"
          :model-value="searchQuery"
          @update:model-value="(v) => (searchQuery = String(v))"
          :placeholder="t('nodes.searchPlaceholder')"
          :aria-label="t('nodes.searchLabel')"
          class="pl-8 pr-8 h-8 text-xs coarse:h-9"
        />
        <!-- 24×24 的真实盒子（WCAG 2.5.8），不是裸图标。 -->
        <button
          v-if="searchQuery"
          type="button"
          class="absolute right-0.5 top-1/2 -translate-y-1/2 inline-flex size-6 items-center justify-center rounded-sm text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          :aria-label="t('nodes.clearSearch')"
          @click="searchQuery = ''"
        >
          <X :size="14" :stroke-width="1.75" />
        </button>
      </div>
    </div>

    <!--
      权限不足是它自己的一种状态，不是「加载失败」：重试不会授予权限，
      而「没有节点」是一个关于集群的错误事实。两者分开说。

      与 Pod 列表 / 事件页共用同一个组件——同一件事，三处说法必须一致。
      这里换成了节点特有的那套文案（被裁的是 nodes 资源，不是泛泛的
      「没权限」）。
    -->
    <PermissionDenied
      v-if="permissionDenied"
      :permission="errorPermission"
      :title="t('nodes.permissionTitle')"
      :description="t('nodes.permissionDescription')"
      :hint="t('nodes.permissionHint')"
    />

    <!--
      错误页只在**屏幕上没有节点**时出现。有节点时刷新失败不换成错误页：
      旧数据仍然有价值，只需要标清它有多旧。
    -->
    <ErrorState v-else-if="error && !nodes.length" :message="error" @retry="load" />

    <!--
      节点卡片画廊。

      名字是身份：**完整，不截断** —— 两张卡的名字曾经都截断成
      `izuf61fgelb6a8mse0avp…`，而真实名字只差最后一个字符（行列表版修对
      的这件事在卡片里同样成立：`break-all` 换行不丢字）。判定仍然由严重度
      格子 + 芯片说（Verdict Cell Rule）。卡片尺寸 `auto-fill minmax(300px)`：
      四个节点一行放得下，1024 以下照旧换行，不留三列网格的空洞。
    -->
    <div
      v-else-if="nodeDisplays.length"
      class="grid grid-cols-[repeat(auto-fill,minmax(300px,1fr))] gap-4"
    >
      <Card
        v-for="d in nodeDisplays"
        :key="d.node.name"
        variant="glass"
        class="p-0 overflow-hidden transition-colors ease-app dur-fast hover:border-foreground/20"
      >
        <CardContent class="p-5 space-y-4">
          <!-- 名字独占第一行（完整不截断）；状态与提问放第二行，别把 20 字符
               的主机名挤成两行、留下孤零零的一两个字母。 -->
          <div class="space-y-2">
            <div class="flex items-center gap-2 min-w-0">
              <span class="acuity-cell shrink-0" :class="nodeAcuityClass(d)" aria-hidden="true" />
              <h2 class="text-base font-semibold font-mono text-foreground break-all" :title="d.node.name">{{ d.node.name }}</h2>
            </div>
            <div class="flex items-center gap-1.5">
              <StatusChip
                :tone="d.node.status === 'Ready' ? 'success' : 'error'"
                :label="d.node.status"
                dot
              />
              <!--
                节点级提问的入口。

                它出现在**每一张**节点卡上，而不只是有问题的那些 ——
                「这个节点正常吗」是一个正当的问题，而只在坏节点上放按钮
                会让读者以为 AI 只能用来诊断故障。
              -->
              <button
                type="button"
                class="inline-flex items-center justify-center h-6 w-6 rounded-md text-muted-foreground hover:text-foreground hover:bg-muted transition-colors ease-app dur-fast focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 focus-visible:ring-offset-background"
                :aria-label="t('nodes.askAiAbout', { name: d.node.name })"
                :title="t('nodes.askAiAbout', { name: d.node.name })"
                :disabled="nodeAiLoading"
                @click="askAiAboutNode(d.node)"
              >
                <Bot :size="14" :stroke-width="1.75" />
              </button>
            </div>
          </div>

          <!--
            节点事实读不到时说了再说。

            读不到节点事实就不能提问 —— 而「不能提问」必须写成一句话，
            不能是一个哑掉的按钮。
          -->
          <p v-if="nodeAiError" class="text-xs text-warning" role="status">
            {{ nodeAiError }}
          </p>

          <!-- 有事要说就出声：判定芯片（同一套 StatusChip，同一套 chip.ts）。 -->
          <div v-if="nodeIssue(d)" class="flex flex-wrap items-center gap-2">
            <StatusChip
              :tone="nodeIssue(d)!.kind === 'critical' ? 'error' : 'warning'"
              :label="nodeIssue(d)!.label"
            />
          </div>

          <!--
            读不到的维度。这些**不是**「健康的维度」—— 不说出来，读者会把
            「没读到」当成「没问题」。

            它**不在**上面那个判定芯片里：一个读不到任何维度的节点没有
            「主因」可说（判定是 success），而那恰恰是最需要说「读不到」
            的场合 —— 什么都不说 = 一切正常。
          -->
          <div
            v-if="unknownDims(d.node).length"
            class="flex items-center gap-2"
          >
            <span
              class="text-xs text-muted-foreground"
              :title="t('nodes.unreadableDimsTitle', { dims: unknownDims(d.node).join(', ') })"
            >{{ t('nodes.unreadableDims', { count: unknownDims(d.node).length }) }}</span>
          </div>

          <!-- 没就绪的**原因**：kubelet 给的原话。判定只看 Ready condition
               时这一句是没有的，而它恰恰是读者真正想知道的。 -->
          <div
            v-if="d.node.status !== 'Ready' && (d.node.not_ready_reason || d.node.not_ready_message)"
            class="rounded-md border border-error-border bg-error-bg px-2.5 py-2 text-xs space-y-0.5"
          >
            <p v-if="d.node.not_ready_reason" class="font-mono text-foreground">
              {{ t('nodes.notReadyReason', { reason: d.node.not_ready_reason }) }}
            </p>
            <p v-if="d.node.not_ready_message" class="text-muted-foreground break-words">
              {{ d.node.not_ready_message }}
            </p>
          </div>

          <div class="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
            <span v-if="d.node.roles.length" class="font-mono whitespace-nowrap">{{ d.node.roles.join(', ') }}</span>
            <span v-if="d.node.roles.length" class="opacity-30" aria-hidden="true">·</span>
            <!-- 后端给的就是 kubelet 的原样字符串（v1.29.9），模板不再加 v。 -->
            <span class="font-mono whitespace-nowrap">{{ d.node.kubelet_version }}</span>
            <span class="opacity-30" aria-hidden="true">·</span>
            <span class="tabular-nums whitespace-nowrap">{{ d.node.age ?? '—' }}</span>
          </div>

          <!-- Pod 数：核心指标。上限是集群事实（allocatable.pods），拿不到就不编。 -->
          <div>
            <div class="flex items-center gap-1.5 text-xs text-muted-foreground">
              <Box :size="12" :stroke-width="1.75" aria-hidden="true" />
              Pods
              <span class="text-xs">{{ t('nodes.podsRunning') }}</span>
            </div>
            <div class="mt-1 flex items-baseline gap-2">
              <span
                :class="cn(
                  'text-3xl font-bold tabular-nums leading-none',
                  podOverloaded(d.node) ? 'text-warning' : 'text-foreground',
                )"
              >
                {{ d.node.pod_count ?? t('nodes.podCountUnreadable') }}<span
                  v-if="d.node.allocatable_pods"
                  class="text-base text-muted-foreground font-normal"
                  :title="t('nodes.podCapTitle', { max: d.node.allocatable_pods })"
                > / {{ d.node.allocatable_pods }} {{ t('nodes.podCap') }}</span>
              </span>
            </div>
            <div v-if="podOverloaded(d.node)" class="mt-1 text-xs text-warning">
              {{ t('nodes.podOverCap', { count: podOverCount(d.node) }) }}
            </div>
            <div v-if="d.node.allocatable_pods" class="mt-2 h-1 bg-muted rounded-full overflow-hidden">
              <div
                :class="cn(
                  // 正常容量走中性灰，超限走琥珀 —— 正常的那根不该是全页最重的形状。
                  'h-full rounded-full transition-[width] ease-app dur-base',
                  podOverloaded(d.node) ? 'bg-warning' : 'bg-muted-foreground/40',
                )"
                :style="{ width: `${podPct(d.node)}%` }"
              />
            </div>
          </div>

          <!-- 规格表：一个数字，不摆「可分配/总」—— X/Y 会被读成使用率。 -->
          <div class="pt-3 border-t border-border space-y-2">
            <div class="flex items-center gap-2 text-xs">
              <Cpu :size="12" :stroke-width="1.75" class="text-muted-foreground shrink-0" aria-hidden="true" />
              <span class="text-muted-foreground w-14 shrink-0">CPU</span>
              <span class="ml-auto font-mono tabular-nums">{{ d.cpu.cap }}</span>
            </div>
            <div class="flex items-center gap-2 text-xs">
              <MemoryStick :size="12" :stroke-width="1.75" class="text-muted-foreground shrink-0" aria-hidden="true" />
              <span class="text-muted-foreground w-14 shrink-0">{{ t('nodes.memory') }}</span>
              <span class="ml-auto font-mono tabular-nums">{{ d.mem.cap }}</span>
            </div>
          </div>

          <!--
            当前用量（metrics.k8s.io）。与上面那张规格表是**两件事**：
            上面是「这个节点有多大」，这里是「它现在占了多少」。
            混在一张表里，读者会把「16 核」读成「用了 16 核」。

            用摘要不用图表：节点页是卡片网格，50 个节点就是 50 个 canvas，
            而一个节点的用量是一个数加一个比例 —— 摘要直接写出来更省。
            要比多个节点时看 Overview 的对比图。
          -->
          <div
            v-if="d.usage"
            class="pt-3 border-t border-border"
          >
            <p class="text-xs text-muted-foreground mb-1.5">{{ t('metrics.nodeUsage') }}</p>
            <UsageSummary
              :cpu="d.usage.cpu"
              :cpu-limit="d.usage.cpuLimit"
              :memory="d.usage.memory"
              :memory-limit="d.usage.memoryLimit"
            />
          </div>
        </CardContent>
      </Card>
    </div>

    <LoadingState v-else-if="!nodes.length && loading" :message="t('nodes.loading')" />
    <!--
      筛选无匹配**不是**「集群里没有节点」—— 后者是关于集群的一句假事实。
      所以它有自己的分支，并给出「清空筛选」这个出口。
    -->
    <EmptyState
      v-else-if="nodes.length && !nodeDisplays.length"
      :title="t('nodes.emptyFilteredTitle')"
      :description="t('nodes.emptyFilteredDescription', { total: nodes.length })"
    >
      <template #action>
        <Button variant="outline" size="sm" @click="statusFilter = 'all'; searchQuery = ''">
          {{ t('nodes.clearFilters') }}
        </Button>
      </template>
    </EmptyState>
    <EmptyState v-else :title="t('nodes.emptyTitle')" :description="t('nodes.emptyDescription')">
      <template #icon>
        <Server :size="32" :stroke-width="1.5" class="text-muted-foreground" />
      </template>
    </EmptyState>
  </div>
</template>
