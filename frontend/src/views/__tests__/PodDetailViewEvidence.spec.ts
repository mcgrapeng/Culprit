/**
 * 「导出证据包」入口的行为。
 *
 * 这一层要验的是：按钮在、点了会请求服务端生成的那一份、拿到的是文件、
 * 失败时说出来、没有 evidence.export 时说清缺哪一项权限。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'

const routerMock = vi.hoisted(() => ({ replace: vi.fn(), push: vi.fn() }))
const toastMock = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))
const exportPod = vi.hoisted(() => vi.fn())
const download = vi.hoisted(() => vi.fn())

vi.mock('vue-router', async (orig) => {
  const actual = await orig<typeof import('vue-router')>()
  return {
    ...actual,
    useRoute: () => ({
      query: {},
      path: '/pods/default/cache-001',
      params: { name: 'cache-001', namespace: 'default' },
    }),
    useRouter: () => routerMock,
  }
})

vi.mock('@/stores/cluster', async () => {
  const { reactive } = await import('vue')
  const obj: any = reactive({ activeCluster: 'demo-cluster', activeNamespace: 'default' })
  return { useClusterStore: () => obj }
})

vi.mock('@/api/endpoints', () => ({
  podsApi: {
    get: vi.fn(async () => ({
      name: 'cache-001', namespace: 'default', phase: 'Running', node: 'node-1',
      pod_ip: '10.0.0.1', age_seconds: 60, created_at: '2026-01-01T00:00:00Z',
      reason: null, message: null, labels: {}, restart_count: 0,
      owner_kind: 'ReplicaSet', owner_name: 'rs-1',
      containers: [{ name: 'app', image: 'img:1', ready: true, state: 'running', reason: null }],
      cluster: 'demo-cluster',
    })),
  },
  eventsApi: { list: vi.fn(async () => []) },
  aiApi: { listProviders: vi.fn(async () => []) },
  favoritesApi: { list: vi.fn(async () => []), add: vi.fn(), remove: vi.fn() },
  evidenceApi: { exportPod },
}))

vi.mock('vue-sonner', () => ({ toast: toastMock }))
vi.mock('@/lib/download', () => ({ downloadTextFile: download, evidenceFilename: () => 'x.html' }))

vi.mock('@/composables/usePodLogs', async () => {
  const { ref } = await import('vue')
  return {
    usePodLogs: () => ({
      lines: ref([]), streaming: ref(false), error: ref(null), errorPermission: ref(null),
      unreadCount: ref(0), start: vi.fn(), close: vi.fn(), clear: vi.fn(),
      loadEarlier: vi.fn(),
    }),
  }
})

import PodDetailView from '../PodDetailView.vue'
import { createPinia } from 'pinia'
import { getI18n } from '@/i18n'

const i18n = getI18n()

function mountView() {
  return mount(PodDetailView, {
    global: {
      stubs: { RouterLink: true },
      plugins: [i18n, createPinia()],
    },
  })
}

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
  exportPod.mockReset()
  download.mockReset()
  toastMock.success.mockReset()
  toastMock.error.mockReset()
})

describe('PodDetailView evidence export', () => {
  it('the export button is in the toolbar', async () => {
    const w = mountView()
    await flushPromises()
    expect(w.find('[aria-label="导出证据包"]').exists()).toBe(true)
  })

  it('clicking it requests the server-built file and downloads it', async () => {
    exportPod.mockResolvedValue('<!DOCTYPE html><html>…</html>')
    const w = mountView()
    await flushPromises()
    await w.find('[aria-label="导出证据包"]').trigger('click')
    await flushPromises()
    expect(exportPod).toHaveBeenCalledWith(
      'demo-cluster', 'default', 'cache-001',
      expect.objectContaining({ aiAnswer: '', aiModel: '' }),
    )
    expect(download).toHaveBeenCalledWith(
      'x.html', '<!DOCTYPE html><html>…</html>',
    )
    expect(toastMock.success).toHaveBeenCalled()
  })

  it('a permission denial names the missing permission instead of a raw object', async () => {
    exportPod.mockRejectedValue({
      response: { status: 403, data: { detail: { code: 'forbidden', permission: 'evidence.export', message: '没有权限' } } },
    })
    const w = mountView()
    await flushPromises()
    await w.find('[aria-label="导出证据包"]').trigger('click')
    await flushPromises()
    expect(toastMock.error).toHaveBeenCalled()
    const msg = toastMock.error.mock.calls[0][0] as string
    expect(msg).toContain('evidence.export')
  })
})
