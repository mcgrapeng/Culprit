import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'

const analyzeResourceStream = vi.fn()
vi.mock('@/api/endpoints', () => ({
  aiApi: {
    resourceContext: vi.fn(),
    analyzeResourceStream: (...a: unknown[]) => analyzeResourceStream(...a),
  },
}))

import { useResourceTarget } from '../useResourceTarget'

describe('useResourceTarget', () => {
  beforeEach(() => analyzeResourceStream.mockReset())

  it('提交走流式接口，问题与范围原样传过去', async () => {
    analyzeResourceStream.mockImplementation(async () => {})
    const pod = ref({ kind: 'resource', resourceKind: 'Service' })
    const { isResource, submitResource } = useResourceTarget(() => pod.value)
    expect(isResource.value).toBe(true)
    const onDelta = vi.fn()
    await submitResource({
      cluster: 'c1', namespace: 'prod', kind: 'Service', name: 'web',
      providerId: 3, question: '为何不通', onDelta,
    })
    expect(analyzeResourceStream).toHaveBeenCalledTimes(1)
    const args = analyzeResourceStream.mock.calls[0] as unknown[]
    expect(args.slice(0, 6)).toEqual(['c1', 'Service', 'prod', 'web', 3, '为何不通'])
    // 第 7 项是 onDelta —— 面板靠它把逐字答案写进界面。
    expect(args[6]).toBe(onDelta)
    // 最后一项是 scope（这里没给，是 undefined）。
    expect(args[args.length - 1]).toBeUndefined()
  })

  it('给了取证条件与 scope 就原样往下传', async () => {
    analyzeResourceStream.mockImplementation(async () => {})
    const pod = ref({ kind: 'resource', resourceKind: 'Service' })
    const { submitResource } = useResourceTarget(() => pod.value)
    const retrieval = { namespace: 'prod', query: 'level:err', since: '', until: '',
                        container: '', pod: '', tail_lines: 200, limit: 200, previous: false }
    const onDelta = vi.fn()
    await submitResource({
      cluster: 'c1', namespace: 'prod', kind: 'Service', name: 'web',
      providerId: 3, question: '为何不通', scope: 'kind=Service', retrieval, onDelta,
    })
    const args = analyzeResourceStream.mock.calls[0] as unknown[]
    // 倒数第二项是取证，最后一项是 scope。
    expect(args[args.length - 2]).toEqual(retrieval)
    expect(args[args.length - 1]).toBe('kind=Service')
  })

  it('非 resource 目标 isResource 为 false', () => {
    expect(useResourceTarget(() => ({ kind: 'node' })).isResource.value).toBe(false)
    expect(useResourceTarget(() => null).isResource.value).toBe(false)
  })
})
