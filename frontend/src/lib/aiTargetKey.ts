/**
 * AI 答案属于哪个目标 —— 一条答案只能被导进它自己的那份报告里。
 *
 * 面板（`AIPanel.vue` 的 `currentTargetKey`）与导出（`PodDetailView.vue`）
 * 必须用**同一份**拼法：两处各写一遍就会漂，而漂了的后果是把上一问的答案
 * 当成本次的结论写进报告 —— 那是这个产品一直在避免的「关于集群的假话」。
 */
export interface AiTargetParts {
  kind?: string | null
  workloadKind?: string | null
  resourceKind?: string | null
  cluster?: string | null
  namespace?: string | null
  name?: string | null
  /** 粘贴片段的身份（长度 + 前 32 字）—— 片段没有 namespace/name。 */
  snippetKey?: string | null
}

export function aiTargetKey(p: AiTargetParts): string {
  return [
    p.kind ?? 'pod',
    p.workloadKind ?? '',
    p.resourceKind ?? '',
    p.cluster ?? '',
    p.namespace ?? '',
    p.name ?? '',
    p.snippetKey ?? '',
  ].join('|')
}
