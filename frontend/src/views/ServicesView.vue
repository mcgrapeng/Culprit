<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { RefreshCw, Network, Search, X } from '@lucide/vue'
import PageHeader from '@/components/common/PageHeader.vue'
import LoadingState from '@/components/common/LoadingState.vue'
import ErrorState from '@/components/common/ErrorState.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import StatusChip from '@/components/common/StatusChip.vue'
import PermissionDenied from '@/components/common/PermissionDenied.vue'
import ResourceAskAiButton from '@/components/ai/ResourceAskAiButton.vue'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { motion } from 'motion-v'
import { useLiftMotion } from '@/composables/useLiftMotion'
import { cn } from '@/lib/utils'
import { servicesApi } from '@/api/endpoints'
import { useClusterStore } from '@/stores/cluster'
import { useCachedFetch } from '@/composables/useCachedFetch'
import { useRefreshOnVisible } from '@/composables/useRefreshOnVisible'
import { onOnline } from '@/composables/useOnline'
import { useStaleNotice } from '@/composables/useStaleNotice'
import type { ServiceListOut, ServiceOut } from '@/api/types'

const cluster = useClusterStore()
const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const { hover: liftHover, transition: liftTransition } = useLiftMotion()

const list = ref<ServiceListOut | null>(null)
const loading = ref(true)
const error = ref<string | null>(null)
const errorStatus = ref<number | null>(null)
const errorPermission = ref<string | null>(null)
const stale = useStaleNotice()

/**
 * 这一页的**全部**筛选与排序走后端：`/services` 收 `status` / `search` /
 * `sort` / `dir`，返回筛过的 items 加一份分面计数。
 *
 * 不在前端再筛一遍：分面的数字必须是「点了会看到几行」，前端自己数就会
 * 与后端判定的桶对不上（Pod 页为此已经把判定挪到后端）。
 */
const fetchHandle = useCachedFetch<ServiceListOut | null>({
  key: '',
  fetcher: () => servicesApi.list({
    cluster: cluster.activeCluster,
    namespace: cluster.activeNamespace,
    status: statusFilter.value,
    search: searchQuery.value || undefined,
    sort: sortKey.value,
    dir: sortDir.value,
  }),
  data: list,
  loading,
  error,
  errorStatus,
  errorPermission,
  errorFallback: t('state.error'),
  ttlMs: 30_000,
})

/** 403 = Service 列表被访问控制裁掉了，不是「集群没有 Service」。 */
const permissionDenied = computed(() => errorStatus.value === 403)

const items = computed<ServiceOut[]>(() => list.value?.items ?? [])
const facets = computed(() => list.value?.facets ?? { all: 0, error: 0, warning: 0, ok: 0 })
const scopeTotal = computed(() => list.value?.scope_total ?? 0)

async function load() {
  if (!cluster.activeCluster) return
  fetchHandle.rekey(
    `services:${cluster.activeCluster}:${cluster.activeNamespace ?? ''}:`
    + `${statusFilter.value}:${searchQuery.value}:${sortKey.value}:${sortDir.value}`,
  )
  stale.reset()
  fetchHandle.hydrateFromCache()
  if (items.value.length > 0) {
    stale.markLoadedAt(fetchHandle.loadedAt.value || Date.now())
  }
  const ok = await fetchHandle.load()
  if (ok) stale.markLoaded()
  else if (items.value.length > 0) stale.markFailed(error.value)
}

useRefreshOnVisible({ refresh: () => load() })
onOnline(() => load())
onMounted(load)
watch(() => cluster.activeCluster, load)
watch(() => cluster.activeNamespace, load)

// ── URL 里的状态（与 Pod 列表 / 节点页 / 事件页同一套理由）─────────────
//
// 「web 这个 Service 后面没有就绪地址」这句话得能复制给同事。
const VALID_STATUS = new Set(['all', 'error', 'warning', 'ok', 'no_endpoints', 'no_ports', 'endpoints_unreadable', 'single_endpoint'])
const statusFilter = computed<string>({
  get() {
    const v = (route.query.status as string | undefined)
    return v && VALID_STATUS.has(v) ? v : 'all'
  },
  set(v) {
    const q = { ...route.query }
    if (v === 'all') delete q.status
    else q.status = v
    router.replace({ query: q })
  },
})

const searchQuery = computed<string>({
  get() { return (route.query.q as string) || '' },
  set(v) {
    const q = { ...route.query }
    if (v) q.q = v
    else delete q.q
    router.replace({ query: q })
  },
})

const sortKey = computed<string>(() => (route.query.sort as string) || 'name')

const sortDir = computed<'asc' | 'desc'>(() => (route.query.dir === 'desc' ? 'desc' : 'asc'))

/**
 * 切换排序列。
 *
 * **一次 replace 写入 sort 与 dir 两个字段。** 分两次（先 sortKey 再 sortDir）
 * 时，两个 setter 各自读 `route.query` —— `router.replace` 是异步的，第二次
 * 读到的还是旧 query，于是把刚写进去的 `sort` 抹掉，URL 回到默认排序。
 * 点另一列时页面看起来「没反应」，实际是那一次写入被自己覆盖了。
 */
function toggleSort(key: string) {
  const dir = sortKey.value === key ? (sortDir.value === 'asc' ? 'desc' : 'asc') : 'asc'
  const q = { ...route.query }
  if (key === 'name') delete q.sort
  else q.sort = key
  if (dir === 'asc') delete q.dir
  else q.dir = dir
  router.replace({ query: q })
}

// ── 筛选 / 搜索 / 排序变化时要重新拉（这一页的筛选在后端）─────────────
//
// **少了这三行就是真 bug**：`statusFilter` / `searchQuery` / `sortKey` /
// `sortDir` 是从 `route.query` 读的，点一下芯片只改了 URL，没有任何东西
// 会去重新请求 —— 表还是 260 行，而 URL 写着 `?status=error`。
// （实测发现：点了「不通」后表格纹丝不动。）
//
// 用 `flush: 'post'`：这些 computed 依赖 route.query，而 router.replace
// 是异步的 —— 默认的 pre 冲刷时新值还没落到 route 上。
watch(
  () => [statusFilter.value, searchQuery.value, sortKey.value, sortDir.value],
  () => { void load() },
  { flush: 'post' },
)

// ── 判定：后端算，前端读字段 ────────────────────────────────────────────
//
// 判定**只有一份**：后端的 `domain/services/service_verdict.py`。前端不再
// 自己判一遍 —— 与 Pod、节点页同一个理由。

/** 严重度格子的颜色 —— 与 Pod 行、节点卡同一套四色。 */
function acuityClass(s: ServiceOut): string {
  // 单就绪地址能用、只是无冗余：advisory，不是 warning（后端也归 ok）。
  if (s.verdict_issue === 'single_endpoint') return 'bg-success'
  if (s.verdict_tone === 'error') return 'bg-error'
  if (s.verdict_tone === 'warning') return 'bg-warning'
  return 'bg-success'
}

/** 读不到的维度。列表可能整个不存在（旧后端）—— 兜一层，别让整页崩掉。 */
function unknownDims(s: ServiceOut): string[] {
  return s.verdict_unknown_dimensions ?? []
}

/**
 * 主要告警 —— 读后端的判定。
 *
 * 告警文案要带上具体的数字：读者看到「后面没有就绪地址」时想知道的是
 * 「那到底有几个没就绪的」。
 */
type Issue = { kind: 'critical' | 'warning'; label: string } | null

function serviceIssue(s: ServiceOut): Issue {
  switch (s.verdict_issue) {
    case 'no_endpoints':
      return {
        kind: 'critical',
        label: s.not_ready_endpoint_count
          ? t('services.issueNoEndpointsWithNotReady', { count: s.not_ready_endpoint_count })
          : t('services.issueNoEndpoints'),
      }
    case 'no_ports':
      return { kind: 'critical', label: t('services.issueNoPorts') }
    case 'endpoints_unreadable':
      return { kind: 'warning', label: t('services.issueEndpointsUnreadable') }
    default:
      // single_endpoint 是 advisory：地址数本身已经显示「1」，不再每行
      // 重复一枚芯片；悬停地址数可看无冗余说明。
      return null
  }
}

/**
 * Endpoints 那一格。
 *
 * **`endpoint_count` 是 null 时显示「读不到」，不是 0。** 这是这一页最
 * 要紧的一件事：「后面没有地址」是关于集群的事实，「我们没读到」是关于
 * 权限的事实。把它渲染成「0」会让读者去改一个本来就对的 selector。
 */
function endpointsLabel(s: ServiceOut): string {
  if (s.endpoint_count === null || s.endpoint_count === undefined) {
    return t('services.endpointsUnreadable')
  }
  return String(s.endpoint_count)
}

const hasEndpointsUnreadable = computed(() =>
  items.value.some((s) => s.endpoint_count === null || s.endpoint_count === undefined),
)

/** 分面芯片的选项与计数。计数为 0 的不渲染（DESIGN.md 的 Don't）。 */
const statusOptions = computed(() => {
  const f = facets.value
  return [
    { value: 'all', label: t('services.filterAll'), count: f.all ?? 0 },
    { value: 'error', label: t('services.filterError'), count: f.error ?? 0 },
    { value: 'warning', label: t('services.filterWarning'), count: f.warning ?? 0 },
    { value: 'ok', label: t('services.filterOk'), count: f.ok ?? 0 },
  ].filter((o) => o.value === 'all' || o.count > 0)
})

const subtitle = computed(() => {
  if (permissionDenied.value) return t('services.subtitleDenied')
  const total = scopeTotal.value
  if (!total) return t('services.subtitleEmpty')
  // `scope_total` 是**搜索前**的范围总数，而 `facets` 是在搜索之后算的。
  // 搜索命中更少时把两个数并排说出来 —— 否则「260 个 Service · 2 个不通」
  // 里那个 2 只属于搜索命中的那几条，与 260 不是一个集合。
  const shown = facets.value.all ?? total
  const bad = facets.value.error ?? 0
  if (shown !== total) {
    return bad
      ? t('services.subtitleFilteredWithIssues', { shown, total, count: bad })
      : t('services.subtitleFiltered', { shown, total })
  }
  return bad
    ? t('services.subtitleWithIssues', { total, count: bad })
    : t('services.subtitle', { total })
})

function clearFilters() {
  statusFilter.value = 'all'
  searchQuery.value = ''
}
</script>

<template>
  <div class="space-y-5">
    <PageHeader :title="t('route.services')" :subtitle="subtitle">
      <template #actions>
        <span
          v-if="stale.visible()"
          class="text-xs text-warning"
          role="status"
          aria-live="polite"
        >{{ stale.failure() }} · {{ stale.age() }}</span>
        <Button variant="outline" size="sm" :loading="loading" @click="load" :aria-label="t('services.refresh')">
          <template #icon>
            <RefreshCw :size="14" :stroke-width="1.75" />
          </template>
          {{ t('services.refresh') }}
        </Button>
      </template>
    </PageHeader>

    <!-- 筛选：状态 + 搜索。没权限读的时候不显示（每个计数都从没读到的数据算的）。 -->
    <div
      v-if="!permissionDenied && !error && scopeTotal"
      class="flex flex-wrap items-center gap-2"
      role="search"
      :aria-label="t('services.filtersLabel')"
    >
      <div class="glass-toolbar inline-flex items-center rounded-md border" role="group" :aria-label="t('services.filterByStatus')">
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
          :placeholder="t('services.searchPlaceholder')"
          :aria-label="t('services.searchLabel')"
          class="pl-8 pr-8 h-8 text-xs coarse:h-9"
        />
        <button
          v-if="searchQuery"
          type="button"
          class="absolute right-0.5 top-1/2 -translate-y-1/2 inline-flex size-6 items-center justify-center rounded-sm text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          :aria-label="t('services.clearSearch')"
          @click="searchQuery = ''"
        >
          <X :size="14" :stroke-width="1.75" />
        </button>
      </div>
    </div>

    <PermissionDenied
      v-if="permissionDenied"
      :permission="errorPermission"
      :title="t('services.permissionTitle')"
      :description="t('services.permissionDescription')"
      :hint="t('services.permissionHint')"
    />

    <ErrorState v-else-if="error && !items.length" :message="error" @retry="load" />

    <div v-else-if="items.length" class="space-y-2">
      <!--
        「读不到 Endpoints」的页级提示。
        一页里只要有一行读不到，这件事就值得说一次 —— 它不是一个中性的
        未知，而是「这一页的判定有前提没满足」。
      -->
      <p v-if="hasEndpointsUnreadable" class="text-xs text-warning" role="status">
        {{ t('services.endpointsUnreadableNotice') }}
      </p>

      <motion.div
        :while-hover="liftHover"
        :transition="liftTransition"
        class="rounded-card border border-border bg-card overflow-hidden transition-[border-color,box-shadow] duration-200 ease-app hover:border-foreground/15 hover:shadow-md"
      >
        <!-- 窄屏下表格不裁列：横向滚动容器放在卡片内部，圆角裁切留在外层。 -->
        <div class="overflow-x-auto scroll-x-hint">
        <table class="w-full min-w-[40rem] text-xs">
          <thead class="bg-muted/40 text-muted-foreground">
            <tr>
              <th class="w-8 px-3 py-2" aria-hidden="true"></th>
              <th class="text-left px-3 py-2 font-medium">
                <button type="button" class="hover:text-foreground" @click="toggleSort('name')">
                  {{ t('services.colName') }}
                  <span v-if="sortKey === 'name'" aria-hidden="true">{{ sortDir === 'asc' ? '↑' : '↓' }}</span>
                </button>
              </th>
              <th class="text-left px-3 py-2 font-medium">{{ t('services.colNamespace') }}</th>
              <th class="text-left px-3 py-2 font-medium">{{ t('services.colType') }}</th>
              <th class="text-left px-3 py-2 font-medium">{{ t('services.colClusterIp') }}</th>
              <th class="text-left px-3 py-2 font-medium">
                <button type="button" class="hover:text-foreground" @click="toggleSort('endpoints')">
                  {{ t('services.colEndpoints') }}
                  <span v-if="sortKey === 'endpoints'" aria-hidden="true">{{ sortDir === 'asc' ? '↑' : '↓' }}</span>
                </button>
              </th>
              <th class="text-left px-3 py-2 font-medium">{{ t('services.colPorts') }}</th>
              <th class="text-left px-3 py-2 font-medium">{{ t('services.colAge') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="s in items"
              :key="`${s.namespace}/${s.name}`"
              class="border-t border-border hover:bg-state-hover transition-colors ease-app dur-fast"
            >
              <td class="px-3 py-2">
                <span class="acuity-cell" :class="acuityClass(s)" :title="s.verdict_issue ?? t('services.healthy')" />
              </td>
              <td class="px-3 py-2">
                <div class="flex flex-wrap items-center gap-1.5">
                  <span class="font-mono text-foreground break-all">{{ s.name }}</span>
                  <StatusChip
                    v-if="serviceIssue(s)"
                    :tone="serviceIssue(s)!.kind === 'critical' ? 'error' : 'warning'"
                    :label="serviceIssue(s)!.label"
                  />
                </div>
                <!-- 读不到的维度：不是「健康的维度」。不说出来，读者会把没读到当成没问题。 -->
                <p v-if="unknownDims(s).length" class="text-muted-foreground mt-0.5">
                  {{ t('services.unreadableDims', { dims: unknownDims(s).join(', ') }) }}
                </p>
                <!-- 读 Endpoints 失败的原因：读者要知道是权限还是接口挂了。 -->
                <p v-if="s.endpoints_error" class="text-muted-foreground mt-0.5 font-mono">
                  {{ s.endpoints_error }}
                </p>
              </td>
              <td class="px-3 py-2 text-muted-foreground">{{ s.namespace }}</td>
              <td class="px-3 py-2 font-mono text-muted-foreground">{{ s.type }}</td>
              <td class="px-3 py-2 font-mono text-muted-foreground">{{ s.cluster_ip ?? '—' }}</td>
              <td class="px-3 py-2">
                <span
                  :class="cn(
                    'tabular-nums',
                    s.endpoint_count === null || s.endpoint_count === undefined
                      ? 'text-warning'
                      : s.endpoint_count === 0
                        ? 'text-error font-semibold'
                        : 'text-foreground',
                  )"
                  :title="s.verdict_issue === 'single_endpoint' ? t('services.issueSingleEndpoint') : undefined"
                >{{ endpointsLabel(s) }}</span>
              </td>
              <td class="px-3 py-2 font-mono text-muted-foreground">
                <span v-for="(p, i) in s.ports" :key="i" class="whitespace-nowrap">
                  {{ p.port }}/{{ p.protocol }}<span v-if="p.node_port"> ({{ p.node_port }})</span>
                </span>
              </td>
              <td class="px-3 py-2 text-muted-foreground">
                <span class="inline-flex items-center gap-2">
                  <span class="tabular-nums">{{ s.age ?? '—' }}</span>
                  <ResourceAskAiButton kind="Service" :namespace="s.namespace" :name="s.name" />
                </span>
              </td>
            </tr>
          </tbody>
        </table>
        </div>
      </motion.div>
    </div>

    <LoadingState v-else-if="loading && !list" :message="t('services.loading')" />

    <!-- 筛选无匹配 ≠ 「集群里没有 Service」—— 后者是关于集群的一句假事实。 -->
    <EmptyState
      v-else-if="scopeTotal && !items.length"
      :title="t('services.emptyFilteredTitle')"
      :description="t('services.emptyFilteredDescription', { total: scopeTotal })"
    >
      <template #action>
        <Button variant="outline" size="sm" @click="clearFilters">
          {{ t('services.clearFilters') }}
        </Button>
      </template>
    </EmptyState>
    <EmptyState v-else :title="t('services.emptyTitle')" :description="t('services.emptyDescription')">
      <template #icon>
        <Network :size="32" :stroke-width="1.5" class="text-muted-foreground" />
      </template>
    </EmptyState>
  </div>
</template>
