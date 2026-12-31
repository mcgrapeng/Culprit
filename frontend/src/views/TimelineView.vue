<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { RefreshCw, History } from '@lucide/vue'
import PageHeader from '@/components/common/PageHeader.vue'
import LoadingState from '@/components/common/LoadingState.vue'
import ErrorState from '@/components/common/ErrorState.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import PermissionDenied from '@/components/common/PermissionDenied.vue'
import TimelineDensityStrip from '@/components/common/TimelineDensityStrip.vue'
import { Button } from '@/components/ui/button'
import { timelineApi } from '@/api/endpoints'
import { useClusterStore } from '@/stores/cluster'
import { useCachedFetch } from '@/composables/useCachedFetch'
import { useRefreshOnVisible } from '@/composables/useRefreshOnVisible'
import { onOnline } from '@/composables/useOnline'
import { useStaleNotice } from '@/composables/useStaleNotice'
import { useRelativeTime } from '@/composables/useRelativeTime'
import dayjs from '@/utils/dayjs'
import type { TimelineOut } from '@/api/types'

/**
 * 变更时间线 —— 「昨天还好好的，今天不行了」。
 *
 * 这条轴上的每一条都来自 Kubernetes 里**确实写着时间**的字段：事件
 * 的 last_seen、Deployment 每次滚动留下的 ReplicaSet（revision 注解 +
 * 创建时间）、容器的 started_at。Kubernetes 不记录「副本数变化」的历史，
 * 所以这里没有那一类 —— 编一条就是关于集群的假话。
 *
 * 三个数字必须同时看得见：
 * - `truncated` 与 `total`：200 条不是「就这 200 件事」；
 * - `undated`：有几条没有时间戳、因此进不了轴；
 * - `unreadable`：哪一类根本没读到（没权限读事件 ≠ 没有事件）。
 */
const cluster = useClusterStore()
const { t } = useI18n()
const route = useRoute()
const router = useRouter()

const data = ref<TimelineOut | null>(null)
const loading = ref(true)
const error = ref<string | null>(null)
const errorStatus = ref<number | null>(null)
const errorPermission = ref<string | null>(null)
const stale = useStaleNotice()
const { formatRel } = useRelativeTime()

const limit = computed<number>({
  get() {
    const v = Number(route.query.limit)
    return Number.isFinite(v) && v > 0 ? v : 200
  },
  set(v) {
    const q = { ...route.query }
    if (!v || v === 200) delete q.limit
    else q.limit = String(v)
    router.replace({ query: q })
  },
})

const fetchHandle = useCachedFetch<TimelineOut | null>({
  key: '',
  fetcher: () => timelineApi.whatChanged({
    cluster: cluster.activeCluster,
    namespace: cluster.activeNamespace,
    limit: limit.value,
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
const total = computed(() => data.value?.total ?? 0)
const unreadable = computed(() => data.value?.unreadable ?? [])

async function load() {
  if (!cluster.activeCluster) return
  fetchHandle.rekey(
    `timeline:${cluster.activeCluster}:${cluster.activeNamespace ?? ''}:${limit.value}`,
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
watch(() => limit.value, () => { void load() }, { flush: 'post' })

const subtitle = computed(() => {
  if (permissionDenied.value) return t('timeline.subtitleDenied')
  if (!data.value) return ''
  const parts: string[] = []
  parts.push(t('timeline.subtitleTotal', { total: total.value }))
  if (data.value.truncated) {
    parts.push(t('timeline.subtitleTruncated', { shown: items.value.length }))
  }
  if (data.value.undated > 0) {
    parts.push(t('timeline.subtitleUndated', { n: data.value.undated }))
  }
  return parts.join(' · ')
})

/** 读不到的来源是以机器名给的，界面上要翻成人话。 */
function sourceLabel(src: string): string {
  return t(`timeline.sources.${src}`)
}

function kindLabel(kind: string): string {
  return t(`timeline.kinds.${kind}`)
}

function kindClass(kind: string, severity: string | null | undefined): string {
  if (kind === 'event' && severity === 'Warning') return 'bg-warning'
  if (kind === 'rollout') return 'bg-info'
  // 原来这里是 `bg-ok` —— 全仓没有这个颜色（只有 success / warning /
  // error / info），所以容器启动类事实的格子**一直是不着色的**，看起来像
  // 「没有级别」。容器启动不是一种状态（不是「稳」，也不是「坏」），所以
  // 走中性色：它是个事实，不是一个判断。
  return 'bg-muted-foreground/50'
}

/** 完整时间放在 title 里；页面显示的是共享的紧凑相对时间。 */
function absolute(at: string): string {
  const m = dayjs(at)
  return m.isValid() ? m.format('YYYY-MM-DD HH:mm:ss') : at
}
</script>

<template>
  <div class="space-y-5">
    <PageHeader :title="t('nav.timeline')" :subtitle="subtitle">
      <template #actions>
        <span
          v-if="stale.visible()"
          class="text-xs text-warning"
          role="status"
          aria-live="polite"
        >{{ stale.failure() }} · {{ stale.age() }}</span>
        <Button variant="outline" size="sm" :loading="loading" @click="load" :aria-label="t('timeline.refresh')">
          <template #icon>
            <RefreshCw :size="14" :stroke-width="1.75" />
          </template>
          {{ t('timeline.refresh') }}
        </Button>
      </template>
    </PageHeader>

    <!--
      发布记录的覆盖面。这条轴只读 ReplicaSet 的 revision 注解（Deployment
      的滚动）—— StatefulSet / DaemonSet 的更新不进轴。不说清，一整页
      「没有变更」就会被读成「没人发过版」。
    -->
    <p
      v-if="!permissionDenied"
      class="text-xs text-muted-foreground"
      role="note"
    >{{ t('timeline.rolloutsScopeNote') }}</p>

    <!-- 读不到的来源。空 unreadable = 三类都读到了。 -->
    <div
      v-if="!permissionDenied && unreadable.length"
      class="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-xs text-foreground"
      role="status"
    >
      <span class="font-medium">{{ t('timeline.unreadableTitle') }}</span>
      <span class="text-muted-foreground"> · {{ unreadable.map(sourceLabel).join('、') }}</span>
      <span class="block text-muted-foreground">{{ t('timeline.unreadableHint') }}</span>
    </div>

    <PermissionDenied
      v-if="permissionDenied"
      :permission="errorPermission"
      :title="t('timeline.permissionTitle')"
      :description="t('timeline.permissionDescription')"
      :hint="t('timeline.permissionHint')"
    />

    <ErrorState v-else-if="error && !items.length" :message="error" @retry="load" />

    <!-- 密度条与列表是**同一个分支**里的两块：密度条回答「哪一段挤」，
         列表回答「那一段里发生了什么」。两个都要 —— 所以它们在同一个
         `v-else-if` 底下，而不是各自一个分支（各自一个分支会让密度条把
         列表挤掉）。

         **密度条画的是「显示出来的这些条」，不是「全部」。** 后端把事实截到
         `limit` 条（默认 200），所以这张图画的是最近 N 条的时间分布 ——
         截断这件事由上面的副标题说清（「只显示最近 {shown} 条」），而密度条
         自己的 aria-label 里也带着 shown。 -->
    <template v-else-if="items.length">
      <TimelineDensityStrip class="mb-3" :facts="items" :shown="items.length" />

      <div class="rounded-md border border-border bg-card overflow-hidden">
        <ol class="divide-y divide-border">
          <li
            v-for="(f, idx) in items"
            :key="`${f.kind}:${f.at}:${f.subject_name}:${idx}`"
            class="flex items-start gap-3 px-3 py-2"
          >
            <span
              class="acuity-cell mt-1.5 shrink-0"
              :class="kindClass(f.kind, f.severity)"
              aria-hidden="true"
            />
            <time
              class="font-mono text-xs text-muted-foreground tabular-nums whitespace-nowrap w-[7.5rem] shrink-0"
              :datetime="f.at"
              :title="absolute(f.at)"
            >{{ formatRel(f.at) }}</time>
            <div class="min-w-0 flex-1">
              <div class="flex items-center gap-2 flex-wrap">
                <span class="text-xs font-medium text-foreground">{{ f.title }}</span>
                <span class="text-xs text-muted-foreground">{{ kindLabel(f.kind) }}</span>
                <span v-if="f.count && f.count > 1" class="text-xs text-warning">
                  × {{ f.count }}
                </span>
              </div>
              <div class="text-xs text-muted-foreground truncate">
                <span v-if="f.subject_name" class="font-mono">{{ f.subject_name }}</span>
                <span v-if="f.namespace"> · {{ f.namespace }}</span>
                <span v-if="f.detail"> — {{ f.detail }}</span>
              </div>
            </div>
          </li>
        </ol>
      </div>
    </template>

    <LoadingState v-else-if="loading && !data" :message="t('timeline.loading')" />

    <EmptyState
      v-else
      :title="t('timeline.emptyTitle')"
      :description="t('timeline.emptyDescription')"
    >
      <template #icon>
        <History :size="32" :stroke-width="1.5" class="text-muted-foreground" />
      </template>
    </EmptyState>
  </div>
</template>
