/**
 * 每个顶层页面都要在导航清单里有一席之地 —— 否则它在 ⌘K 里搜不到。
 *
 * ## 为什么需要
 *
 * 命令面板曾经自己硬编码了六个页面，而侧栏有九项。后来加的 `/services`、
 * `/workloads`、`/access`、`/checks`、`/timeline` 全部搜不到：在面板里搜
 * 「timeline」返回「没有匹配」。两份清单必然分家 —— 现在只有一份
 * （`components/layout/navigation.ts`），但**新增一个页面却忘了往清单里
 * 加**是同一个缺陷的下一个形状：路由能直接访问、侧栏没它、⌘K 也搜不到，
 * 而 CI 全绿。
 *
 * 这条扫描器读 `router/index.ts` 的路由表，逐条核对「顶层页面」是否在
 * `NAV_ENTRIES` 里。它不是代理指标（不比长度、不比计数），而是逐条点名。
 *
 * ## 什么算「顶层页面」
 *
 * 带 `meta.titleKey`、不是登录页/兜底路由/带参数详情页，并且不是多段详情路径。
 *
 * 多段路径一般是详情页：`/pods/:namespace/:name` 要靠一个 Pod 名才成立。
 * `/logs/aggregate` 是例外 —— 页内 `WorkloadTargetPicker` 让它不需要任何
 * query 参数就能使用，因此它必须是导航目的地（侧栏 + ⌘K 都能到）。
 * 登录页与兜底路由不在内。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { NAV_ENTRIES } from '@/components/layout/navigation'

const routerSource = readFileSync(resolve('src/router/index.ts'), 'utf8')

/** 路由表里的每一条 `{ path: '...' }`。 */
function routes(): Array<{ path: string; line: string }> {
  return [...routerSource.matchAll(/\{\s*path:\s*'([^']+)'([^\n]*)/g)].map(m => ({
    path: m[1]!,
    line: m[0]!,
  }))
}

/**
 * 顶层页面：带 titleKey + 不是登录页/兜底/重定向，并且不是详情页。
 *
 * 多段路径一般是详情页（`/pods/:namespace/:name` 要靠 Pod 名才成立），
 * 但 `/logs/aggregate` 是例外：PR #58 的页内 WorkloadTargetPicker 让它
 * 不需要任何 query 参数就能使用，因此它和单段页面一样必须是导航目的地。
 */
const MULTI_SEGMENT_DESTINATIONS: Record<string, true> = { '/logs/aggregate': true }

function topLevelPages(): string[] {
  return routes()
    .filter(({ path, line }) => {
      if (path.slice(1).includes('/') && !MULTI_SEGMENT_DESTINATIONS[path]) return false
      if (path.includes(':')) return false
      if (!line.includes('titleKey')) return false
      if (line.includes("'route.login'")) return false
      return true
    })
    .map(({ path }) => path)
}

describe('导航清单覆盖所有顶层页面', () => {
  it('路由表里每个顶层页面都在 NAV_ENTRIES 里', () => {
    const registered = new Set(NAV_ENTRIES.map(e => e.path))
    const missing = topLevelPages().filter(p => !registered.has(p))
    expect(
      missing,
      `这些页面能直接访问，但不在导航清单里 —— 侧栏没有、⌘K 也搜不到：${missing.join(', ')}`,
    ).toEqual([])
  })

  it('清单里每一条都对应一个真实路由（路死链是另一种错）', () => {
    const pages = new Set(topLevelPages())
    const dangling = NAV_ENTRIES.map(e => e.path).filter(p => !pages.has(p))
    expect(dangling, `清单里有路由表不存在的路径：${dangling.join(', ')}`).toEqual([])
  })

  it('侧栏渲染的条目是清单的子集，且 AI 模型不在侧栏', () => {
    // AI 模型是配置页（住在设置里）—— 它该能从 ⌘K 直达，但不占侧栏。
    const inSidebar = NAV_ENTRIES.filter(e => e.inSidebar).map(e => e.path)
    expect(inSidebar).not.toContain('/ai')
    expect(NAV_ENTRIES.map(e => e.path)).toContain('/ai')
  })

  it('聚合日志是第一核心卖点，必须可从侧栏与 ⌘K 直达', () => {
    const entry = NAV_ENTRIES.find(e => e.path === '/logs/aggregate')
    expect(entry, '/logs/aggregate 不在 NAV_ENTRIES —— 侧栏没有、⌘K 也搜不到').toBeTruthy()
    expect(entry!.inSidebar).toBe(true)
    expect(entry!.labelKey).toBe('nav.aggregatedLogs')
    expect(entry!.keywords).toContain('聚合日志')
  })

  it('每个条目都有非空的 keywords（搜索索引不能是空数组）', () => {
    for (const e of NAV_ENTRIES) {
      expect(e.keywords.length, `${e.path} 没写搜索关键词`).toBeGreaterThan(0)
      expect(e.labelKey, `${e.path} 没写 i18n label`).toMatch(/^nav\./)
    }
  })
})
