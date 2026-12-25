<script setup lang="ts">
/**
 * 聚合日志页「未选定工作负载」时的目标选择器。
 *
 * 以前直接打开 `/logs/aggregate` 只给一句「去工作负载列表找」—— 读者还要
 * 退回列表、在几百行里翻到那一个 Deployment。这里就地给出当前集群/命名空间
 * 下的工作负载（可搜名字、切 kind），点一个直接进入它的聚合日志。
 */
import { onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { Search } from '@lucide/vue'
import { workloadsApi } from '@/api/endpoints'
import type { WorkloadOut } from '@/api/types'
import { Input } from '@/components/ui/input'
import LoadingState from '@/components/common/LoadingState.vue'
import { useDebouncer } from '@/composables/useDebouncer'

const props = defineProps<{ cluster: string | null; namespace: string | null }>()
const emit = defineEmits<{
  select: [target: { kind: string; name: string; namespace: string }]
}>()
const { t } = useI18n()

// ReplicaSet 不放进这里：Deployment 的 Pod 属主就是它的 ReplicaSet，selector
// 指向同一批 Pod，点进来是同一条时间轴；历史版本还多是 0/0 ready 的旧 RS。
const KINDS = ['Deployment', 'StatefulSet', 'DaemonSet'] as const
const kind = ref<string>('Deployment')
const search = ref('')
const appliedSearch = ref('')
const items = ref<WorkloadOut[]>([])
const loading = ref(false)
const error = ref(false)

const debouncer = useDebouncer({ wait: 150, maxWait: 500 })
watch(search, (v) => debouncer.schedule(() => { appliedSearch.value = v }))
watch([kind, appliedSearch, () => props.cluster, () => props.namespace], () => { void load() })
onMounted(load)

async function load(): Promise<void> {
  loading.value = true
  error.value = false
  try {
    const res = await workloadsApi.list({
      cluster: props.cluster,
      namespace: props.namespace || undefined,
      kind: kind.value,
      search: appliedSearch.value || undefined,
      sort: 'name',
      dir: 'asc',
    })
    items.value = res.items.slice(0, 40)
  } catch {
    error.value = true
    items.value = []
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="rounded-card border border-border bg-card p-4 space-y-3">
    <div class="space-y-1">
      <h2 class="text-base font-semibold text-foreground">{{ t('aggregatedLogs.pickerTitle') }}</h2>
      <p class="text-xs text-muted-foreground">{{ t('aggregatedLogs.pickerDescription') }}</p>
    </div>
    <div class="flex flex-wrap items-center gap-2">
      <div class="relative min-w-0 flex-1 sm:max-w-xs">
        <Search :size="14" class="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground pointer-events-none" :stroke-width="1.75" />
        <Input v-model="search" class="pl-8 h-8 text-xs" :placeholder="t('aggregatedLogs.pickerSearchPlaceholder')" :aria-label="t('aggregatedLogs.pickerSearchPlaceholder')" />
      </div>
      <div class="flex flex-wrap items-center gap-1" role="group" :aria-label="t('aggregatedLogs.pickerKindLabel')">
        <button
          v-for="k in KINDS"
          :key="k"
          type="button"
          :aria-pressed="kind === k"
          :class="[
            'min-h-7 px-2.5 rounded-md border text-xs transition-colors ease-app dur-fast focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
            kind === k ? 'border-foreground bg-foreground text-background dark:border-accent dark:bg-accent dark:text-accent-foreground' : 'border-border text-muted-foreground hover:text-foreground hover:bg-state-hover',
          ]"
          @click="kind = k"
        >{{ k }}</button>
      </div>
    </div>

    <LoadingState v-if="loading && !items.length" :message="t('aggregatedLogs.loading')" />
    <p v-else-if="error" class="py-4 text-xs text-warning" role="status">{{ t('state.error') }}</p>
    <p v-else-if="!items.length" class="py-4 text-xs text-muted-foreground">{{ t('state.empty') }}</p>
    <ul v-else class="divide-y divide-border rounded-md border border-border overflow-hidden">
      <li v-for="w in items" :key="`${w.namespace}/${w.name}`">
        <button
          type="button"
          class="w-full flex items-center justify-between gap-3 px-3 py-2 text-left hover:bg-state-hover focus-visible:bg-state-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring transition-colors ease-app dur-fast"
          @click="emit('select', { kind: w.kind, name: w.name, namespace: w.namespace })"
        >
          <span class="min-w-0 truncate">
            <span class="font-mono text-xs text-foreground">{{ w.name }}</span>
            <span class="ml-2 text-xs text-muted-foreground">{{ w.namespace }} · {{ w.kind }}</span>
          </span>
          <span class="text-xs tabular-nums text-muted-foreground shrink-0">
            {{ w.ready_replicas ?? '—' }}/{{ w.desired_replicas ?? '—' }} ready
          </span>
        </button>
      </li>
    </ul>
  </div>
</template>
