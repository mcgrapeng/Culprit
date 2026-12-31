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
import { cn } from '@/lib/utils'
import { accessApi } from '@/api/endpoints'
import { useClusterStore } from '@/stores/cluster'
import { useCachedFetch } from '@/composables/useCachedFetch'
import { useRefreshOnVisible } from '@/composables/useRefreshOnVisible'
import { onOnline } from '@/composables/useOnline'
import { useStaleNotice } from '@/composables/useStaleNotice'
import type { HPAListOut, IngressListOut, PVCListOut } from '@/api/types'

/** 「入口与容量」：Ingress / PVC / HPA 共用分面、筛选、排序与 URL 状态。 */
type Tab = 'ingresses' | 'pvcs' | 'hpas'

const cluster = useClusterStore()
const { t } = useI18n()
const route = useRoute()
const router = useRouter()

const list = ref<IngressListOut | PVCListOut | HPAListOut | null>(null)
const loading = ref(true)
const error = ref<string | null>(null)
const errorStatus = ref<number | null>(null)
const errorPermission = ref<string | null>(null)
const stale = useStaleNotice()

const TABS: Tab[] = ['ingresses', 'pvcs', 'hpas']
const VALID_STATUS = new Set([
  'all', 'error', 'warning', 'ok',
  'no_load_balancer', 'no_class', 'no_hosts',
  'pending', 'lost', 'unknown_phase',
  'metrics_unavailable', 'at_max_replicas', 'no_target_replicas',
  'replicas_unreadable',
])

const tab = computed<Tab>({
  get() {
    const v = route.query.tab as string | undefined
    return v && (TABS as string[]).includes(v) ? (v as Tab) : 'ingresses'
  },
  set(v) {
    const q = { ...route.query }
    if (v === 'ingresses') delete q.tab
    else q.tab = v
    router.replace({ query: q })
  },
})

const statusFilter = computed<string>({
  get() {
    const v = route.query.status as string | undefined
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

const SORT_KEYS = new Set(['name', 'namespace', 'age'])

const sortKey = computed<string>(() => {
  const v = route.query.sort as string | undefined
  return v && SORT_KEYS.has(v) ? v : 'name'
})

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

async function fetchFor(t: Tab) {
  const base = {
    cluster: cluster.activeCluster,
    namespace: cluster.activeNamespace,
    status: statusFilter.value,
    search: searchQuery.value || undefined,
    sort: sortKey.value,
    dir: sortDir.value,
  }
  if (t === 'ingresses') return accessApi.ingresses(base)
  if (t === 'pvcs') return accessApi.pvcs(base)
  return accessApi.hpas(base)
}

const fetchHandle = useCachedFetch<IngressListOut | PVCListOut | HPAListOut | null>({
  key: '',
  fetcher: () => fetchFor(tab.value),
  data: list,
  loading,
  error,
  errorStatus,
  errorPermission,
  errorFallback: t('state.error'),
  ttlMs: 30_000,
})

const permissionDenied = computed(() => errorStatus.value === 403)
const items = computed<Array<Record<string, any>>>(() => (list.value?.items ?? []) as any)
const facets = computed(() => list.value?.facets ?? { all: 0, error: 0, warning: 0, ok: 0 })
const scopeTotal = computed(() => list.value?.scope_total ?? 0)

async function load() {
  if (!cluster.activeCluster) return
  fetchHandle.rekey(
    `access:${cluster.activeCluster}:${cluster.activeNamespace ?? ''}:`
    + `${tab.value}:${statusFilter.value}:${searchQuery.value}:`
    + `${sortKey.value}:${sortDir.value}`,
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

// 筛选 / 搜索 / 排序 / tab 变化时重取 —— 少了就是真 bug（只改 URL 表格不动）。
watch(
  () => [tab.value, statusFilter.value, searchQuery.value,
         sortKey.value, sortDir.value],
  () => { void load() },
  { flush: 'post' },
)

function acuityClass(item: Record<string, any>): string {
  if (item.verdict_tone === 'error') return 'bg-error'
  if (item.verdict_tone === 'warning') return 'bg-warning'
  return 'bg-success'
}

function unknownDims(item: Record<string, any>): string[] {
  return item.verdict_unknown_dimensions ?? []
}

function issueLabel(item: Record<string, any>): { kind: 'critical' | 'warning'; label: string } | null {
  const issue = item.verdict_issue as string | null
  if (!issue) return null
  // Ingress 地址列为空时，「入口地址」那一格已经用红字说了「没有入口地址」，
  // 名称旁再放一枚芯片只是把同一句话说了两遍（同一事实一个严重度指示器）。
  if (issue === 'no_load_balancer') return null
  const key = `access.issues.${issue}`
  const label = t(key)
  // i18n 缺这个键时 vue-i18n 会把 key 原样返回 —— 那比空字符串好，因为
  // 读者至少能看到「有一条 issue 叫这个名字」。
  const critical = item.verdict_tone === 'error'
  return { kind: critical ? 'critical' : 'warning', label }
}

const statusOptions = computed(() => {
  const f = facets.value
  return [
    { value: 'all', label: t('access.filterAll'), count: f.all ?? 0 },
    { value: 'error', label: t('access.filterError'), count: f.error ?? 0 },
    { value: 'warning', label: t('access.filterWarning'), count: f.warning ?? 0 },
    { value: 'ok', label: t('access.filterOk'), count: f.ok ?? 0 },
  ].filter((o) => o.value === 'all' || o.count > 0)
})

const tabOptions = computed(() => [
  { value: 'ingresses' as Tab, label: t('access.tabIngresses') },
  { value: 'pvcs' as Tab, label: t('access.tabPvcs') },
  { value: 'hpas' as Tab, label: t('access.tabHpas') },
])

const subtitle = computed(() => {
  if (permissionDenied.value) return t('access.subtitleDenied')
  const total = scopeTotal.value
  const kind = t(`access.tab${tab.value.charAt(0).toUpperCase()}${tab.value.slice(1)}` as any)
  if (!total) return t('access.subtitleEmpty', { kind })
  // 与 ServicesView 同一条：`facets` 是搜索之后算的，`scope_total` 是搜索前的。
  const shown = facets.value.all ?? total
  const bad = facets.value.error ?? 0
  if (shown !== total) {
    return bad
      ? t('access.subtitleFilteredWithIssues', { shown, total, kind, count: bad })
      : t('access.subtitleFiltered', { shown, total, kind })
  }
  return bad
    ? t('access.subtitleWithIssues', { total, kind, count: bad })
    : t('access.subtitle', { total, kind })
})

function clearFilters() {
  statusFilter.value = 'all'
  searchQuery.value = ''
}
</script>

<template>
  <div class="space-y-5">
    <PageHeader :title="t('nav.access')" :subtitle="subtitle">
      <template #actions>
        <span
          v-if="stale.visible()"
          class="text-xs text-warning"
          role="status"
          aria-live="polite"
        >{{ stale.failure() }} · {{ stale.age() }}</span>
        <Button variant="outline" size="sm" :loading="loading" @click="load" :aria-label="t('access.refresh')">
          <template #icon>
            <RefreshCw :size="14" :stroke-width="1.75" />
          </template>
          {{ t('access.refresh') }}
        </Button>
      </template>
    </PageHeader>

    <!-- tab：三个资源回答三个不同的问题，但它们在同一个排查路径上。 -->
    <div
      v-if="!permissionDenied"
      class="glass-toolbar inline-flex items-center rounded-md border"
      role="tablist"
      :aria-label="t('access.tabsLabel')"
    >
      <button
        v-for="opt in tabOptions"
        :key="opt.value"
        type="button"
        role="tab"
        :aria-selected="tab === opt.value"
        :class="cn(
          'inline-flex items-center h-8 px-3 text-xs font-medium transition-colors ease-app dur-fast first:rounded-l-md last:rounded-r-md',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background',
          tab === opt.value
            ? 'bg-foreground text-background dark:bg-accent dark:text-accent-foreground'
            : 'glass-chip text-muted-foreground hover:bg-state-hover',
        )"
        @click="tab = opt.value"
      >{{ opt.label }}</button>
    </div>

    <div
      v-if="!permissionDenied && !error && scopeTotal"
      class="flex flex-wrap items-center gap-2"
      role="search"
      :aria-label="t('access.filtersLabel')"
    >
      <div class="glass-toolbar inline-flex items-center rounded-md border" role="group" :aria-label="t('access.filterByStatus')">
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
          :placeholder="t('access.searchPlaceholder')"
          :aria-label="t('access.searchLabel')"
          class="pl-8 pr-8 h-8 text-xs coarse:h-9"
        />
        <button
          v-if="searchQuery"
          type="button"
          class="absolute right-0.5 top-1/2 -translate-y-1/2 inline-flex size-6 items-center justify-center rounded-sm text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          :aria-label="t('access.clearSearch')"
          @click="searchQuery = ''"
        >
          <X :size="14" :stroke-width="1.75" />
        </button>
      </div>
    </div>

    <PermissionDenied
      v-if="permissionDenied"
      :permission="errorPermission"
      :title="t('access.permissionTitle')"
      :description="t('access.permissionDescription')"
      :hint="t('access.permissionHint')"
    />

    <ErrorState v-else-if="error && !items.length" :message="error" @retry="load" />

    <div v-else-if="items.length" class="rounded-md border border-border bg-card overflow-hidden">
      <div class="overflow-x-auto scroll-x-hint">
      <table class="w-full min-w-[32rem] text-xs">
        <thead class="bg-muted/40 text-muted-foreground">
          <tr>
            <th class="w-8 px-3 py-2" aria-hidden="true"></th>
            <th class="text-left px-3 py-2 font-medium">
              <button type="button" class="hover:text-foreground" :aria-label="t('access.sortByName')" @click="toggleSort('name')">
                {{ t('access.colName') }}
                <span v-if="sortKey === 'name'" aria-hidden="true">{{ sortDir === 'asc' ? '↑' : '↓' }}</span>
              </button>
            </th>
            <th class="text-left px-3 py-2 font-medium">
              <button type="button" class="hover:text-foreground" :aria-label="t('access.sortByNamespace')" @click="toggleSort('namespace')">
                {{ t('access.colNamespace') }}
                <span v-if="sortKey === 'namespace'" aria-hidden="true">{{ sortDir === 'asc' ? '↑' : '↓' }}</span>
              </button>
            </th>

            <!-- Ingress 列 -->
            <template v-if="tab === 'ingresses'">
              <th class="text-left px-3 py-2 font-medium">{{ t('access.colHosts') }}</th>
              <th class="text-left px-3 py-2 font-medium">{{ t('access.colIngressClass') }}</th>
              <th class="text-left px-3 py-2 font-medium">{{ t('access.colLoadBalancer') }}</th>
            </template>
            <!-- PVC 列 -->
            <template v-else-if="tab === 'pvcs'">
              <th class="text-left px-3 py-2 font-medium">{{ t('access.colPhase') }}</th>
              <th class="text-left px-3 py-2 font-medium">{{ t('access.colCapacity') }}</th>
              <th class="text-left px-3 py-2 font-medium">{{ t('access.colStorageClass') }}</th>
              <th class="text-left px-3 py-2 font-medium">{{ t('access.colVolume') }}</th>
            </template>
            <!-- HPA 列 -->
            <template v-else>
              <th class="text-left px-3 py-2 font-medium">{{ t('access.colTarget') }}</th>
              <th class="text-left px-3 py-2 font-medium">{{ t('access.colReplicas') }}</th>
              <th class="text-left px-3 py-2 font-medium">{{ t('access.colRange') }}</th>
            </template>
            <th class="text-left px-3 py-2 font-medium">
              <button type="button" class="hover:text-foreground" :aria-label="t('access.sortByAge')" @click="toggleSort('age')">
                {{ t('access.colAge') }}
                <span v-if="sortKey === 'age'" aria-hidden="true">{{ sortDir === 'asc' ? '↑' : '↓' }}</span>
              </button>
            </th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="item in items"
            :key="`${item.namespace}/${item.name}`"
            class="border-t border-border hover:bg-muted/30 transition-colors ease-app dur-fast"
          >
            <td class="px-3 py-2">
              <span class="acuity-cell" :class="acuityClass(item)" :title="item.verdict_issue ?? t('access.healthy')" />
            </td>
            <td class="px-3 py-2">
              <div class="flex flex-wrap items-center gap-1.5">
                <span class="font-mono text-foreground break-all">{{ item.name }}</span>
                <StatusChip
                  v-if="issueLabel(item)"
                  :tone="issueLabel(item)!.kind === 'critical' ? 'error' : 'warning'"
                  :label="issueLabel(item)!.label"
                />
              </div>
              <p v-if="unknownDims(item).length" class="text-muted-foreground mt-0.5">
                {{ t('access.unreadableDims', { dims: unknownDims(item).join(', ') }) }}
              </p>
            </td>
            <td class="px-3 py-2 text-muted-foreground">{{ item.namespace }}</td>

            <!-- Ingress 行 -->
            <template v-if="tab === 'ingresses'">
              <td class="px-3 py-2 font-mono text-muted-foreground">
                <span v-for="(h, i) in (item.hosts ?? [])" :key="i" class="block truncate max-w-[220px]" :title="h">{{ h }}</span>
                <span v-if="!(item.hosts ?? []).length">—</span>
              </td>
              <td class="px-3 py-2 font-mono text-muted-foreground">{{ item.class_name ?? '—' }}</td>
              <!--
                `load_balancer_ips` 为空**且** readable → 这是「真的没有地址」
                （error）；readable=false → 是「没读到」，要写得和它不同。
              -->
              <td class="px-3 py-2 font-mono">
                <span v-if="!item.load_balancer_readable" class="text-warning">{{ t('access.unreadableValue') }}</span>
                <span v-else-if="(item.load_balancer_ips ?? []).length" class="text-muted-foreground">{{ (item.load_balancer_ips ?? []).join(', ') }}</span>
                <span v-else class="text-error font-semibold">{{ t('access.noAddress') }}</span>
              </td>
            </template>

            <!-- PVC 行 -->
            <template v-else-if="tab === 'pvcs'">
              <!--
                `phase` 为空是**没读到**，不是 Pending —— 两者必须显示得不同，
                否则会说「这个卷绑不上」而真相是没读到它的状态。
              -->
              <td class="px-3 py-2 font-mono">
                <span v-if="!item.phase" class="text-warning">{{ t('access.unreadableValue') }}</span>
                <span v-else :class="item.phase === 'Bound' ? 'text-muted-foreground' : 'text-error'">{{ item.phase }}</span>
              </td>
              <td class="px-3 py-2 tabular-nums text-muted-foreground">{{ item.capacity ?? '—' }}</td>
              <td class="px-3 py-2 font-mono text-muted-foreground">{{ item.storage_class_name ?? '—' }}</td>
              <td class="px-3 py-2 font-mono text-muted-foreground truncate max-w-[160px]" :title="item.volume_name ?? ''">{{ item.volume_name ?? '—' }}</td>
            </template>

            <!-- HPA 行 -->
            <template v-else>
              <td class="px-3 py-2 font-mono text-muted-foreground">{{ item.target_kind }}/{{ item.target_name }}</td>
              <td class="px-3 py-2">
                <span
                  :class="cn(
                    'tabular-nums',
                    item.current_replicas === null || item.current_replicas === undefined
                      ? 'text-warning'
                      : 'text-foreground',
                  )"
                >{{ item.current_replicas === null || item.current_replicas === undefined ? t('access.unreadableValue') : item.current_replicas }}</span>
              </td>
              <td class="px-3 py-2 tabular-nums text-muted-foreground">{{ item.min_replicas ?? '—' }}–{{ item.max_replicas ?? '—' }}</td>
            </template>

            <td class="px-3 py-2 text-muted-foreground">
              <span class="inline-flex items-center gap-2">
                <span class="tabular-nums">{{ item.age ?? '—' }}</span>
                <ResourceAskAiButton
                  :kind="tab === 'ingresses' ? 'Ingress' : tab === 'pvcs' ? 'PVC' : 'HPA'"
                  :namespace="item.namespace"
                  :name="item.name"
                />
              </span>
            </td>
          </tr>
        </tbody>
      </table>
      </div>
    </div>

    <LoadingState v-else-if="loading && !list" :message="t('access.loading')" />

    <EmptyState
      v-else-if="scopeTotal && !items.length"
      :title="t('access.emptyFilteredTitle')"
      :description="t('access.emptyFilteredDescription', { total: scopeTotal })"
    >
      <template #action>
        <Button variant="outline" size="sm" @click="clearFilters">
          {{ t('access.clearFilters') }}
        </Button>
      </template>
    </EmptyState>
    <EmptyState
      v-else
      :title="t('access.emptyTitle')"
      :description="t('access.emptyDescription')"
    >
      <template #icon>
        <Network :size="32" :stroke-width="1.5" class="text-muted-foreground" />
      </template>
    </EmptyState>
  </div>
</template>
