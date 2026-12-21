<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { RefreshCw, ArrowLeft, ScrollText } from '@lucide/vue'
import PageHeader from '@/components/common/PageHeader.vue'
import LoadingState from '@/components/common/LoadingState.vue'
import ErrorState from '@/components/common/ErrorState.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import PermissionDenied from '@/components/common/PermissionDenied.vue'
import { Button } from '@/components/ui/button'
import { logsApi } from '@/api/endpoints'
import { useClusterStore } from '@/stores/cluster'
import { useCachedFetch } from '@/composables/useCachedFetch'
import { useRefreshOnVisible } from '@/composables/useRefreshOnVisible'
import { onOnline } from '@/composables/useOnline'
import { useStaleNotice } from '@/composables/useStaleNotice'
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
 */
const cluster = useClusterStore()
const { t } = useI18n()
const route = useRoute()
const router = useRouter()

const data = ref<AggregatedLogsOut | null>(null)
const loading = ref(true)
const error = ref<string | null>(null)
const errorStatus = ref<number | null>(null)
const errorPermission = ref<string | null>(null)
const stale = useStaleNotice()

const kind = computed(() => String(route.query.kind || 'Deployment'))
const name = computed(() => String(route.query.name || ''))
const namespace = computed(() => String(route.query.namespace || cluster.activeNamespace || ''))

const fetchHandle = useCachedFetch<AggregatedLogsOut | null>({
  key: '',
  fetcher: () => logsApi.aggregate({
    cluster: cluster.activeCluster,
    namespace: namespace.value,
    name: name.value,
    kind: kind.value,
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

async function load() {
  // 没有 name（直接敲 `/logs/aggregate`、旧书签、从命令面板进入）时
  // **不是加载中，是没东西可加载**。之前这里直接 return，而 `loading` 的初值
  // 是 true —— 页面永久停在「Reading aggregated logs…」，既不报错也不给
  // 出路。这一页必须先说清「你要看哪个工作负载」，并给一个回列表的入口。
  if (!cluster.activeCluster || !name.value) {
    loading.value = false
    return
  }
  fetchHandle.rekey(
    `agglogs:${cluster.activeCluster}:${namespace.value}:${kind.value}:${name.value}`,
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
watch(() => [name.value, namespace.value, kind.value], () => { void load() }, { flush: 'post' })

const subtitle = computed(() => {
  if (permissionDenied.value) return t('aggregatedLogs.subtitleDenied')
  if (!name.value) return t('aggregatedLogs.needsTarget')
  if (!data.value) return ''
  const parts: string[] = [t('aggregatedLogs.subtitlePods', {
    read: data.value.pods_read, total: data.value.pods_total,
  })]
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

    <div v-else-if="items.length" class="rounded-md border border-border bg-card overflow-hidden">
      <div class="max-h-[70vh] overflow-auto">
        <table class="w-full text-xs font-mono">
          <tbody>
            <tr
              v-for="(l, idx) in items"
              :key="`${l.timestamp}:${l.pod}:${l.container}:${idx}`"
              class="border-t border-border first:border-t-0 align-top"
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

    <LoadingState v-else-if="loading && !data" :message="t('aggregatedLogs.loading')" />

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
