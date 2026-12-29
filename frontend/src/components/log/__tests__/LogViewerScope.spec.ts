/**
 * 范围声明（scope）的组件级契约 —— 读者与模型看到同一句「这些行是怎么来的」。
 *
 * `lib/logScope.ts` 的单元测试钉住了 `buildLogScope` 这个纯函数，但组件
 * **把哪一份状态喂给它**是另一件事：`LogViewer` 有一个 `until` prop（窗口
 * 上界），而它一度没进 scope —— 于是读者在看一个**闭合窗口**（`since` +
 * `until`），模型只收到 `since=5m`，会把「到那一刻为止的五分钟」当成
 * 「到此刻为止的五分钟」，并把窗口外发生的事说成窗口内的事（模型不知道
 * 那些行根本不在证据里）。
 *
 * 聚合日志页一直有 `until=`（`aggregatedLogScope.ts`），缺的那一块在单 Pod
 * 这条路上。这个文件钉住的就是那一条接缝：**`until` prop 变了，发出的
 * scope 必须跟着变**。
 *
 * 观察面是 `update:scope` 事件 —— 那是组件把范围声明交给调用方（Pod 详情
 * 页再交给 AI store）的唯一出口。
 */
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { enableAutoUnmount, mount } from '@vue/test-utils'
import LogViewer from '../LogViewer.vue'
import type { LogLineOut } from '@/api/types'
import { getI18n } from '@/i18n'

enableAutoUnmount(afterEach)

const i18n = getI18n()

const UNTIL = '2026-01-01T00:00:00Z'

function line(severity: LogLineOut['severity'], content = `msg-${severity}`): LogLineOut {
  return {
    timestamp: '2026-01-01T00:00:00Z',
    severity,
    container: 'main',
    content,
  }
}

/** 挂一个面板，把最近一次发出的 scope 读出来。 */
function emittedScope(props: Record<string, unknown>): string {
  const wrapper = mount(LogViewer, {
    props: { lines: [line('info'), line('error')], unreadCount: 0, ...props },
    global: { plugins: [i18n] },
  })
  const emitted = wrapper.emitted('update:scope')
  expect(emitted, '面板没有发出 update:scope').toBeTruthy()
  const last = emitted![emitted!.length - 1]![0]
  return String(last)
}

describe('LogViewer 范围声明 —— 窗口上界要进 scope', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
    sessionStorage.clear()
  })

  it('给了 until prop 时，scope 里有 until=', () => {
    const scope = emittedScope({ since: '5m', until: UNTIL })
    expect(scope).toContain(`until=${UNTIL}`)
  })

  it('until 与 since 都在时，两个窗口事实都声明', () => {
    const scope = emittedScope({ since: '5m', until: UNTIL })
    expect(scope).toContain('since=5m')
    expect(scope).toContain(`until=${UNTIL}`)
  })

  it('没给 until prop 时，scope 里不出现 until=（读到最新不是一个上界事实）', () => {
    const scope = emittedScope({ since: '5m' })
    expect(scope).toContain('since=5m')
    expect(scope).not.toContain('until=')
  })

  it('until 为 null 时同样不声明', () => {
    const scope = emittedScope({ since: '5m', until: null })
    expect(scope).not.toContain('until=')
  })

  it('换 until prop 会改写 scope（不是只在挂载时读一次）', async () => {
    const wrapper = mount(LogViewer, {
      props: {
        lines: [line('info'), line('error')],
        unreadCount: 0,
        since: '5m',
        until: UNTIL,
      },
      global: { plugins: [i18n] },
    })
    const first = String(wrapper.emitted('update:scope')!.at(-1)![0])
    expect(first).toContain(`until=${UNTIL}`)

    await wrapper.setProps({ until: '2026-06-30T12:00:00Z' })
    const second = String(wrapper.emitted('update:scope')!.at(-1)![0])
    expect(second).toContain('until=2026-06-30T12:00:00Z')
    expect(second).not.toContain(UNTIL)
  })
})
