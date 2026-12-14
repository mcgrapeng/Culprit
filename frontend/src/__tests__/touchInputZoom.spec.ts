/**
 * 触屏输入框 16px 的存在性（07-P1-1 回归守卫）。
 *
 * iOS Safari 对聚焦时字号 < 16px 的输入框会放大页面且失焦不还原 ——
 * 390px 上点日志搜索框，整页放大、底部状态栏被推出视口。这个产品桌面密度
 * 里输入框是 12–14px，触屏 16px 是平台下限。
 *
 * happy-dom 不实现 `pointer: coarse`，规则永远不会生效 —— 和
 * media-preferences.spec.ts 一样，这里守的是**规则还在、写在对的层、配套
 * 高度没被裁**。真正的缩放行为在 iOS 真机上验（见报告的未能验证部分）。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const css = readFileSync(resolve('src/styles/main.css'), 'utf8')
const logViewer = readFileSync(resolve('src/components/log/LogViewer.vue'), 'utf8')

describe('触屏输入框字号 16px', () => {
  it('声明了 @media (pointer: coarse) 的 font-size: 16px', () => {
    expect(css).toContain('@media (pointer: coarse)')
    const block = css.slice(css.indexOf('@media (pointer: coarse)'))
    expect(block).toContain('font-size: 16px')
  })

  // utilities 层的 text-xs / text-sm 压得过 @layer base 里的媒体查询 ——
  // 这条规则必须写在层外（无层规则赢过所有 layer），否则静默失效。
  it('规则写在 @layer 之外（否则被 text-xs/text-sm 静默压掉）', () => {
    const at = css.indexOf('@media (pointer: coarse)')
    expect(at).toBeGreaterThan(-1)
    // 该媒体查询之后的第一个层开关注释/声明必须晚于所有 `@layer` 尾声，
    // 即它自己不在任何 layer 块里：数它前面最近的 @layer 与其配对的收尾。
    const layersOpened = (css.slice(0, at).match(/@layer \w+ \{/g) ?? []).length
    const layersClosed = (css.slice(0, at).match(/^\}/gm) ?? []).length
    expect(layersClosed).toBeGreaterThanOrEqual(layersOpened)
  })

  // 16px 文字 + py-2（16px）装不进 28px 的 h-7 / 32px 的 h-8 —— 高度必须
  // 跟着放，否则触屏下裁字（修字号不修缩放的配套改动）。桌面尺寸不变。
  it('紧凑搜索框在触屏下放高到装得下 16px（coarse:h-9）', () => {
    // 三个搜索框：日志（h-7）、事件（h-8）、节点（h-8）。
    expect(logViewer).toMatch(/pl-8 pr-8 h-7 text-xs coarse:h-9/)
    const eventsView = readFileSync(resolve('src/views/EventsView.vue'), 'utf8')
    expect(eventsView).toMatch(/pl-8 pr-8 h-8 text-xs coarse:h-9/)
    const nodesView = readFileSync(resolve('src/views/NodesView.vue'), 'utf8')
    expect(nodesView).toMatch(/pl-8 pr-8 h-8 text-xs coarse:h-9/)
  })
})

describe('根层不把下拉让给浏览器（01-P2-13）', () => {
  it('html/body 是 overscroll-behavior: none', () => {
    // Android Chrome 在文档根部下拉会触发整页刷新：正在看的事故现场没了。
    // 内层滚动容器的 contain 管不到根部。
    const code = css.replace(/\/\*[\s\S]*?\*\//g, '')
    const at = code.indexOf('overscroll-behavior: none')
    expect(at, '根层没有封 overscroll').toBeGreaterThan(-1)
    // 声明必须落在 html, body 选择器上（不是某个容器里）。
    const before = code.slice(Math.max(0, at - 80), at)
    expect(before).toMatch(/html,\s*body\s*\{/)
  })

  it('内层滚动容器照旧 contain（iOS 内层回弹是「到头了」的信号）', () => {
    const code = css.replace(/\/\*[\s\S]*?\*\//g, '')
    expect(code).toContain('overscroll-behavior: contain')
  })
})
