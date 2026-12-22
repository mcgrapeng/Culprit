<script setup lang="ts">
/**
 * 聚合日志舞台底部的行详情抽屉条 —— 承载展开态，不撑高虚拟窗口里的行。
 */
import { ref, onUnmounted } from 'vue'
import { useI18n } from 'vue-i18n'
import { Copy, Check, X } from '@lucide/vue'

const props = defineProps<{
  timestamp: string
  pod: string
  container: string
  severity: string
  /** 已去 ANSI 的完整日志正文。 */
  content: string
}>()
const emit = defineEmits<{
  close: []
  filterAttribution: [pod: string, container: string]
}>()
const { t } = useI18n()

const copied = ref(false)
let copyTimer: ReturnType<typeof setTimeout> | null = null
onUnmounted(() => { if (copyTimer) clearTimeout(copyTimer) })

async function copyDetail(): Promise<void> {
  try {
    await navigator.clipboard.writeText(`[${props.pod}/${props.container}] ${props.content}`)
    copied.value = true
    if (copyTimer) clearTimeout(copyTimer)
    copyTimer = setTimeout(() => { copied.value = false }, 1600)
  } catch { /* 剪贴板被拒时不伪造已复制 */ }
}
</script>

<template>
  <div
    class="border-t border-border bg-card px-3 py-2.5 space-y-2 text-xs"
    role="region"
    :aria-label="t('aggregatedLogs.detailTitle')"
  >
    <div class="flex flex-wrap items-center gap-2">
      <span class="font-medium text-foreground">{{ t('aggregatedLogs.detailTitle') }}</span>
      <span class="font-mono text-muted-foreground">{{ timestamp }} · {{ pod }}/{{ container }} · {{ severity }}</span>
      <div class="ml-auto flex items-center gap-1.5">
        <button
          type="button"
          class="inline-flex items-center gap-1 min-h-7 px-2 rounded-md border border-border text-muted-foreground hover:text-foreground hover:bg-state-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          @click="emit('filterAttribution', pod, container)"
        >{{ t('aggregatedLogs.filterByThisPod') }}</button>
        <button
          type="button"
          class="inline-flex items-center gap-1 min-h-7 px-2 rounded-md border border-border text-muted-foreground hover:text-foreground hover:bg-state-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          @click="copyDetail"
        >
          <Check v-if="copied" :size="14" :stroke-width="2" class="text-success" aria-hidden="true" />
          <Copy v-else :size="14" :stroke-width="1.75" aria-hidden="true" />
          <span>{{ copied ? t('aggregatedLogs.copiedOk') : t('aggregatedLogs.copyLine') }}</span>
        </button>
        <button
          type="button"
          class="inline-flex items-center justify-center size-7 rounded-md text-muted-foreground hover:text-foreground hover:bg-state-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          :aria-label="t('aggregatedLogs.detailClose')"
          @click="emit('close')"
        >
          <X :size="14" :stroke-width="2" aria-hidden="true" />
        </button>
      </div>
    </div>
    <pre class="whitespace-pre-wrap break-all font-mono text-xs text-foreground bg-background rounded-md border border-border p-2 max-h-48 overflow-auto select-text">[{{ pod }}/{{ container }}] {{ content }}</pre>
  </div>
</template>
