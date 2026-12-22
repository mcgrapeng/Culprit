import { describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import WorkloadTargetPicker from '../WorkloadTargetPicker.vue'
import { getI18n } from '@/i18n'

const listMock = vi.fn()
vi.mock('@/api/endpoints', () => ({
  workloadsApi: { list: (...a: unknown[]) => listMock(...a) },
}))

function mountPicker() {
  const i18n = getI18n()
  i18n.global.locale.value = 'zh-CN'
  return mount(WorkloadTargetPicker, {
    props: { cluster: 'demo-cluster', namespace: 'default' },
    global: { plugins: [i18n] },
  })
}

describe('WorkloadTargetPicker', () => {
  it('直接打开聚合日志页时列出可搜索的工作负载，点击交出跳转目标', async () => {
    listMock.mockResolvedValue({
      total: 2, facets: { all: 2 }, scope_total: 2,
      items: [
        { kind: 'Deployment', name: 'api-server', namespace: 'default', desired_replicas: 3, ready_replicas: 3, available_replicas: 3, updated_replicas: 3, verdict_tone: 'success', verdict_issue: null },
        { kind: 'Deployment', name: 'checkout', namespace: 'default', desired_replicas: 4, ready_replicas: 1, available_replicas: 1, updated_replicas: 1, verdict_tone: 'warning', verdict_issue: 'partial_ready' },
      ],
    })
    const w = mountPicker()
    await flushPromises()
    expect(listMock).toHaveBeenCalledWith(expect.objectContaining({ cluster: 'demo-cluster', namespace: 'default', kind: 'Deployment' }))
    expect(w.text()).toContain('api-server')
    expect(w.text()).toContain('checkout')

    const btn = w.findAll('button').find((b) => b.text().includes('checkout'))
    expect(btn).toBeTruthy()
    await btn!.trigger('click')
    expect(w.emitted('select')?.[0]).toEqual([{ kind: 'Deployment', name: 'checkout', namespace: 'default' }])
  })
})
