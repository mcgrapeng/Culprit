import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'

const analyzeResource = vi.fn()
vi.mock('@/api/endpoints', () => ({
  aiApi: {
    resourceContext: vi.fn(),
    analyzeResource: (...a: unknown[]) => analyzeResource(...a),
  },
}))

import { useResourceTarget } from '../useResourceTarget'

describe('useResourceTarget', () => {
  beforeEach(() => analyzeResource.mockReset())

  it('提交调用 analyzeResource 且不传前端 context，返回答案与脱敏数', async () => {
    analyzeResource.mockResolvedValue({ answer: '根因是 selector 不匹配', model: 'm1', redacted_count: 2 })
    const pod = ref({ kind: 'resource', resourceKind: 'Service' })
    const { isResource, submitResource } = useResourceTarget(() => pod.value)
    expect(isResource.value).toBe(true)
    const res = await submitResource({ cluster: 'c1', namespace: 'prod', kind: 'Service', name: 'web', providerId: 3, question: '为何不通' })
    // 用量一并带回：provider 没报时是 null（不是 0），面板据此决定要不要显示这一项。
    // `truncated` 同理：后端没报就是 false —— 一份完整的答案不会被标成被截断。
    expect(res).toEqual({
      answer: '根因是 selector 不匹配', model: 'm1', redactedCount: 2,
      truncated: false,
      inputTokens: null, outputTokens: null,
      retrievalUnreadablePods: [], retrievalSkippedPods: [],
      retrievalScanDropped: 0, retrievalBudgetDropped: 0,
      retrievalLines: [],
      retrievalQuery: '', retrievalNamespace: '',
      retrievalSince: '', retrievalUntil: '',
      retrievalPodsRead: 0, retrievalPodsTotal: 0,
    })
    // 最后一项是**服务端取证**：没给就是 undefined —— 不取证时请求与以前逐字
    // 不变（一个字节的日志都不读）。
    expect(analyzeResource).toHaveBeenCalledWith('c1', 'Service', 'prod', 'web', 3, '为何不通', '', undefined, undefined, undefined)
  })

  it('给了取证条件就原样传给 analyzeResource', async () => {
    analyzeResource.mockResolvedValue({ answer: 'ok', model: 'm1', redacted_count: 0 })
    const pod = ref({ kind: 'resource', resourceKind: 'Service' })
    const { submitResource } = useResourceTarget(() => pod.value)
    const retrieval = { namespace: 'prod', query: 'level:err', since: '', until: '',
                        container: '', pod: '', tail_lines: 200, limit: 200, previous: false }
    await submitResource({
      cluster: 'c1', namespace: 'prod', kind: 'Service', name: 'web',
      providerId: 3, question: '为何不通', retrieval,
    })
    const args = analyzeResource.mock.calls[0]
    expect(args[args.length - 1]).toEqual(retrieval)
  })

  it('后端报告答案被截断时如实带回 truncated: true', async () => {
    // 面板靠这个字段把「答案在 max_tokens 处被砍短」告诉读者；非流式这条路
    // 以前完全看不到它，截断的根因穿着完整结论的衣服出场。
    analyzeResource.mockResolvedValue({
      answer: '根因是 selector 不匹配，但接下来', model: 'm1', redacted_count: 0, truncated: true,
    })
    const pod = ref({ kind: 'resource', resourceKind: 'Service' })
    const { submitResource } = useResourceTarget(() => pod.value)
    const res = await submitResource({ cluster: 'c1', namespace: 'prod', kind: 'Service', name: 'web', providerId: 3, question: '为何不通' })
    expect(res.truncated).toBe(true)
  })

  it('非 resource 目标 isResource 为 false', () => {
    expect(useResourceTarget(() => ({ kind: 'node' })).isResource.value).toBe(false)
    expect(useResourceTarget(() => null).isResource.value).toBe(false)
  })
})
