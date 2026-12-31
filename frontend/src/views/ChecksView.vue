<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { RefreshCw, Search, X, ShieldCheck, ChevronDown, ChevronRight, ChevronLeft } from '@lucide/vue'
import PageHeader from '@/components/common/PageHeader.vue'
import LoadingState from '@/components/common/LoadingState.vue'
import ErrorState from '@/components/common/ErrorState.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import StatusChip from '@/components/common/StatusChip.vue'
import PermissionDenied from '@/components/common/PermissionDenied.vue'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { cn, formatNumber } from '@/lib/utils'
import { checksApi } from '@/api/endpoints'
import { useClusterStore } from '@/stores/cluster'
import { useCachedFetch } from '@/composables/useCachedFetch'
import { useRefreshOnVisible } from '@/composables/useRefreshOnVisible'
import { onOnline } from '@/composables/useOnline'
import { useStaleNotice } from '@/composables/useStaleNotice'
import type { ChecksOut, FindingOut } from '@/api/types'

/**
 * 检查器 —— 一组确定性规则的发现清单。
 *
 * 读的是后端算好的 `Severity`，前端一个字也不判。这里只做三件事：
 * 按严重度筛、搜、以及展开一条规则看它到底管什么。
 *
 * 页面上有两个数字必须同时可见（`total` 与 `scope_total`）：
 * 「0 条发现」在只看到 `0` 的时候是歧义的 —— 是「查了 2168 个对象没问题」
 * 还是「一个对象都没查到」？后端把第二个数字给了，这里就要把它写出来。
 */
const cluster = useClusterStore()
const { t } = useI18n()
const route = useRoute()
const router = useRouter()

const data = ref<ChecksOut | null>(null)
const loading = ref(true)
const error = ref<string | null>(null)
const errorStatus = ref<number | null>(null)
const errorPermission = ref<string | null>(null)
const stale = useStaleNotice()
const expanded = ref<string | null>(null)

/** 5,330 行全部进 DOM 会拖垮滚动和读屏，分页只渲染当前页。 */
const PAGE_SIZE = 50
const page = ref(1)

const VALID_STATUS = new Set(['all', 'error', 'warning', 'info'])

const statusFilter = computed<string>({
  get() {
    const v = route.query.status as string | undefined
    if (!v) return 'all'
    // 严重度之外也允许一个具体的 rule_id —— 后端接受它，URL 里也就该能写。
    return VALID_STATUS.has(v) ? v : v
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

const fetchHandle = useCachedFetch<ChecksOut | null>({
  key: '',
  fetcher: () => checksApi.list({
    cluster: cluster.activeCluster,
    namespace: cluster.activeNamespace,
    status: statusFilter.value,
    search: searchQuery.value || undefined,
  }),
  data,
  loading,
  error,
  errorStatus,
  errorPermission,
  errorFallback: t('state.error'),
  ttlMs: 30_000,
})

const permissionDenied = computed(() => errorStatus.value === 403)
const items = computed<FindingOut[]>(() => data.value?.items ?? [])
const facets = computed(() => data.value?.facets ?? { all: 0, error: 0, warning: 0, info: 0 })
const scopeTotal = computed(() => data.value?.scope_total ?? 0)
const rulesTotal = computed(() => data.value?.rules_total ?? 0)
const rules = computed(() => data.value?.rules ?? [])
/** 这次快照读不到的规则族：那些规则没跑过，不是「跑过没报」。 */
const skippedRules = computed<string[]>(() => data.value?.skipped_rules ?? [])

const pageCount = computed(() => Math.max(1, Math.ceil(items.value.length / PAGE_SIZE)))
const pagedItems = computed(() => {
  const start = (page.value - 1) * PAGE_SIZE
  return items.value.slice(start, start + PAGE_SIZE)
})
const pageFrom = computed(() => (items.value.length ? (page.value - 1) * PAGE_SIZE + 1 : 0))
const pageTo = computed(() => Math.min(page.value * PAGE_SIZE, items.value.length))

const ruleSummary = computed(() => {
  const map = new Map<string, { id: string; severity: string; count: number }>()
  for (const item of items.value) {
    const entry = map.get(item.rule_id)
    if (entry) entry.count += 1
    else map.set(item.rule_id, { id: item.rule_id, severity: item.severity, count: 1 })
  }
  const rank: Record<string, number> = { error: 0, warning: 1, info: 2 }
  return [...map.values()].sort(
    (a, b) => (rank[a.severity] ?? 3) - (rank[b.severity] ?? 3)
      || b.count - a.count
      || a.id.localeCompare(b.id),
  )
})

watch(() => items.value.length, () => {
  if (page.value > pageCount.value) page.value = pageCount.value
})

async function load() {
  if (!cluster.activeCluster) return
  fetchHandle.rekey(
    `checks:${cluster.activeCluster}:${cluster.activeNamespace ?? ''}:`
    + `${statusFilter.value}:${searchQuery.value}`,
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
watch(
  () => [statusFilter.value, searchQuery.value],
  () => {
    page.value = 1
    void load()
  },
  { flush: 'post' },
)

const statusOptions = computed(() => {
  const f = facets.value
  return [
    { value: 'all', label: t('checks.filterAll'), count: f.all ?? 0 },
    { value: 'error', label: t('checks.filterError'), count: f.error ?? 0 },
    { value: 'warning', label: t('checks.filterWarning'), count: f.warning ?? 0 },
    { value: 'info', label: t('checks.filterInfo'), count: f.info ?? 0 },
  ].filter((o) => o.value === 'all' || o.count > 0)
})

const rulesBySeverity = computed(() => {
  const order: Record<string, number> = { error: 0, warning: 1, info: 2 }
  return [...rules.value].sort(
    (a, b) => (order[a.severity] ?? 3) - (order[b.severity] ?? 3) || a.id.localeCompare(b.id),
  )
})

function sevTone(sev: string): 'error' | 'warning' | 'neutral' {
  if (sev === 'error') return 'error'
  if (sev === 'warning') return 'warning'
  // `info` 没有对应的 chip tone —— 用 neutral，而色块（sevClass）仍然是
  // 它自己的颜色。三个严重度在色块上分得开，标上的字也在。
  return 'neutral'
}

function sevClass(sev: string): string {
  if (sev === 'error') return 'bg-error'
  if (sev === 'warning') return 'bg-warning'
  return 'bg-info'
}

function sevLabel(sev: string): string {
  return t(`checks.sev_${sev}`)
}

const subtitle = computed(() => {
  if (permissionDenied.value) return t('checks.subtitleDenied')
  if (!data.value) return ''
  const total = data.value.total
  // `bad` 要数**当前这一批行**（状态筛选之后）里的 error —— 与 total 同一个
  // 集合。此前拿 `facets.error`（状态筛选**之前**的数，是给芯片用的），于是
  // `?status=info` 时副标题写「12 条发现 · 40 条故障级」而表里没有故障级。
  const bad = items.value.filter((i) => i.severity === 'error').length
  if (total === 0 && scopeTotal.value === 0) return t('checks.subtitleNothingChecked')
  if (total === 0 && skippedRules.value.length) {
    return t('checks.subtitleCleanSkipped', {
      scope: scopeTotal.value, n: skippedRules.value.length,
    })
  }
  if (total === 0) return t('checks.subtitleClean', { scope: scopeTotal.value })
  return bad
    ? t('checks.subtitleWithErrors', { total, bad, scope: scopeTotal.value })
    : t('checks.subtitle', { total, scope: scopeTotal.value })
})

function clearFilters() {
  statusFilter.value = 'all'
  searchQuery.value = ''
}

function toggleRule(id: string) {
  expanded.value = expanded.value === id ? null : id
}
</script>

<template>
  <div class="space-y-5">
    <PageHeader :title="t('nav.checks')" :subtitle="subtitle">
      <template #actions>
        <span
          v-if="stale.visible()"
          class="text-xs text-warning"
          role="status"
          aria-live="polite"
        >{{ stale.failure() }} · {{ stale.age() }}</span>
        <Button variant="outline" size="sm" :loading="loading" @click="load" :aria-label="t('checks.refresh')">
          <template #icon>
            <RefreshCw :size="14" :stroke-width="1.75" />
          </template>
          {{ t('checks.refresh') }}
        </Button>
      </template>
    </PageHeader>

    <div
      v-if="!permissionDenied && !error"
      class="flex flex-wrap items-center gap-2"
      role="search"
      :aria-label="t('checks.filtersLabel')"
    >
      <div class="glass-toolbar inline-flex max-w-full items-center overflow-x-auto rounded-md border" role="group" :aria-label="t('checks.filterByStatus')">
        <button
          v-for="opt in statusOptions"
          :key="opt.value"
          type="button"
          :aria-pressed="statusFilter === opt.value"
          :class="cn(
            'inline-flex shrink-0 items-center gap-1 sm:gap-2 h-8 px-2 sm:px-3 text-xs font-medium whitespace-nowrap transition-colors ease-app dur-fast first:rounded-l-md last:rounded-r-md',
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
          :placeholder="t('checks.searchPlaceholder')"
          :aria-label="t('checks.searchLabel')"
          class="pl-8 pr-8 h-8 text-xs coarse:h-9"
        />
        <button
          v-if="searchQuery"
          type="button"
          class="absolute right-0.5 top-1/2 -translate-y-1/2 inline-flex size-6 items-center justify-center rounded-sm text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          :aria-label="t('checks.clearSearch')"
          @click="searchQuery = ''"
        >
          <X :size="14" :stroke-width="1.75" />
        </button>
      </div>
    </div>

    <PermissionDenied
      v-if="permissionDenied"
      :permission="errorPermission"
      :title="t('checks.permissionTitle')"
      :description="t('checks.permissionDescription')"
      :hint="t('checks.permissionHint')"
    />

    <ErrorState v-else-if="error && !items.length" :message="error" @retry="load" />

    <!-- 规则聚合：几千条 warning 按规则收成几枚芯片，点一下只留那一类。 -->
    <div
      v-if="ruleSummary.length > 1"
      class="flex flex-wrap items-center gap-1.5"
      data-testid="rule-summary"
    >
      <span class="text-xs text-muted-foreground">{{ t('checks.topRules') }}</span>
      <button
        v-for="r in ruleSummary.slice(0, 6)"
        :key="r.id"
        type="button"
        class="inline-flex items-center gap-1.5 h-7 px-2 rounded-md border border-border bg-card text-xs hover:bg-state-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
        :aria-pressed="statusFilter === r.id"
        :title="sevLabel(r.severity)"
        @click="statusFilter = statusFilter === r.id ? 'all' : r.id"
      >
        <span class="acuity-cell" :class="sevClass(r.severity)" aria-hidden="true" />
        <span class="font-mono text-muted-foreground">{{ r.id }}</span>
        <span class="tabular-nums text-foreground">{{ formatNumber(r.count) }}</span>
      </button>
    </div>

    <!-- 发现清单 -->
    <div v-if="items.length" class="rounded-md border border-border bg-card overflow-hidden">
      <div class="max-h-[65dvh] overflow-auto" data-scroll-contain>
        <table class="w-full text-xs">
          <thead class="sticky top-0 z-10 bg-muted/80 backdrop-blur-sm text-muted-foreground">
            <tr>
              <th class="w-8 px-3 py-2" aria-hidden="true"></th>
              <th class="text-left px-3 py-2 font-medium">{{ t('checks.colSeverity') }}</th>
              <th class="text-left px-3 py-2 font-medium">{{ t('checks.colRule') }}</th>
              <th class="text-left px-3 py-2 font-medium">{{ t('checks.colResource') }}</th>
              <th class="text-left px-3 py-2 font-medium">{{ t('checks.colMessage') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="(item, idx) in pagedItems"
              :key="`${item.rule_id}:${item.namespace}/${item.name}:${(page - 1) * PAGE_SIZE + idx}`"
              class="border-t border-border hover:bg-muted/30 transition-colors ease-app dur-fast align-top"
            >
              <td class="px-3 py-2">
                <span class="acuity-cell" :class="sevClass(item.severity)" :title="sevLabel(item.severity)" />
              </td>
              <td class="px-3 py-2">
                <StatusChip :tone="sevTone(item.severity)" :label="sevLabel(item.severity)" />
              </td>
              <td class="px-3 py-2 font-mono text-muted-foreground">{{ item.rule_id }}</td>
              <td class="px-3 py-2">
                <span class="font-mono text-foreground">{{ item.name }}</span>
                <span v-if="item.namespace" class="text-muted-foreground"> · {{ item.namespace }}</span>
              </td>
              <td class="px-3 py-2 text-foreground">{{ item.message }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div
        v-if="items.length > PAGE_SIZE"
        class="flex items-center justify-between gap-3 px-4 py-2 border-t border-border bg-muted/20 text-xs text-muted-foreground"
      >
        <span class="tabular-nums">{{ t('checks.pageRange', { from: pageFrom, to: pageTo, total: formatNumber(items.length) }) }}</span>
        <div class="flex items-center gap-2">
          <span class="tabular-nums whitespace-nowrap">{{ t('checks.pageOf', { page, total: pageCount }) }}</span>
          <Button
            variant="outline"
            size="icon-sm"
            :disabled="page <= 1"
            :aria-label="t('checks.prevPage')"
            @click="page = page - 1"
          >
            <ChevronLeft :size="14" :stroke-width="1.75" />
          </Button>
          <Button
            variant="outline"
            size="icon-sm"
            :disabled="page >= pageCount"
            :aria-label="t('checks.nextPage')"
            @click="page = page + 1"
          >
            <ChevronRight :size="14" :stroke-width="1.75" />
          </Button>
        </div>
      </div>
    </div>

    <LoadingState v-else-if="loading && !data" :message="t('checks.loading')" />

    <EmptyState
      v-else-if="data && (data.total === 0) && scopeTotal > 0 && (statusFilter !== 'all' || searchQuery)"
      :title="t('checks.emptyFilteredTitle')"
      :description="t('checks.emptyFilteredDescription', { total: facets.all })"
    >
      <template #action>
        <Button variant="outline" size="sm" @click="clearFilters">
          {{ t('checks.clearFilters') }}
        </Button>
      </template>
    </EmptyState>
    <EmptyState
      v-else-if="data && data.total === 0 && scopeTotal > 0"
      :title="skippedRules.length ? t('checks.cleanTitlePartial') : t('checks.cleanTitle')"
      :description="skippedRules.length
        ? t('checks.cleanDescriptionPartial', { scope: scopeTotal, n: skippedRules.length })
        : t('checks.cleanDescription', { scope: scopeTotal })"
    >
      <template #icon>
        <ShieldCheck :size="32" :stroke-width="1.5" class="text-success" />
      </template>
    </EmptyState>
    <EmptyState
      v-else
      :title="t('checks.emptyTitle')"
      :description="t('checks.emptyDescription')"
    />

    <!--
      因数据读不到而没执行的规则 —— 必须说出来。
      「读不到」不是「没有」：PDB / NetworkPolicy / discovery 读不到时这些规则
      直接跳过，此前界面照样写「38 条规则全部通过」。
    -->
    <section
      v-if="!permissionDenied && skippedRules.length"
      class="rounded-md border border-warning/40 bg-warning/5 px-3 py-2 text-xs"
      role="status"
    >
      <p class="font-medium text-foreground">{{ t('checks.skippedTitle', { n: skippedRules.length }) }}</p>
      <p class="mt-1 text-muted-foreground">{{ t('checks.skippedHint') }}</p>
      <p class="mt-1 font-mono text-muted-foreground break-words">{{ skippedRules.join(' · ') }}</p>
    </section>

    <!-- 规则目录：全部 38 条，包括没触发的 -->
    <section v-if="!permissionDenied && rules.length" class="space-y-2">
      <h2 class="text-base font-medium text-foreground">
        {{ t('checks.catalogueTitle', { n: rulesTotal, scope: scopeTotal }) }}
      </h2>
      <ul class="rounded-md border border-border bg-card divide-y divide-border">
        <li v-for="r in rulesBySeverity" :key="r.id">
          <button
            type="button"
            class="w-full flex flex-wrap items-center gap-x-2 gap-y-1 px-3 py-2 text-xs text-left hover:bg-muted/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            :aria-expanded="expanded === r.id"
            @click="toggleRule(r.id)"
          >
            <component
              :is="expanded === r.id ? ChevronDown : ChevronRight"
              :size="14" :stroke-width="1.75"
              class="text-muted-foreground shrink-0"
            />
            <span class="acuity-cell" :class="sevClass(r.severity)" aria-hidden="true" />
            <span class="font-mono text-muted-foreground shrink-0">{{ r.id }}</span>
            <span class="min-w-0 break-words text-foreground">{{ t(`checks.rules.${r.id.replace(/\./g, '_')}`, r.title) }}</span>
          </button>
          <p v-if="expanded === r.id" class="px-9 pb-2 text-xs text-muted-foreground">
            {{ t(`checks.ruleHelp.${r.id.replace(/\./g, '_')}`, r.title) }}
          </p>
        </li>
      </ul>
    </section>
  </div>
</template>
