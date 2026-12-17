/**
 * 标题层级不许跳级（DESIGN.md「Don't 让标题层级跳级」的回归守卫）。
 *
 * ## 为什么需要
 *
 * AI 面板的小节标题曾经是 `h4`，而面板自己的标题是 reka `DialogTitle`
 * （`as` 默认 `h2`），再往上是 Pod 名的 `h1` —— h1 → h2 → **h4**，跳了 h3。
 * 读屏用户按标题导航时，h2 之后直接跳到 h4，层次是断的。
 *
 * 修的时候还有第二层：面板小节升到 `h3` 之后，**答案正文**原本就渲染
 * `h3` / `h4`（`MarkdownAnswer`），于是模型写的章节标题与面板小节同级，
 * 读屏用户分不清哪个是面板的、哪个是答案里的。两者必须一起降一级
 * （面板 h3，答案 h4 / h5），层级才严格嵌套。
 *
 * ## 守什么
 *
 * 两件事，都只靠读源码就能判：
 *   1. AIPanel 里不许出现 `h4` / `h5` / `h6` —— 面板这一层最多到 h3；
 *   2. MarkdownAnswer 的标题映射必须比面板深一级（h4 / h5），不许回到
 *      h3 / h4。
 *
 * 有人把答案标题改回 `h3`（「markdown 的 level 2 不就该是 h3 吗」看起来很
 * 自然），CI 会红。这正是这个仓库反复吃过的那类亏：修完没有守卫，回归无声
 * 发生（和 fontScale.spec.ts / strokeWidth.spec.ts / media-preferences.spec.ts
 * 同一个守卫形状）。
 *
 * 只读源码、不渲染：标题标签是模板字面量与一个三元表达式，happy-dom 里
 * 渲染出来的层级与源码一致。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const panel = readFileSync(resolve('src/components/ai/AIPanel.vue'), 'utf8')
const answer = readFileSync(resolve('src/components/ai/MarkdownAnswer.vue'), 'utf8')

describe('AI 面板的标题层级', () => {
  it('面板小节标题是 h3 —— 不许比面板标题（h2）更深', () => {
    const headings = [...panel.matchAll(/<h([1-6])\b/g)].map((m) => m[1]!)
    expect(headings.length, 'AIPanel 里应当有小节标题').toBeGreaterThan(0)
    for (const level of headings) {
      expect(
        Number(level),
        `AIPanel 里出现了 <h${level}>：面板标题是 h2（reka DialogTitle 默认 as="h2"），`
        + '小节标题只能是 h3，更深就跳级了',
      ).toBeLessThanOrEqual(3)
    }
  })

  it('答案正文比面板小节深一级 —— 不许与面板小节同级', () => {
    // 映射写成一个三元：`level <= 2 ? 'hX' : 'hY'`。
    const map = answer.match(/block\.level\s*<=\s*2\s*\?\s*'h([1-6])'\s*:\s*'h([1-6])'/)
    expect(map, 'MarkdownAnswer 里找不到标题层级的映射').not.toBeNull()
    const shallow = Number(map![1])
    const deep = Number(map![2])
    // 面板小节是 h3，答案在它里面 —— 浅的那一档不能浅于 h4。
    expect(shallow, '答案的顶层标题必须比面板小节（h3）更深').toBeGreaterThanOrEqual(4)
    expect(deep, '答案的深层标题必须比浅层更深').toBeGreaterThan(shallow)
    expect(deep, '最深不得超过 h6').toBeLessThanOrEqual(6)
  })

  it('markdown 的 heading level 夹在 2–6，所以降一级后不会溢出 h6', () => {
    const md = readFileSync(resolve('src/utils/markdown.ts'), 'utf8')
    const clamp = md.match(/level:\s*Math\.min\((\d+),\s*Math\.max\((\d+),/)
    expect(clamp, 'utils/markdown.ts 里找不到 heading level 的夹取').not.toBeNull()
    expect(Number(clamp![1]), 'level 上界是 6，降一级后最多 h5').toBe(6)
  })
})
