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
    expect(res).toEqual({
      answer: '根因是 selector 不匹配', model: 'm1', redactedCount: 2,
      inputTokens: null, outputTokens: null,
    })
    expect(analyzeResource).toHaveBeenCalledWith('c1', 'Service', 'prod', 'web', 3, '为何不通', '', undefined, undefined)
  })

  it('非 resource 目标 isResource 为 false', () => {
    expect(useResourceTarget(() => ({ kind: 'node' })).isResource.value).toBe(false)
    expect(useResourceTarget(() => null).isResource.value).toBe(false)
  })
})
