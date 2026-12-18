/**
 * 字标只有一副：应用里的 "Culprit" 和 README 头图的 "Culprit" 必须是同一副。
 *
 * 这和标志那件事是同一个毛病：标志修好之前，README 里的标志是彩色的、应用里
 * 是素色的；字标也是 —— README 头图的字标是 DM Serif Display（那个 PR 把它
 * 从 Geist 换过去的），而应用顶栏的 "Culprit" 还是 Geist 600。于是同一个产品
 * 在 README 里是一副衬线字标、在应用里是另一副。
 *
 * 这条测试守三件事：
 *
 *   1. **同一张脸** —— 应用的两处字标都走 `font-wordmark`，而那条堆栈的第一
 *      项必须是 DM Serif Display，与生成器 `WORDMARK_FONT` 指的那份一致。
 *   2. **同一份字体文件** —— 应用自托管的那份 woff2 与生成器是同一个来源，
 *      而且**真的存在**。内网环境挂 CDN 是这个产品的硬约束，字体必须自带。
 *   3. **同一个字距** —— README 的字标是生成器按 -0.008em 画成路径的，
 *      应用里的字标必须用同一个值，否则是两个产品的字标。
 *
 * 另外守着一条不能被绕过的边界：这张脸**没有中文**（0 个 CJK 字形），而界面
 * 九成是中文 —— 它只能给字标用。`designBans.spec.ts` 守「它不跑到界面文字
 * 上去」，这里守「字标确实用上了它」。
 */
import { describe, expect, it } from 'vitest'
import { existsSync, readFileSync, statSync } from 'node:fs'
import { resolve } from 'node:path'

const read = (p: string) => readFileSync(resolve(p), 'utf8')

const generator = read('../scripts/gen-brand-assets.py')
const tailwind = read('tailwind.config.js')
const css = read('src/styles/main.css')
const appHeader = read('src/components/layout/AppHeader.vue')
const loginView = read('src/views/LoginView.vue')

describe('字标只有一副：应用里的和 README 里的必须一致', () => {
  it('字标走 font-wordmark，而那条堆栈的第一项是品牌衬线', () => {
    const stack = tailwind.match(/wordmark:\s*\[([^\]]*)\]/)
    expect(stack, 'tailwind.config.js 里没有 fontFamily.wordmark').toBeTruthy()
    const first = stack![1].match(/'([^']+)'/)![1]
    expect(first).toBe('DM Serif Display')
    // 中文回落：这张脸没有 CJK 字形，字标里出现中文时要落到宋体。
    expect(stack![1]).toContain('Songti SC')
  })

  it('应用自托管的那份 woff2 就是生成器指定的那张脸', () => {
    // 生成器里字标用的那份原字体。
    const fontMatch = generator.match(/^WORDMARK_FONT = BRAND_FONTS \/ "(.+)"$/m)
    expect(fontMatch, '生成器里没有找到 WORDMARK_FONT').toBeTruthy()
    expect(fontMatch![1]).toBe('dm-serif-display-regular.ttf')
    // 自托管是硬约束（内网无 CDN），文件必须在仓库里。
    const shipped = resolve('public/fonts/dm-serif-display-regular.woff2')
    expect(existsSync(shipped), '应用自托管的 woff2 不存在').toBe(true)
    expect(statSync(shipped).size).toBeGreaterThan(1000)
    // @font-face 指的就是这份文件。
    expect(css).toContain("url('/fonts/dm-serif-display-regular.woff2')")
    expect(css).toContain("font-family: 'DM Serif Display'")
  })

  it('两处字标的字距与 README 头图一致', () => {
    // 生成器里字标的字距（em）—— README 的字标就是按它画成路径的。
    const trackingMatch = generator.match(/^WORDMARK_TRACKING = (-?[\d.]+)$/m)
    expect(trackingMatch, '生成器里没有找到 WORDMARK_TRACKING').toBeTruthy()
    expect(Number(trackingMatch![1])).toBe(-0.008)
    // 应用里必须用同一个值，否则是两个产品的字标。
    expect(appHeader).toContain('tracking-[-0.008em]')
    expect(loginView).toContain('tracking-[-0.008em]')
  })

  it('两处字标都真的用上了 font-wordmark', () => {
    expect(appHeader).toContain('font-wordmark')
    expect(loginView).toContain('font-wordmark')
    // 字标不能加字重 —— 这张脸只有 400 一个字重。匹配要**限在 class 属性
    // 里面**：跨整个文件匹配会一路吃到别处的 `font-bold`。
    const weightInWordmarkClass = /class="[^"]*font-wordmark[^"]*"[^>]*>/g
    for (const [name, src] of [
      ['AppHeader.vue', appHeader],
      ['LoginView.vue', loginView],
    ] as const) {
      const tags = src.match(weightInWordmarkClass) ?? []
      expect(tags.length, `${name} 里没有找到带 font-wordmark 的 class`).toBeGreaterThan(0)
      for (const tag of tags) {
        expect(
          tag,
          `${name} 的字标加了字重（这张脸只有 400）：${tag}`,
        ).not.toMatch(/font-(?:bold|semibold|medium|light|extrabold|black)/)
      }
    }
  })

  it('界面正文仍然是 Geist（衬线不得蔓延）', () => {
    // body 的 font-family 还是 Geist —— 正文不换脸。
    expect(css).toMatch(/font-family:\s*'Geist',\s*-apple-system/)
    // sans 堆栈的第一项也还是 Geist。
    const sans = tailwind.match(/sans:\s*\[([^\]]*)\]/)
    expect(sans, 'tailwind.config.js 里没有 fontFamily.sans').toBeTruthy()
    expect(sans![1].match(/'([^']+)'/)![1]).toBe('Geist')
  })
})
