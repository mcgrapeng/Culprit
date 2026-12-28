import { describe, expect, it, vi } from 'vitest'
import { logsApi } from '@/api/endpoints'
import { http } from '@/api/client'

describe('logsApi.streamUrl', () => {
  it('builds SSE URL with cluster + container + tail', () => {
    const url = logsApi.streamUrl('c1', 'default', 'p1', 'app', 200)
    expect(url).toContain('/api/v1/pods/default/p1/logs/stream')
    expect(url).toContain('context=c1')
    expect(url).toContain('container=app')
    expect(url).toContain('tail_lines=200')
  })

  it('omits cluster when null', () => {
    const url = logsApi.streamUrl(null, 'ns', 'p', undefined, 100)
    expect(url).not.toContain('context=')
    expect(url).toContain('tail_lines=100')
  })

  it('encodes namespace and pod name', () => {
    const url = logsApi.streamUrl(null, 'my ns/x', 'pod#1')
    expect(url).toContain(encodeURIComponent('my ns/x'))
    expect(url).toContain(encodeURIComponent('pod#1'))
  })

  it('carries since/until bounds so the live stream honours the window end', () => {
    const url = logsApi.streamUrl(null, 'ns', 'p', null, 200, '6h', '2026-01-02T03:00:00Z')
    expect(url).toContain('since=6h')
    expect(url).toContain(encodeURIComponent('2026-01-02T03:00:00Z'))
  })
})

describe('logsApi.aggregate', () => {
  const base = { namespace: 'default', name: 'web' }

  it('since 进查询参数；不限（null）时不带这个参数', async () => {
    const get = vi.spyOn(http, 'get').mockResolvedValue({ data: {} } as never)
    try {
      await logsApi.aggregate({ ...base, since: '5m' })
      expect(get.mock.calls[0][1]!.params).toMatchObject({ since: '5m' })

      await logsApi.aggregate({ ...base, since: null })
      expect((get.mock.calls[1][1]!.params as { since?: string }).since).toBeUndefined()
    } finally {
      get.mockRestore()
    }
  })

  it('until 进查询参数；未设（null / undefined）时不带这个参数', async () => {
    const get = vi.spyOn(http, 'get').mockResolvedValue({ data: {} } as never)
    try {
      await logsApi.aggregate({ ...base, until: '2026-01-01T00:00:00Z' })
      expect(get.mock.calls[0][1]!.params).toMatchObject({ until: '2026-01-01T00:00:00Z' })

      await logsApi.aggregate({ ...base, until: null })
      expect((get.mock.calls[1][1]!.params as { until?: string }).until).toBeUndefined()
      await logsApi.aggregate(base)
      expect((get.mock.calls[2][1]!.params as { until?: string }).until).toBeUndefined()
    } finally {
      get.mockRestore()
    }
  })
})