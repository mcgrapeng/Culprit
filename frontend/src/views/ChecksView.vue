<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { RefreshCw, Search, X, ShieldCheck, ChevronDown, ChevronRight } from '@lucide/vue'
import PageHeader from '@/components/common/PageHeader.vue'
import LoadingState from '@/components/common/LoadingState.vue'
import ErrorState from '@/components/common/ErrorState.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import StatCard from '@/components/common/StatCard.vue'
import StatusChip from '@/components/common/StatusChip.vue'
import PermissionDenied from '@/components/common/PermissionDenied.vue'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'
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
  () => { void load() },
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
  const bad = facets.value.error ?? 0
  if (total === 0 && scopeTotal.value === 0) return t('checks.subtitleNothingChecked')
  if (total === 0) return t('checks.subtitleClean', { scope: scopeTotal.value })
  return bad
    ? t('checks.subtitleWithErrors', { total, bad })
    : t('checks.subtitle', { total })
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

    <div v-if="scopeTotal && !permissionDenied" class="grid grid-cols-1 sm:grid-cols-4 gap-4">
      <StatCard :label="t('checks.statChecked')" :value="scopeTotal" />
      <StatCard
        :label="t('checks.statError')"
        :value="facets.error ?? 0"
        :hint="(facets.error ?? 0) ? t('checks.statErrorHint') : undefined"
      />
      <StatCard :label="t('checks.statWarning')" :value="facets.warning ?? 0" />
      <StatCard :label="t('checks.statInfo')" :value="facets.info ?? 0" />
    </div>

    <div
      v-if="!permissionDenied && !error"
      class="flex flex-wrap items-center gap-2"
      role="search"
      :aria-label="t('checks.filtersLabel')"
    >
      <div class="inline-flex items-center rounded-md border border-border" role="group" :aria-label="t('checks.filterByStatus')">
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
              : 'bg-background text-muted-foreground hover:bg-state-hover',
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

    <!-- 发现清单 -->
    <div v-if="items.length" class="rounded-md border border-border overflow-hidden">
      <table class="w-full text-xs">
        <thead class="bg-muted/40 text-muted-foreground">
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
            v-for="(item, idx) in items"
            :key="`${item.rule_id}:${item.namespace}/${item.name}:${idx}`"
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
      :title="t('checks.cleanTitle')"
      :description="t('checks.cleanDescription', { scope: scopeTotal })"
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

    <!-- 规则目录：全部 38 条，包括没触发的 -->
    <section v-if="!permissionDenied && rules.length" class="space-y-2">
      <h2 class="text-sm font-medium text-foreground">
        {{ t('checks.catalogueTitle', { n: rulesTotal, scope: scopeTotal }) }}
      </h2>
      <ul class="rounded-md border border-border divide-y divide-border">
        <li v-for="r in rulesBySeverity" :key="r.id">
          <button
            type="button"
            class="w-full flex items-center gap-2 px-3 py-2 text-xs text-left hover:bg-muted/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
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
            <span class="text-foreground">{{ t(`checks.rules.${r.id.replace(/\./g, '_')}`, r.title) }}</span>
          </button>
          <p v-if="expanded === r.id" class="px-9 pb-2 text-xs text-muted-foreground">
            {{ t(`checks.ruleHelp.${r.id.replace(/\./g, '_')}`, r.title) }}
          </p>
        </li>
      </ul>
    </section>
  </div>
</template>
