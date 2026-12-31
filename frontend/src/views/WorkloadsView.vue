<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { RefreshCw, Boxes, Search, X } from '@lucide/vue'
import PageHeader from '@/components/common/PageHeader.vue'
import LoadingState from '@/components/common/LoadingState.vue'
import ErrorState from '@/components/common/ErrorState.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import StatusChip from '@/components/common/StatusChip.vue'
import PermissionDenied from '@/components/common/PermissionDenied.vue'
import ResourceAskAiButton from '@/components/ai/ResourceAskAiButton.vue'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'
import { workloadsApi } from '@/api/endpoints'
import { useClusterStore } from '@/stores/cluster'
import { useCachedFetch } from '@/composables/useCachedFetch'
import { useRefreshOnVisible } from '@/composables/useRefreshOnVisible'
import { onOnline } from '@/composables/useOnline'
import { useStaleNotice } from '@/composables/useStaleNotice'
import type { WorkloadListOut, WorkloadOut } from '@/api/types'

const cluster = useClusterStore()
const { t } = useI18n()
const route = useRoute()
const router = useRouter()

const list = ref<WorkloadListOut | null>(null)
const loading = ref(true)
const error = ref<string | null>(null)
const errorStatus = ref<number | null>(null)
const errorPermission = ref<string | null>(null)
const stale = useStaleNotice()

/**
 * 这一页的筛选与排序全走后端，与 Service 页同一套：`/workloads` 收
 * `kind` / `status` / `search` / `sort` / `dir`，回筛过的 items 加分面计数。
 *
 * 分面在前端算就会和后端的判定桶对不上 —— 那是同一个事实的两个答案。
 */
const fetchHandle = useCachedFetch<WorkloadListOut | null>({
  key: '',
  fetcher: () => workloadsApi.list({
    cluster: cluster.activeCluster,
    namespace: cluster.activeNamespace,
    kind: kind.value,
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

/** 403 = 工作负载列表被访问控制裁掉了，不是「集群没有 Deployment」。 */
const permissionDenied = computed(() => errorStatus.value === 403)

const items = computed<WorkloadOut[]>(() => list.value?.items ?? [])
const facets = computed(() => list.value?.facets ?? { all: 0, error: 0, warning: 0, ok: 0 })
const scopeTotal = computed(() => list.value?.scope_total ?? 0)

async function load() {
  if (!cluster.activeCluster) return
  fetchHandle.rekey(
    `workloads:${cluster.activeCluster}:${cluster.activeNamespace ?? ''}:`
    + `${kind.value}:${statusFilter.value}:${searchQuery.value}:${sortKey.value}:${sortDir.value}`,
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

// ── URL 里的状态（与 Service / Pod / 事件页同一套理由）────────────────
//
// 「这个 Deployment 一个就绪副本都没有」得能复制给同事。
const KINDS = ['Deployment', 'StatefulSet', 'DaemonSet', 'ReplicaSet'] as const
const VALID_STATUS = new Set([
  'all', 'error', 'warning', 'ok',
  'none_ready', 'partial_ready', 'update_stalled', 'progress_deadline_exceeded', 'replicas_unreadable',
])

const kind = computed<string>({
  get() {
    const v = route.query.kind as string | undefined
    return v && (KINDS as readonly string[]).includes(v) ? v : 'Deployment'
  },
  set(v) {
    const q = { ...route.query }
    // Deployment 是缺省值 —— 写进 URL 只是噪音，与其它页的「缺省不写」一致。
    if (v === 'Deployment') delete q.kind
    else q.kind = v
    router.replace({ query: q })
  },
})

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
 * **一次 replace 写入 sort 与 dir 两个字段。** 分两次时两个 setter 各自读
 * `route.query` —— `router.replace` 是异步的，第二次读到的还是旧 query，
 * 会把刚写进去的 `sort` 抹掉（点另一列看起来没反应）。见 ServicesView 同处。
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

// ── 筛选 / 搜索 / 排序 / kind 变化时要重新拉（筛选在后端）─────────────
//
// 与 Service 页同一个坑：这些 computed 从 route.query 读，改 URL 本身不会
// 触发任何重取。少了这个 watch，点 kind 切页或点状态芯片后表格纹丝不动。
// `flush: 'post'` —— router.replace 是异步的，pre 冲刷时新值还没落到 route。
watch(
  () => [kind.value, statusFilter.value, searchQuery.value, sortKey.value, sortDir.value],
  () => { void load() },
  { flush: 'post' },
)

// ── 判定：后端算，前端读字段（与 Pod / Node / Service 页同一个理由）──

function acuityClass(w: WorkloadOut): string {
  if (w.verdict_tone === 'error') return 'bg-error'
  if (w.verdict_tone === 'warning') return 'bg-warning'
  return 'bg-success'
}

function unknownDims(w: WorkloadOut): string[] {
  return w.verdict_unknown_dimensions ?? []
}

type Issue = { kind: 'critical' | 'warning'; label: string } | null

function workloadIssue(w: WorkloadOut): Issue {
  switch (w.verdict_issue) {
    case 'none_ready':
      return { kind: 'critical', label: t('workloads.issueNoneReady') }
    case 'partial_ready':
      return {
        kind: 'warning',
        label: t('workloads.issuePartialReady', {
          ready: w.ready_replicas ?? 0, desired: w.desired_replicas ?? 0,
        }),
      }
    case 'update_stalled':
      return { kind: 'warning', label: t('workloads.issueUpdateStalled') }
    case 'progress_deadline_exceeded':
      return { kind: 'warning', label: t('workloads.issueProgressDeadlineExceeded') }
    case 'replicas_unreadable':
      return { kind: 'warning', label: t('workloads.issueReplicasUnreadable') }
    default:
      return null
  }
}

/**
 * 副本数那一格。
 *
 * **`None` 显示「读不到」，不是 0。** 「一个就绪的都没有」是关于集群的事实，
 * 「我们没读到」是关于这个资源报没报那个字段的事实。渲染成 0 会让读者去查
 * 一个不存在的故障。
 */
function replicasLabel(v: number | null | undefined): string {
  if (v === null || v === undefined) return t('workloads.replicasUnreadable')
  return String(v)
}

const hasUnreadable = computed(() =>
  items.value.some((w) => w.ready_replicas === null || w.ready_replicas === undefined),
)

const statusOptions = computed(() => {
  const f = facets.value
  return [
    { value: 'all', label: t('workloads.filterAll'), count: f.all ?? 0 },
    { value: 'error', label: t('workloads.filterError'), count: f.error ?? 0 },
    { value: 'warning', label: t('workloads.filterWarning'), count: f.warning ?? 0 },
    { value: 'ok', label: t('workloads.filterOk'), count: f.ok ?? 0 },
  ].filter((o) => o.value === 'all' || o.count > 0)
})

const kindOptions = computed(() => [
  { value: 'Deployment', label: t('workloads.kindDeployment') },
  { value: 'StatefulSet', label: t('workloads.kindStatefulSet') },
  { value: 'DaemonSet', label: t('workloads.kindDaemonSet') },
  { value: 'ReplicaSet', label: t('workloads.kindReplicaSet') },
])

const subtitle = computed(() => {
  if (permissionDenied.value) return t('workloads.subtitleDenied')
  const total = scopeTotal.value
  if (!total) return t('workloads.subtitleEmpty', { kind: kind.value })
  // 与 ServicesView 同一条：`facets` 是搜索之后算的，`scope_total` 是搜索
  // 前的 —— 搜索命中更少时把两个数并排说出来。
  const shown = facets.value.all ?? total
  const bad = facets.value.error ?? 0
  if (shown !== total) {
    return bad
      ? t('workloads.subtitleFilteredWithIssues', { shown, total, kind: kind.value, count: bad })
      : t('workloads.subtitleFiltered', { shown, total, kind: kind.value })
  }
  return bad
    ? t('workloads.subtitleWithIssues', { total, kind: kind.value, count: bad })
    : t('workloads.subtitle', { total, kind: kind.value })
})

function clearFilters() {
  statusFilter.value = 'all'
  searchQuery.value = ''
}
</script>

<template>
  <div class="space-y-5">
    <PageHeader :title="t('nav.workloads')" :subtitle="subtitle">
      <template #actions>
        <span
          v-if="stale.visible()"
          class="text-xs text-warning"
          role="status"
          aria-live="polite"
        >{{ stale.failure() }} · {{ stale.age() }}</span>
        <Button variant="outline" size="sm" :loading="loading" @click="load" :aria-label="t('workloads.refresh')">
          <template #icon>
            <RefreshCw :size="14" :stroke-width="1.75" />
          </template>
          {{ t('workloads.refresh') }}
        </Button>
      </template>
    </PageHeader>

    <!-- kind 切页：四个资源共用一条链路，切 kind 就是换一份数据。 -->
    <div
      v-if="!permissionDenied"
      class="glass-toolbar inline-flex items-center rounded-md border"
      role="tablist"
      :aria-label="t('workloads.kindsLabel')"
    >
      <button
        v-for="k in kindOptions"
        :key="k.value"
        type="button"
        role="tab"
        :aria-selected="kind === k.value"
        :class="cn(
          'inline-flex items-center h-8 px-3 text-xs font-medium transition-colors ease-app dur-fast first:rounded-l-md last:rounded-r-md',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background',
          kind === k.value
            ? 'bg-foreground text-background dark:bg-accent dark:text-accent-foreground'
            : 'glass-chip text-muted-foreground hover:bg-state-hover',
        )"
        @click="kind = k.value"
      >{{ k.label }}</button>
    </div>

    <div
      v-if="!permissionDenied && !error && scopeTotal"
      class="flex flex-wrap items-center gap-2"
      role="search"
      :aria-label="t('workloads.filtersLabel')"
    >
      <div class="glass-toolbar inline-flex items-center rounded-md border" role="group" :aria-label="t('workloads.filterByStatus')">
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
          :placeholder="t('workloads.searchPlaceholder')"
          :aria-label="t('workloads.searchLabel')"
          class="pl-8 pr-8 h-8 text-xs coarse:h-9"
        />
        <button
          v-if="searchQuery"
          type="button"
          class="absolute right-0.5 top-1/2 -translate-y-1/2 inline-flex size-6 items-center justify-center rounded-sm text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          :aria-label="t('workloads.clearSearch')"
          @click="searchQuery = ''"
        >
          <X :size="14" :stroke-width="1.75" />
        </button>
      </div>
    </div>

    <PermissionDenied
      v-if="permissionDenied"
      :permission="errorPermission"
      :title="t('workloads.permissionTitle')"
      :description="t('workloads.permissionDescription')"
      :hint="t('workloads.permissionHint')"
    />

    <ErrorState v-else-if="error && !items.length" :message="error" @retry="load" />

    <div v-else-if="items.length" class="space-y-2">
      <p v-if="hasUnreadable" class="text-xs text-warning" role="status">
        {{ t('workloads.replicasUnreadableNotice') }}
      </p>

      <div class="rounded-md border border-border bg-card overflow-hidden">
        <div class="overflow-x-auto scroll-x-hint">
        <table class="w-full min-w-[36rem] text-xs">
          <thead class="bg-muted/40 text-muted-foreground">
            <tr>
              <th class="w-8 px-3 py-2" aria-hidden="true"></th>
              <th class="text-left px-3 py-2 font-medium">
                <button type="button" class="hover:text-foreground" @click="toggleSort('name')">
                  {{ t('workloads.colName') }}
                  <span v-if="sortKey === 'name'" aria-hidden="true">{{ sortDir === 'asc' ? '↑' : '↓' }}</span>
                </button>
              </th>
              <th class="text-left px-3 py-2 font-medium">{{ t('workloads.colNamespace') }}</th>
              <th class="text-left px-3 py-2 font-medium">{{ t('workloads.colDesired') }}</th>
              <th class="text-left px-3 py-2 font-medium">
                <button type="button" class="hover:text-foreground" @click="toggleSort('ready')">
                  {{ t('workloads.colReady') }}
                  <span v-if="sortKey === 'ready'" aria-hidden="true">{{ sortDir === 'asc' ? '↑' : '↓' }}</span>
                </button>
              </th>
              <th class="text-left px-3 py-2 font-medium">{{ t('workloads.colImages') }}</th>
              <th class="text-left px-3 py-2 font-medium">{{ t('workloads.colAge') }}</th>
              <th class="text-right px-3 py-2 font-medium">{{ t('workloads.colLogs') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="w in items"
              :key="`${w.namespace}/${w.name}`"
              class="border-t border-border hover:bg-muted/30 transition-colors ease-app dur-fast"
            >
              <td class="px-3 py-2">
                <span class="acuity-cell" :class="acuityClass(w)" :title="w.verdict_issue ?? t('workloads.healthy')" />
              </td>
              <td class="px-3 py-2">
                <div class="flex flex-wrap items-center gap-1.5">
                  <span class="font-mono text-foreground break-all">{{ w.name }}</span>
                  <StatusChip
                    v-if="workloadIssue(w)"
                    :tone="workloadIssue(w)!.kind === 'critical' ? 'error' : 'warning'"
                    :label="workloadIssue(w)!.label"
                  />
                </div>
                <p v-if="unknownDims(w).length" class="text-muted-foreground mt-0.5">
                  {{ t('workloads.unreadableDims', { dims: unknownDims(w).join(', ') }) }}
                </p>
              </td>
              <td class="px-3 py-2 text-muted-foreground">{{ w.namespace }}</td>
              <td class="px-3 py-2 tabular-nums text-muted-foreground">{{ replicasLabel(w.desired_replicas) }}</td>
              <td class="px-3 py-2">
                <span
                  :class="cn(
                    'tabular-nums',
                    w.ready_replicas === null || w.ready_replicas === undefined
                      ? 'text-warning'
                      : w.ready_replicas === 0 && (w.desired_replicas ?? 0) > 0
                        ? 'text-error font-semibold'
                        : 'text-foreground',
                  )"
                >{{ replicasLabel(w.ready_replicas) }}</span>
              </td>
              <td class="px-3 py-2 font-mono text-muted-foreground">
                <div
                  v-if="(w.images ?? []).length"
                  class="flex items-center gap-1.5"
                  :title="(w.images ?? []).join('\n')"
                >
                  <span class="block max-w-[240px] truncate">{{ (w.images ?? [])[0] }}</span>
                  <span v-if="(w.images ?? []).length > 1" class="shrink-0 tabular-nums text-muted-foreground">
                    +{{ (w.images ?? []).length - 1 }}
                  </span>
                </div>
                <span v-else>—</span>
              </td>
              <td class="px-3 py-2 tabular-nums text-muted-foreground">{{ w.age ?? '—' }}</td>
              <td class="px-3 py-2 text-right">
                <span class="inline-flex items-center justify-end gap-3">
                  <ResourceAskAiButton :kind="w.kind" :namespace="w.namespace" :name="w.name" />
                  <router-link
                  :to="{ path: '/logs/aggregate', query: { kind: w.kind, namespace: w.namespace, name: w.name } }"
                  class="text-xs text-info hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  :aria-label="t('workloads.viewLogs', { name: w.name })"
                  >{{ t('workloads.colLogs') }}</router-link>
                </span>
              </td>
            </tr>
          </tbody>
        </table>
        </div>
      </div>
    </div>

    <LoadingState v-else-if="loading && !list" :message="t('workloads.loading')" />

    <!-- 筛选无匹配 ≠ 「集群里没有 Deployment」—— 后者是关于集群的一句假事实。 -->
    <EmptyState
      v-else-if="scopeTotal && !items.length"
      :title="t('workloads.emptyFilteredTitle', { kind: kind })"
      :description="t('workloads.emptyFilteredDescription', { total: scopeTotal, kind: kind })"
    >
      <template #action>
        <Button variant="outline" size="sm" @click="clearFilters">
          {{ t('workloads.clearFilters') }}
        </Button>
      </template>
    </EmptyState>
    <EmptyState
      v-else
      :title="t('workloads.emptyTitle', { kind: kind })"
      :description="t('workloads.emptyDescription', { kind: kind })"
    >
      <template #icon>
        <Boxes :size="32" :stroke-width="1.5" class="text-muted-foreground" />
      </template>
    </EmptyState>
  </div>
</template>
