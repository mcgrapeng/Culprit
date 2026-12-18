/**
 * 命令面板（⌘K）的页面入口 —— 两个已实测缺陷的回归守卫。
 *
 * ## 1. 页面入口缺失
 *
 * 面板自己硬编码了六个页面，而侧栏有九项。后来加的 `/services`、
 * `/workloads`、`/access`、`/checks`、`/timeline` 全部搜不到 —— 在面板里
 * 搜「timeline」返回「没有匹配」。现在两边都从 `layout/navigation.ts` 读，
 * 这份清单只有一处。
 *
 * 下面对「每个顶层路由都能在面板里搜到」逐条断言：它是这个缺陷的直接
 * 形状，而不是「列表长度相等」这种会被新页面绕过的代理指标。
 *
 * ## 2. 关键词搜不到
 *
 * 关键词（双语别名）写在 `:value` 里，而命令框的过滤表曾经注册的是 DOM
 * 文本 —— 搜 `bookmark` / `收藏` / `容器` 全部落空。关键词表是刻意双语
 * 的（英文界面下的中文读者也要搜得出），所以它必须真的参与匹配。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { reactive } from 'vue'
import { mount, flushPromises } from '@vue/test-utils'

const routeState = reactive({ path: '/dashboard', query: {} as Record<string, string> })

vi.mock('vue-router', async (orig) => {
  const actual = await orig<typeof import('vue-router')>()
  return {
    ...actual,
    useRoute: () => routeState,
    useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  }
})

vi.mock('@/stores/cluster', () => {
  const { reactive } = require('vue') as typeof import('vue')
  const s = reactive({ activeCluster: 'demo', activeNamespace: '_all' })
  return { useClusterStore: () => s }
})

const listPods = vi.fn()
vi.mock('@/api/endpoints', () => ({
  podsApi: { list: (...a: unknown[]) => listPods(...a) },
}))

vi.mock('@/domain/services/haptics', () => ({ haptic: vi.fn() }))

import CommandPalette from '@/components/ui/CommandPalette.vue'
import { NAV_ENTRIES } from '@/components/layout/navigation'
import { getI18n } from '@/i18n'

const i18n = getI18n()

async function openPalette() {
  const w = mount(CommandPalette, { attachTo: document.body, global: { plugins: [i18n] } })
  // 走公开入口：和 App.vue 的调用方式一致。
  ;(w.vm as unknown as { open: () => void }).open()
  await flushPromises()
  return w
}

function options() {
  return document.querySelectorAll('[role="dialog"] [role="option"]')
}

async function type(q: string) {
  const input = document.querySelector('[role="dialog"] input') as HTMLInputElement
  expect(input, '命令面板的搜索框没渲染').not.toBeNull()
  input.value = q
  input.dispatchEvent(new Event('input', { bubbles: true }))
  await flushPromises()
  await flushPromises()
}

beforeEach(() => {
  vi.clearAllMocks()
  i18n.global.locale.value = 'zh-CN'
  listPods.mockResolvedValue({ items: [] })
  document.body.innerHTML = ''
})

describe('命令面板的页面入口', () => {
  it('每个顶层页面都能在面板里搜出来', async () => {
    const w = await openPalette()
    // 每个顶层路由的路径段；（?）以页面的英文名去搜，不依赖当前语言。
    for (const entry of NAV_ENTRIES) {
      await type(entry.path.replace(/^\//, ''))
      const found = [...options()].some(o => (o.textContent ?? '').includes(entry.path))
      expect(found, `搜 "${entry.path}" 没搜到（面板缺这个页面入口）`).toBe(true)
    }
    w.unmount()
  })

  it('侧栏之外也有 AI 模型（配置页）的入口', async () => {
    // `/ai` 刻意不在侧栏（配置页住在设置里），但它该能从 ⌘K 直达。
    const w = await openPalette()
    await type('ai')
    expect([...options()].some(o => (o.textContent ?? '').includes('/ai'))).toBe(true)
    w.unmount()
  })

  it('关键词（含中文）真的参与匹配', async () => {
    const w = await openPalette()
    for (const q of ['bookmark', '收藏', '容器', 'preferences', '时间线', '审计']) {
      await type(q)
      expect(options().length, `搜 "${q}" 没结果 —— 关键词没进过滤表`).toBeGreaterThan(0)
    }
    w.unmount()
  })
})

describe('命令面板的资源搜索', () => {
  it('异步 Pod 到货后不出现「没有匹配」与结果并存', async () => {
    // 读者先打字、Pod 后到：过滤表若不跟着条目重算，`filtered.count` 停在
    // 0 → 「没有匹配」与列表里的 2 个 Pod 同时出现在一个面板上。
    listPods.mockResolvedValue({
      items: [
        { name: 'coredns-abc', namespace: 'kube-system' },
        { name: 'coredns-def', namespace: 'kube-system' },
      ],
    })
    const w = await openPalette()
    // 直接给搜索框赋值并触发 input —— 这是真实输入路径，也是组件库
    // 写入 filterState.search 的地方。
    const input = document.querySelector('[role="dialog"] input') as HTMLInputElement
    input.value = 'coredns'
    input.dispatchEvent(new Event('input', { bubbles: true }))

    // 等异步结果 + 面板自己的 debounce（200ms）+ 一次重算。
    let found = 0
    for (let i = 0; i < 25 && found === 0; i++) {
      await new Promise(r => setTimeout(r, 100))
      await flushPromises()
      found = options().length
    }
    expect(found, 'Pod 结果没回到面板（拿去就绪的请求了？）').toBeGreaterThan(0)

    const dialogText = document.querySelector('[role="dialog"]')?.textContent ?? ''
    expect(dialogText, '有结果时不能同时说「没有匹配」')
      .not.toContain(i18n.global.t('palette.noResults'))
    w.unmount()
  })
})

describe('快捷键面板不教没注册的键', () => {
  /**
   * 面板里列的全局键，必须真的能在应用里按出来。
   *
   * 它曾经教一个「⌘J 打开 AI 助手」—— 而那个绑定已经刻意删掉了（见
   * AppLayout 里「集群级提问已下线」那段注释）。按下去什么也不发生。
   * 一面教不存在操作的帮助面板，比没有帮助面板更坏。
   */
  function appendedCombos(file: string): string[] {
    const src = readFileSync(resolve(file), 'utf8')
    return [...src.matchAll(/combo:\s*'([^']+)'/g)].map(m => m[1]!)
  }

  it('globalShortcuts 的每一条都能对应到一个真实绑定', () => {
    const paletteSrc = readFileSync(resolve('src/components/ui/CommandPalette.vue'), 'utf8')
    // 只看 globalShortcuts 那一段：logShortcuts 是另一组（只在日志面板内生效，
    // 由 useLogKeyboardShortcuts 注册，不在全局表里）。
    const from = paletteSrc.indexOf('const globalShortcuts')
    const to = paletteSrc.indexOf('const logShortcuts')
    const block = paletteSrc.slice(from, to === -1 ? undefined : to)
    const shown = [...block.matchAll(/combo:\s*'([^']+)'/g)].map(m => m[1]!)
    expect(shown.length, 'globalShortcuts 应当是空的').toBeGreaterThan(0)

    // 应用里真的绑定的键：AppLayout 的 g 序列，加上 CommandPalette 自己管的
    // ⌘K（whenever(cmdK)）与 `?`（onKeyStroke）。
    const layout = appendedCombos('src/components/layout/AppLayout.vue')
    const ownKeys = new Set(['Meta+K', '?'])

    for (const combo of shown) {
      // `g then d/p/n/e/f`：看有没有对应的 g 序列（至少一个）。
      if (combo.includes('then')) {
        expect(layout.length, '面板教了 g 序列但 AppLayout 一个也没绑').toBeGreaterThan(0)
        continue
      }
      // `?（Shift+/）` 这种带括号说明的：只取括号前的那个键。
      const head = combo.replace(/\(.*\)/, '').trim()
      const chords = head.split('/').map(s => s.trim())
      const handled = chords.some((c) => {
        if (c.startsWith('⌘')) {
          const key = c.replace('⌘', '').replace(' ', '')
          return ownKeys.has(`Meta+${key}`) || layout.some(l => l.endsWith(key))
        }
        return ownKeys.has(c) || layout.includes(c)
      })
      expect(handled, `面板教了没注册的键：「${combo}」`).toBe(true)
    }
  })
})
