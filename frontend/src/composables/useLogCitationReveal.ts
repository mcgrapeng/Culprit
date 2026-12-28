/**
 * 聚合日志的 AI 引用角标跳转。
 *
 * - 按**发给模型的那一行**（`<ISO> [<LEVEL>] [<pod>/<container>] <内容>`）整行
 *   精确匹配 —— 与 `attributedEvidenceLine` 是同一份契约的两端。归属前缀必须
 *   留着：两个副本写出同一句话时，剥掉它就会跳到错的那一行；
 * - 被当前筛选挡住时，先确认整条轴里有它，再用 `persist: false` 清筛选露出
 *   （不清 sessionStorage 里读者留的筛选）；
 * - 真的不在轴上才 toast，不谎称「那一行不见了」；
 * - 高亮按内容 key 记，2.6s 后自动消褪。
 */
import { onUnmounted, ref, watch, type Ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { toast } from 'vue-sonner'
import { useAiStore } from '@/stores/ai'
import { attributedEvidenceLine, citationPlainText } from '@/domain/services/aiCitations'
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

  watch(() => ai.citeSeq, (n) => {
    if (!n || !ai.citeLine) return
    const needle = citationPlainText(ai.citeLine)
    ai.clearCite()
    citedKey.value = null
    if (citedTimer) { clearTimeout(citedTimer); citedTimer = null }

    const findVisible = () => opts.visibleLines.value
      .find((l) => citationPlainText(attributedEvidenceLine(l)) === needle)
    let hit = findVisible()
    if (!hit && opts.items.value.some((l) => citationPlainText(attributedEvidenceLine(l)) === needle)) {
      opts.clearAllFilters({ persist: false })
      hit = findVisible()
    }
    if (!hit) {
      toast.error(t('log.citeLineGone'))
      return
    }
    // 舞台定位用的 key —— 与 `AggregatedLogStage` 的 `data-cite-key` 同一份。
    citedKey.value = `[${hit.pod}/${hit.container}] ${hit.content}`
    citedSeq.value++
    citedTimer = setTimeout(() => { citedKey.value = null }, 2600)
  })

  onUnmounted(() => { if (citedTimer) clearTimeout(citedTimer) })
  return { citedKey, citedSeq }
}
