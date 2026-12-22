/**
 * 聚合日志的 AI 引用角标跳转。
 *
 * - 按 `[pod/container] content` 整行精确匹配屏幕可见行；
 * - 被当前筛选挡住时，先确认整条轴里有它，再用 `persist: false` 清筛选露出
 *   （不清 sessionStorage 里读者留的筛选）；
 * - 真的不在轴上才 toast，不谎称「那一行不见了」；
 * - 高亮按内容 key 记，2.6s 后自动消褪。
 */
import { onUnmounted, ref, watch, type Ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { toast } from 'vue-sonner'
import { useAiStore } from '@/stores/ai'
import { citationPlainText } from '@/domain/services/aiCitations'
import type { AggregatedLineOut } from '@/api/types'

export function useLogCitationReveal(opts: {
  items: Ref<readonly AggregatedLineOut[]>
  visibleLines: Ref<readonly AggregatedLineOut[]>
  clearAllFilters: (opts?: { persist?: boolean }) => void
}) {
  const ai = useAiStore()
  const { t } = useI18n()
  const citedKey = ref<string | null>(null)
  const citedSeq = ref(0)
  let citedTimer: ReturnType<typeof setTimeout> | null = null

  const lineText = (l: AggregatedLineOut) => `[${l.pod}/${l.container}] ${l.content}`

  watch(() => ai.citeSeq, (n) => {
    if (!n || !ai.citeLine) return
    const needle = citationPlainText(ai.citeLine)
    ai.clearCite()
    citedKey.value = null
    if (citedTimer) { clearTimeout(citedTimer); citedTimer = null }

    const findVisible = () => opts.visibleLines.value.find((l) => citationPlainText(`[${l.pod}/${l.container}] ${l.content}`) === needle)
    let hit = findVisible()
    if (!hit && opts.items.value.some((l) => citationPlainText(lineText(l)) === needle)) {
      opts.clearAllFilters({ persist: false })
      hit = findVisible()
    }
    if (!hit) {
      toast.error(t('log.citeLineGone'))
      return
    }
    citedKey.value = lineText(hit)
    citedSeq.value++
    citedTimer = setTimeout(() => { citedKey.value = null }, 2600)
  })

  onUnmounted(() => { if (citedTimer) clearTimeout(citedTimer) })
  return { citedKey, citedSeq }
}
