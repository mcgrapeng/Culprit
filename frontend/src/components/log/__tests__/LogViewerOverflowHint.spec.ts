/**
 * 日志横向溢出提示（02-P2-20）。
 *
 * macOS 的 overlay 滚动条默认隐藏（main.css 的 `.scroll-x-hint` 记着实测），
 * nowrap 下超长行被切掉的那一截读者看不见 —— 而被切的往往是 `OOMKilled`
 * 后面那句 reason。Pod 表格早就有这条渐变，日志舞台漏了。
 *
 * happy-dom 不做布局，所以 scrollWidth / clientWidth 全部人为给值（同
 * LogViewerStrip.spec 的做法）。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, mount, flushPromises } from '@vue/test-utils'
import LogViewer from '../LogViewer.vue'
import type { LogLineOut } from '@/api/types'
import { getI18n } from '@/i18n'

enableAutoUnmount(afterEach)

const i18n = getI18n()

function lines(n: number): LogLineOut[] {
  return Array.from({ length: n }, (_, i) => ({
    timestamp: `2026-01-01T00:00:${String(i % 60).padStart(2, '0')}Z`,
    content: `line ${i} ${'x'.repeat(200)}`,
    container: 'web',
    severity: 'info',
  })) as LogLineOut[]
}

function mountViewer() {
  const w = mount(LogViewer, {
    props: { lines: lines(20), namespace: 'ns', podName: 'pod', autoFollow: false, streaming: false },
    global: { plugins: [i18n] },
    attachTo: document.body,
  })
  const scroller = w.element.querySelector('[role="log"]') as HTMLElement
  return { w, scroller }
}

function hint(w: ReturnType<typeof mountViewer>['w']) {
  return w.findAll('[class*="bg-gradient-to-l"]')
}

describe('LogViewer — 横向溢出提示', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
    sessionStorage.clear()
    // 桌面默认 nowrap（窄屏才默认 wrap）；不预置就是默认。
    localStorage.clear()
    document.body.innerHTML = ''
  })

  it('nowrap 且还有内容在右边时出现，滚到右缘消失', async () => {
    const { w, scroller } = mountViewer()
    Object.defineProperty(scroller, 'scrollWidth', { value: 3000, configurable: true })
    Object.defineProperty(scroller, 'clientWidth', { value: 1000, configurable: true })
    Object.defineProperty(scroller, 'scrollLeft', { value: 0, writable: true, configurable: true })
    scroller.dispatchEvent(new Event('scroll'))
    await flushPromises()
    expect(hint(w).length, '有横向溢出却没提示').toBe(1)

    // 滚到右缘：提示消失。
    ;(scroller as unknown as { scrollLeft: number }).scrollLeft = 2000
    scroller.dispatchEvent(new Event('scroll'))
    await flushPromises()
    expect(hint(w).length, '滚到头提示还在').toBe(0)
  })

  it('没有横向溢出时不出现', async () => {
    const { w, scroller } = mountViewer()
    Object.defineProperty(scroller, 'scrollWidth', { value: 1000, configurable: true })
    Object.defineProperty(scroller, 'clientWidth', { value: 1000, configurable: true })
    Object.defineProperty(scroller, 'scrollLeft', { value: 0, writable: true, configurable: true })
    scroller.dispatchEvent(new Event('scroll'))
    await flushPromises()
    expect(hint(w).length).toBe(0)
  })

  it('wrap 模式下不出现（没有横向溢出可言）', async () => {
    localStorage.setItem('culprit:log-wrap', 'wrap')
    const { w, scroller } = mountViewer()
    Object.defineProperty(scroller, 'scrollWidth', { value: 3000, configurable: true })
    Object.defineProperty(scroller, 'clientWidth', { value: 1000, configurable: true })
    Object.defineProperty(scroller, 'scrollLeft', { value: 0, writable: true, configurable: true })
    scroller.dispatchEvent(new Event('scroll'))
    await flushPromises()
    expect(hint(w).length, 'wrap 模式不该有横向提示').toBe(0)
  })

  it('提示不拦截点击', async () => {
    const { w, scroller } = mountViewer()
    Object.defineProperty(scroller, 'scrollWidth', { value: 3000, configurable: true })
    Object.defineProperty(scroller, 'clientWidth', { value: 1000, configurable: true })
    Object.defineProperty(scroller, 'scrollLeft', { value: 0, writable: true, configurable: true })
    scroller.dispatchEvent(new Event('scroll'))
    await flushPromises()
    const el = hint(w)[0]
    expect(el.attributes('aria-hidden')).toBe('true')
    expect(el.classes()).toContain('pointer-events-none')
  })
})
