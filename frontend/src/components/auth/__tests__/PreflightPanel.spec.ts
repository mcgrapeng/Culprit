/**
 * 登录前置检查面板：未通过时列出失败项 + 通过项压一行；能自动补的项给
 * 「一键完成前置准备」，并把面板里填的代理地址带上去。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import PreflightPanel from '@/components/auth/PreflightPanel.vue'
import { authApi } from '@/api/endpoints'
import { getI18n } from '@/i18n'

vi.mock('@/api/endpoints', () => ({
  authApi: {
    preflight: vi.fn(),
    preparePreflight: vi.fn(),
  },
}))

const i18n = getI18n()

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
  vi.clearAllMocks()
})

afterEach(() => {
  vi.useRealTimers()
})

function mountPanel(props: Record<string, unknown>) {
  return mount(PreflightPanel, {
    props: { provider: 'teleport', ...props },
    global: { plugins: [i18n] },
  })
}

const blockedTeleport = {
  provider: 'teleport',
  ready: false,
  checks: [
    { key: 'tsh_installed', ok: true, label: '服务端已安装 tsh', detail: '', fix: '' },
    {
      key: 'proxy_reachable', ok: false, label: '服务器能连上 Teleport 代理',
      detail: '域名解析失败', fix: '先确认内网 / VPN', fixable: false,
    },
  ],
}

describe('PreflightPanel', () => {
  it('未通过：失败项列 label/detail/fix，通过项压成一行；不可自动修时不给一键准备', async () => {
    vi.mocked(authApi.preflight).mockResolvedValue(blockedTeleport as any)
    const w = mountPanel({ provider: 'teleport' })
    await flushPromises()

    expect(w.find('[data-preflight]').attributes('data-ready')).toBe('false')
    const text = w.text()
    expect(text).toContain('还有 1 项前置准备未完成')
    expect(text).toContain('服务器能连上 Teleport 代理')
    expect(text).toContain('域名解析失败')
    expect(text).toContain('先确认内网 / VPN')
    expect(text).toContain('已通过 1 项')
    expect(w.find('[data-preflight-prepare]').exists()).toBe(false)
  })

  it('有可自动补的项：填上代理地址 → 一键准备带上它，换成新的检查结果', async () => {
    vi.mocked(authApi.preflight).mockResolvedValue({
      provider: 'teleport',
      ready: false,
      checks: [
        {
          key: 'proxy_configured', ok: false, label: '已配置 Teleport 代理',
          detail: 'TELEPORT_PROXY 为空', fix: '在下面填上代理地址', fixable: true,
        },
      ],
    } as any)
    vi.mocked(authApi.preparePreflight).mockResolvedValue({
      provider: 'teleport',
      ready: true,
      checks: [{ key: 'proxy_configured', ok: true, label: '已配置 Teleport 代理', detail: '', fix: '' }],
    } as any)

    const w = mountPanel({ provider: 'teleport' })
    await flushPromises()

    // 代理地址是必填的：没填之前按钮点不了
    const btn = w.find('[data-preflight-prepare]')
    expect(btn.exists()).toBe(true)
    expect(btn.attributes('disabled')).toBeDefined()

    await w.find('#login-teleport-proxy').setValue('proxy.example.com:443')
    expect(btn.attributes('disabled')).toBeUndefined()
    await btn.trigger('click')
    await flushPromises()

    expect(authApi.preparePreflight).toHaveBeenCalledWith('teleport', {
      proxy: 'proxy.example.com:443',
    })
    expect(w.find('[data-preflight]').attributes('data-ready')).toBe('true')
    expect(w.text()).toContain('登录前置检查通过')
    expect(w.find('[data-preflight-prepare]').exists()).toBe(false)
  })

  it('准备失败时显示后端给的原因', async () => {
    vi.mocked(authApi.preflight).mockResolvedValue({
      provider: 'teleport',
      ready: false,
      checks: [
        { key: 'auth_mode', ok: false, label: '认证方式', detail: '', fix: '', fixable: true },
      ],
    } as any)
    vi.mocked(authApi.preparePreflight).mockRejectedValue({
      response: { status: 400, data: { detail: { code: 'invalid_proxy', message: '代理地址应形如 proxy.example.com:443' } } },
    })

    const w = mountPanel({ provider: 'teleport' })
    await flushPromises()
    await w.find('[data-preflight-prepare]').trigger('click')
    await flushPromises()

    expect(w.text()).toContain('代理地址应形如 proxy.example.com:443')
  })

  it('表单上下文变了（去抖后）重新检查，并把上下文传给 preflight', async () => {
    vi.mocked(authApi.preflight).mockResolvedValue({ provider: 'credentials', ready: true, checks: [] } as any)
    vi.useFakeTimers()

    const w = mountPanel({ provider: 'credentials', params: { server: '' } })
    await vi.advanceTimersByTimeAsync(0)
    expect(authApi.preflight).toHaveBeenCalledTimes(1)
    expect(authApi.preflight).toHaveBeenLastCalledWith('credentials', {})

    await w.setProps({ params: { server: 'https://k8s.internal:6443' } })
    await vi.advanceTimersByTimeAsync(600)
    expect(authApi.preflight).toHaveBeenCalledTimes(2)
    expect(authApi.preflight).toHaveBeenLastCalledWith('credentials', {
      server: 'https://k8s.internal:6443',
    })
  })

  it('换输入模式（kubeconfig ↔ server）即使两边都空也要重新查一次', async () => {
    vi.mocked(authApi.preflight).mockResolvedValue({ provider: 'credentials', ready: true, checks: [] } as any)
    vi.useFakeTimers()

    const w = mountPanel({ provider: 'credentials', params: { kubeconfig: '' } })
    await vi.advanceTimersByTimeAsync(0)
    expect(authApi.preflight).toHaveBeenCalledTimes(1)

    await w.setProps({ params: { server: '' } })
    await vi.advanceTimersByTimeAsync(600)
    expect(authApi.preflight).toHaveBeenCalledTimes(2)
    expect(authApi.preflight).toHaveBeenLastCalledWith('credentials', {})
  })

  it('全部通过：只留一行，没有一键准备按钮', async () => {
    vi.mocked(authApi.preflight).mockResolvedValue({
      provider: 'credentials',
      ready: true,
      checks: [{ key: 'private_network', ok: true, label: '服务端允许连接内网 / 私网集群', detail: '', fix: '' }],
    } as any)
    const w = mountPanel({ provider: 'credentials' })
    await flushPromises()

    expect(w.find('[data-preflight]').attributes('data-ready')).toBe('true')
    expect(w.text()).toContain('登录前置检查通过')
    expect(w.find('[data-preflight-prepare]').exists()).toBe(false)
    expect(w.text()).not.toContain('服务端允许连接内网')
  })
})
