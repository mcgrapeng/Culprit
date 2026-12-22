import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia, setActivePinia } from 'pinia'
import { getI18n } from '@/i18n'
import AppLayout from '@/components/layout/AppLayout.vue'
import App from '@/App.vue'

/**
 * Unlike `App.spec.ts`, this file mounts the REAL `AppLayout` and the REAL
 * router. `App.spec.ts` stubs `AppLayout` as `<div><slot /></div>` and stubs
 * `RouterView`, which hid two production bugs:
 *
 * 1. `App.vue` passed its error-fallback markup into `<AppLayout>`'s default
 *    slot, while `AppLayout` rendered its own `<RouterView>` and never `<slot />`
 *    — so the fallback was dropped and the broken page kept rendering.
 * 2. `fatal` in `App.vue` was only cleared by `window.location.reload()`, so
 *    even a visible fallback trapped the reader on the broken page.
 */
vi.mock('vue-sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn() },
  Toaster: { name: 'Toaster', template: '<div />' },
}))
vi.mock('@/components/ai/AIPanel.vue', () => ({
  default: { name: 'AIPanel', template: '<div />' },
}))
vi.mock('@/components/ui/CommandPalette.vue', () => ({
  default: { name: 'CommandPalette', template: '<div />' },
}))

const i18n = getI18n()

const BrokenView = {
  name: 'BrokenView',
  setup() {
    throw new Error('synthetic render explosion')
  },
  template: '<div>never rendered</div>',
}
const HealthyView = {
  name: 'HealthyView',
  template: '<div class="healthy-marker">healthy page content</div>',
}

function makeRouter() {
  return createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/dashboard', name: 'dashboard', component: HealthyView },
      { path: '/login', name: 'login', component: HealthyView, meta: { public: true } },
      { path: '/broken', name: 'broken', component: BrokenView },
      { path: '/healthy', name: 'healthy', component: HealthyView },
    ],
  })
}

beforeEach(() => {
  setActivePinia(createPinia())
  i18n.global.locale.value = 'en-US'
})

describe('App error boundary with the real AppLayout', () => {
  it('shows a fallback inside the shell, and navigating away recovers without reload', async () => {
    const router = makeRouter()
    router.push('/broken')
    await router.isReady()

    const consoleSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
    const warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const w = mount(App, { global: { plugins: [router, i18n] } })
    await flushPromises()

    expect(w.find('#main-content').exists()).toBe(true)
    expect(w.find('[role="alert"]').exists()).toBe(true)
    expect(w.text()).toContain('synthetic render explosion')

    await router.push('/healthy')
    await flushPromises()
    expect(w.find('.healthy-marker').exists()).toBe(true)
    expect(w.find('[role="alert"]').exists()).toBe(false)

    consoleSpy.mockRestore()
    warnSpy.mockRestore()
    w.unmount()
  })

  it('retry button remounts a transiently failing route without window reload', async () => {
    let shouldFail = true
    const FlakyView = {
      name: 'FlakyView',
      setup() {
        if (shouldFail) {
          shouldFail = false
          throw new Error('transient render fault')
        }
        return () => 'recovered-ok'
      },
    }
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/', name: 'dashboard', component: FlakyView },
        { path: '/other', name: 'other', component: HealthyView },
      ],
    })
    router.push('/')
    await router.isReady()

    const consoleSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
    const warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const w = mount(App, { global: { plugins: [router, i18n] } })
    await flushPromises()
    expect(w.find('[role="alert"]').exists()).toBe(true)

    const retryBtn = w.findAll('button').find((b) => b.text() === i18n.global.t('state.retry'))
    expect(retryBtn).toBeTruthy()
    await retryBtn!.trigger('click')
    await flushPromises()

    expect(w.find('[role="alert"]').exists()).toBe(false)
    expect(w.text()).toContain('recovered-ok')

    consoleSpy.mockRestore()
    warnSpy.mockRestore()
    w.unmount()
  })

  it('AppLayout renders default slot content instead of dropping it', async () => {
    const router = makeRouter()
    router.push('/healthy')
    await router.isReady()
    const w = mount(AppLayout, {
      global: {
        plugins: [router, i18n],
        stubs: {
          RouterLink: { template: '<a><slot /></a>' },
          MobileDrawer: true,
          AppHeader: true,
          AppSidebar: true,
        },
      },
      slots: { default: '<div class="slot-probe">from slot</div>' },
    })
    expect(w.find('.slot-probe').exists()).toBe(true)
    w.unmount()
  })
})
