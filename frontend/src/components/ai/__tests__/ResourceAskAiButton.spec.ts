import { describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import ResourceAskAiButton from '../ResourceAskAiButton.vue'
import { getI18n } from '@/i18n'
import { useAiStore } from '@/stores/ai'

const resourceContext = vi.fn()
vi.mock('@/api/endpoints', () => ({
  aiApi: { resourceContext: (...a: unknown[]) => resourceContext(...a) },
}))
vi.mock('@/stores/cluster', async () => {
  const { reactive } = await import('vue')
  const s = reactive({ activeCluster: 'prod-1' })
  return { useClusterStore: () => s }
})

describe('ResourceAskAiButton', () => {
  it('点击拉服务端事实并打开 resource AI 面板，contextIsUserSupplied 为 false', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    resourceContext.mockResolvedValue({
      kind: 'Service', namespace: 'prod', name: 'web', cluster: 'prod-1',
      found: true, verdict_tone: 'error', verdict_issue: 'no_endpoints',
      unavailable: [], prompt: '# Resource: Service prod/web\nendpoint_count: 0',
    })
    const i18n = getI18n()
    const w = mount(ResourceAskAiButton, {
      props: { kind: 'Service', namespace: 'prod', name: 'web' },
      global: { plugins: [i18n, pinia] },
    })
    await w.find('button').trigger('click')
    await flushPromises()
    expect(resourceContext).toHaveBeenCalledWith('prod-1', 'Service', 'prod', 'web')
    const ai = useAiStore()
    expect(ai.open).toBe(true)
    expect(ai.pod?.kind).toBe('resource')
    expect(ai.pod?.resourceKind).toBe('Service')
    expect(ai.pod?.context).toContain('endpoint_count: 0')
    expect(ai.pod?.contextIsUserSupplied).toBe(false)
  })

  it('读取被 403 拒绝时打开面板并标明权限读不到，不伪装空状态', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    resourceContext.mockRejectedValue(Object.assign(new Error('forbidden'), { response: { status: 403 } }))
    const i18n = getI18n()
    const w = mount(ResourceAskAiButton, {
      props: { kind: 'Ingress', namespace: 'prod', name: 'web-ingress' },
      global: { plugins: [i18n, pinia] },
    })
    await w.find('button').trigger('click')
    await flushPromises()
    const ai = useAiStore()
    expect(ai.open).toBe(true)
    expect(ai.pod?.logPermission).toBeTruthy()
  })

  it('对象不存在时标记 previewError 且不伪装成集群事实', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    resourceContext.mockResolvedValue({
      kind: 'Service', namespace: 'prod', name: 'gone', cluster: 'prod-1',
      found: false, verdict_tone: '', verdict_issue: null,
      unavailable: ["not found in namespace 'prod'"], prompt: '',
    })
    const i18n = getI18n()
    const w = mount(ResourceAskAiButton, {
      props: { kind: 'Service', namespace: 'prod', name: 'gone' },
      global: { plugins: [i18n, pinia] },
    })
    await w.find('button').trigger('click')
    await flushPromises()
    const ai = useAiStore()
    expect(ai.open).toBe(true)
    expect(ai.pod?.previewError).toContain('not found')
    expect(ai.pod?.contextIsUserSupplied).toBe(true)
    expect(ai.pod?.logPermission).toBeNull()
  })
})
