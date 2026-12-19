/**
 * 悬停意图：鼠标掠过轨不该把侧栏闪开。
 *
 * 纯 CSS 的 `transition-delay: 120ms` 做不到这件事 —— 它只是推迟展开的
 * 起点，鼠标横穿屏幕时在轨上停了 120ms 照样展开一次。所以意图判断在 JS 里：
 * 指针进来起定时器，到点才加 `.rail-open`；在那之前离开就取消。
 *
 * 这里用 fake timers，因为整件事就是「120ms 之内发生了什么」。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('@/stores/cluster', () => {
  const obj: any = {
    activeCluster: 'c1',
    activeNamespace: '_all',
    clusters: [{ name: 'c1', cluster: 'c1', user: 'u', namespace: 'default', is_current: true }],
    namespaces: [],
  }
  return { useClusterStore: () => obj }
})
vi.mock('@/stores/ai', () => {
  const ai: any = { open: false, openAnalyze: vi.fn(), close: vi.fn() }
  return { useAiStore: () => ai }
})
vi.mock('vue-router', () => ({
  useRoute: () => ({ path: '/pods', name: 'pods', fullPath: '/pods' }),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn() }),
}))

import { mount, flushPromises, RouterLinkStub } from '@vue/test-utils'
import { getI18n } from '@/i18n'
import AppLayout from '../AppLayout.vue'
import AppSidebar from '../AppSidebar.vue'

const i18n = getI18n()

function mountLayout() {
  i18n.global.locale.value = 'zh-CN'
  return mount(AppLayout, {
    global: {
      stubs: {
        RouterLink: RouterLinkStub,
        // RouterView 的 v-slot 在没有真路由时解构不到 Component。
        RouterView: { name: 'RouterView', template: '<div />' },
        AppSidebar,
        MobileDrawer: true,
      },
      plugins: [i18n],
    },
  })
}

const rail = (w: ReturnType<typeof mountLayout>) => w.find('nav.rail')

describe('AppLayout — 侧栏轨的悬停意图', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  it('掠过（120ms 内离开）不展开', async () => {
    const w = mountLayout()
    await flushPromises()

    await rail(w).trigger('pointerenter')
    vi.advanceTimersByTime(40)
    await rail(w).trigger('pointerleave')
    vi.advanceTimersByTime(500)

    expect(rail(w).classes()).not.toContain('rail-open')
  })

  it('停够 120ms 才展开', async () => {
    const w = mountLayout()
    await flushPromises()

    await rail(w).trigger('pointerenter')
    vi.advanceTimersByTime(119)
    expect(rail(w).classes()).not.toContain('rail-open')

    vi.advanceTimersByTime(2)
    await flushPromises()
    expect(rail(w).classes()).toContain('rail-open')
  })

  // 离开是明确的动作：收起不等那个意图延迟。
  it('离开后立刻收起，不留尾巴', async () => {
    const w = mountLayout()
    await flushPromises()

    await rail(w).trigger('pointerenter')
    vi.advanceTimersByTime(200)
    await flushPromises()
    expect(rail(w).classes()).toContain('rail-open')

    await rail(w).trigger('pointerleave')
    expect(rail(w).classes()).not.toContain('rail-open')
  })

  // 读者在轨里上下移动时 `pointerenter` 不会再触发（它只在从外部进入时发），
  // 而 `pointerleave` 只在真正离开时发。但重起定时器这件事必须被守住：一旦
  // 有人在 pointerenter 里无条件重置，展开就会被推到又 120ms 之后。
  it('一次进行中的展开不会被第二次进入重置', async () => {
    const w = mountLayout()
    await flushPromises()

    await rail(w).trigger('pointerenter')
    vi.advanceTimersByTime(60)
    await rail(w).trigger('pointerenter')   // 仍在轨内，比如从一项移到另一项
    vi.advanceTimersByTime(100)
    await flushPromises()

    expect(rail(w).classes()).toContain('rail-open')
  })

  // 键盘没有“掠过”这回事：Tab 进侧栏就该看到标签。
  it('键盘焦点进入时直接展开', async () => {
    const w = mountLayout()
    await flushPromises()

    await rail(w).trigger('focusin')
    expect(rail(w).classes()).toContain('rail-open')
  })

  // ── 卡死回归（2026-12-19 实测）────────────────────────────────────────
  //
  // 原来的判据是「意图窗口里累计位移超过 40px 就取消展开」—— 而取消之后
  // **没有恢复路径**：指针仍然停在轨上，`pointerenter` 不会再来一次，于是
  // 没有任何东西会重新起那个定时器，轨永远收着。
  //
  // 触发条件是「进轨以后往目标挪一点」—— 而那正是使用侧栏的正常动作。
  // 读者视角就是「有时候鼠标移到左侧菜单唤不出来」。
  it('进轨后移动过再停下，仍然会展开（不再卡死）', async () => {
    const w = mountLayout()
    await flushPromises()

    await rail(w).trigger('pointerenter', { clientX: 10, clientY: 100 })
    // 真的在动：越过抖动阈值，窗口被推后。
    await rail(w).trigger('pointermove', { clientX: 10, clientY: 160 })
    vi.advanceTimersByTime(60)
    await rail(w).trigger('pointermove', { clientX: 10, clientY: 220 })
    vi.advanceTimersByTime(60)
    expect(rail(w).classes()).not.toContain('rail-open')

    // 停下来了：静默一个窗口就展开。
    vi.advanceTimersByTime(150)
    await flushPromises()
    expect(rail(w).classes()).toContain('rail-open')
  })

  // 判据换成「静默」之后，横穿的指针全程都在动 —— 窗口被一直推后面板一次
  // 都不该闪。这条是原来那条位移判据要保住的性质，不能因为改了判据就丢掉。
  //
  // 断言点在「**还在动的时候**」：运动持续 240ms（超过一个 120ms 的窗口两
  // 倍），如果窗口没有被推后，轨早该开了。运动结束后停住 —— 那时展开是
  // 正确的（见上一条），所以这里只测运动期间。
  it('横穿（一直动）不展开', async () => {
    const w = mountLayout()
    await flushPromises()

    await rail(w).trigger('pointerenter', { clientX: 10, clientY: 100 })
    for (let i = 0; i < 6; i++) {
      vi.advanceTimersByTime(40)
      await rail(w).trigger('pointermove', { clientX: 10, clientY: 100 + i * 30 })
      expect(
        rail(w).classes(),
        `运动了 ${(i + 1) * 40}ms 还不该展开`,
      ).not.toContain('rail-open')
    }
  })

  // 静止时的抖动不该把窗口一直推后 —— 否则指针停在按钮上反而开不出来。
  it('亚像素抖动不推迟展开', async () => {
    const w = mountLayout()
    await flushPromises()

    await rail(w).trigger('pointerenter', { clientX: 10, clientY: 100 })
    vi.advanceTimersByTime(60)
    await rail(w).trigger('pointermove', { clientX: 11, clientY: 100 })
    vi.advanceTimersByTime(60)
    await rail(w).trigger('pointermove', { clientX: 10, clientY: 101 })
    vi.advanceTimersByTime(60)
    await flushPromises()

    expect(rail(w).classes()).toContain('rail-open')
  })

  it('焦点在轨内部移动时保持展开', async () => {
    const w = mountLayout()
    await flushPromises()
    await rail(w).trigger('focusin')

    // 轨里真的有别的可聚焦元素。
    //
    // RouterLinkStub 不渲染 <a>，所以拿不到导航链接；那个 <nav> 自己是
    // tabindex="-1"（可编程聚焦，但不是 Tab 能到的），所以要排除它 ——
    // 否则这个断言在「轨里一个可聚焦元素都没有」时也会通过，测不出东西。
    const el = rail(w).element
    const inner = Array.from(
      el.querySelectorAll('button, a, [tabindex]'),
    ).find((n) => n !== el)
    expect(inner, '轨里应该有一个可聚焦的元素').toBeTruthy()
    await rail(w).trigger('focusout', { relatedTarget: inner })

    expect(rail(w).classes()).toContain('rail-open')
  })

  it('焦点离开轨后收起', async () => {
    const w = mountLayout()
    await flushPromises()
    await rail(w).trigger('focusin')

    const outside = document.createElement('button')
    document.body.appendChild(outside)
    await rail(w).trigger('focusout', { relatedTarget: outside })
    outside.remove()

    expect(rail(w).classes()).not.toContain('rail-open')
  })
})

describe('AppLayout — 外壳锁在一屏，滚动交给 main', () => {
  // ── 侧栏底部的项本来就在视口外（2026-12-19 实测）────────────────────
  //
  // 外壳是 `min-h-dvh`：壳至少一屏，内容更长时它跟着长，于是整个**文档**
  // 滚动 —— 侧栏也跟着长。而侧栏是 `absolute inset-y-0`，高度等于那个跟着
  // 内容长的壳，于是底部的项（设置、语言）被推到视口之外：实测 900px 视口
  // 下轨高 1214px，「设置」落在 y=1211，读者看不见也点不到，除非先滚动页面。
  //
  // 语言按钮只是让这件事变得明显（它必须天天点，而设置偶尔才点）。
  //
  // 这条守的是**结构**：外壳锁在一屏、main 自己滚。happy-dom 量不出布局，
  // 所以这里断言的是那两条类名 —— 而它们正是那两条规则的载体。
  it('外壳锁在视口内，main 自己滚', async () => {
    const w = mountLayout()
    await flushPromises()

    const shell = w.find('div.h-dvh')
    expect(shell.exists(), '外壳应当锁在一屏（h-dvh）').toBe(true)
    expect(shell.classes()).toContain('overflow-hidden')

    const main = w.find('main#main-content')
    expect(main.classes()).toContain('overflow-y-auto')
  })
})
