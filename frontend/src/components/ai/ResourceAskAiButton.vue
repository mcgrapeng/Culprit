<script setup lang="ts">
/**
 * 行级「问 AI」入口（Service / Ingress / 工作负载 / PVC / HPA）。
 *
 * 点击时先拉一份服务端实时组装的事实放进面板预览；真正提交时 AIPanel
 * 会走 `POST /ai/resources/...` 由后端重新实时读取，前端不传 `context` 给模型。
 * 若列表没读到（403/网络错），也照样打开面板把「读不到」如实显示出来，
 * 不让读者对着空按钮猜原因。
 */
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { Bot, LoaderCircle } from '@lucide/vue'
import { aiApi } from '@/api/endpoints'
import { useAiStore } from '@/stores/ai'
import { useClusterStore } from '@/stores/cluster'

const props = defineProps<{
  kind: string
  namespace: string
  name: string
}>()
const { t } = useI18n()
const loading = ref(false)

async function open(): Promise<void> {
  if (loading.value) return
  const ai = useAiStore()
  const cluster = useClusterStore()
  loading.value = true
  try {
    const ctx = await aiApi.resourceContext(
      cluster.activeCluster, props.kind, props.namespace, props.name,
    )
    if (!ctx.found) {
      openWithNotice(ai, `${ctx.kind} ${ctx.namespace}/${ctx.name} not found`)
      return
    }
    ai.openAnalyze({
      kind: 'resource',
      resourceKind: props.kind,
      namespace: props.namespace,
      name: props.name,
      logContent: '',
      // 预览文本仅供面板展示；提交由 POST 路由重新读后端实时事实。
      context: ctx.prompt,
      contextIsUserSupplied: false,
      contextSummary: `${ctx.kind} ${ctx.namespace}/${ctx.name} · ${ctx.verdict_tone}${ctx.verdict_issue ? ` / ${ctx.verdict_issue}` : ''}`,
      scope: `kind=${ctx.kind}`,
    })
  } catch (e: any) {
    const status = e?.response?.status
    openWithNotice(
      ai,
      status === 403 ? 'permission denied reading cluster facts' : 'unreadable cluster facts',
    )
  } finally {
    loading.value = false
  }
}

function openWithNotice(ai: ReturnType<typeof useAiStore>, notice: string): void {
  const denied = notice === 'permission denied reading cluster facts'
  ai.openAnalyze({
    kind: 'resource',
    resourceKind: props.kind,
    namespace: props.namespace,
    name: props.name,
    logContent: '',
    context: notice,
    // This notice is client-generated text, not server-read cluster state.
    contextIsUserSupplied: true,
    contextSummary: `${props.kind} ${props.namespace}/${props.name} · ${notice}`,
    scope: `kind=${props.kind}`,
    logPermission: denied ? `${props.kind} read` : null,
    previewError: denied ? null : notice,
  })
}
</script>

<template>
  <button
    type="button"
    class="inline-flex items-center gap-1 min-h-6 px-1.5 rounded-md text-xs text-muted-foreground hover:text-foreground hover:bg-state-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring transition-colors ease-app dur-fast"
    :aria-label="t('dashboard.askAiAbout', { topic: `${kind} ${namespace}/${name}` })"
    :title="t('ai.resourceAnalysisTitle')"
    :disabled="loading"
    @click.stop="open"
  >
    <LoaderCircle v-if="loading" :size="13" :stroke-width="1.75" class="animate-spin" aria-hidden="true" />
    <Bot v-else :size="13" :stroke-width="1.75" aria-hidden="true" />
    <span class="hidden xl:inline">{{ t('ai.askAiResource') }}</span>
  </button>
</template>
