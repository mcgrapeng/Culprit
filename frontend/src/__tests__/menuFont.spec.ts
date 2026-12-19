/**
 * 菜单只有一副字体：侧栏标签用的那张脸必须是「设计过的」，不是随手挑的系统衬线。
 *
 * 菜单换成 Bodoni Moda 是有理由的：参考实现 FreeHand 的字标用的就是这副
 * didone（高对比、发丝衬线、球形收笔），而菜单是应用里唯一一个「读者最不常
 * 看、看了也最机械」的地方 —— 值班时眼睛扫的是日志，不是导航。副 display
 * face 放在这里，既拿到字面的性格，又不跟日志舞台抢注意力。
 *
 * 这条测试守四件事：
 *
 *   1. **是那一副脸** —— 侧栏标签走 `font-menu`，而那条堆栈的第一项必须是
 *      Bodoni Moda。
 *   2. **是那一份文件** —— 应用自托管的那份 woff2 与生成器是同一个来源，
 *     而且**真的存在**。内网环境挂 CDN 是这个产品的硬约束，字体必须自带。
 *   3. **`opsz` 钉在 11** —— 这副脸有 6–96 的光学尺寸轴。留给浏览器自动算
 *     的话，14px 会落到 `opsz 14`：那是给 14pt 展示字切的发丝笔画，在 14
 *     *像素* 上细到只剩亚像素，暗色底上直接消失。钉在字体里（不是在样式
 *     里），所以这里守的是**字体本身**，不是某条 CSS 规则。
 *   4. **`wght` 轴还活着** —— 菜单要 400（静置）与 600（当前项）两级。
 *     钉死 `opsz` 不能把 `wght` 一起钉死。
 *
 * 另外守着一条边界：这张脸**没有中文**（0 个 CJK 字形），而菜单九成是中文
 * —— 所以中文必须落到宋体回落，缺一次回落就会变成「半衬线半黑体」。
 */
import { describe, expect, it } from 'vitest'
import { existsSync, readFileSync, statSync } from 'node:fs'
import { resolve } from 'node:path'

const read = (p: string) => readFileSync(resolve(p), 'utf8')

const generator = read('../scripts/gen-brand-assets.py')
const tailwind = read('tailwind.config.js')
const css = read('src/styles/main.css')
const sidebar = read('src/components/layout/AppSidebar.vue')

describe('菜单字体只有一副：侧栏标签用的就是那一副 didone', () => {
  it('侧栏标签走 font-menu，而那条堆栈的第一项是 Bodoni Moda', () => {
    const stack = tailwind.match(/menu:\s*\[([^\]]*)\]/)
    expect(stack, 'tailwind.config.js 里没有 fontFamily.menu').toBeTruthy()
    const first = stack![1].match(/'([^']+)'/)![1]
    expect(first).toBe('Bodoni Moda')
    // 中文回落：这张脸没有 CJK 字形，菜单里出现中文时要落到宋体。
    expect(stack![1]).toContain('Songti SC')
  })

  it('侧栏的标签真的套上了 font-menu', () => {
    // 标签是那几个 `flex-1 truncate` 的 span —— 菜单里只有它们是正文。
    const labels = sidebar.match(/class="[^"]*flex-1 truncate[^"]*"/g) ?? []
    expect(labels.length, '侧栏里没有找到标签 span').toBeGreaterThan(0)
    for (const tag of labels) {
      expect(tag, `侧栏标签没有套 font-menu：${tag}`).toContain('font-menu')
    }
  })

  it('菜单字体跟着界面语言走 —— 一列标签只有一副脸', () => {
    // 这副 didone 是拉丁字体，0 个 CJK 字形。而菜单里中英混排是常态，
    // 于是中文落到宋体回落、拉丁留在 didone —— 一列里两副脸，而 didone 的
    // 拉丁字形和宋体的中文差得最远，所以夹在中间的那两个英文最扎眼。
    //
    // 所以中文界面整列走宋体（`:lang(zh) .font-menu`），英文界面走 didone
    // （Tailwind 的 `font-menu` 默认值）。规则跟的是 `<html lang>` ——
    // 和 `:lang(zh) .label-caps` 用的是同一个开关。
    expect(css, 'main.css 里没有按语言分支的菜单字体规则').toMatch(
      /:lang\(zh\)\s+\.font-menu\s*\{[^}]*font-family:[^}]*Songti SC/,
    )
    // 宋体那条的**末尾**是通用衬线兜底 —— 和那两条 Tailwind 堆栈同一性质。
    const zhRule = css.match(/:lang\(zh\)\s+\.font-menu\s*\{([^}]*)\}/)![1]
    expect(zhRule.trim().endsWith('serif;'), '中文菜单堆栈的末项应当是通用衬线兜底').toBe(true)
    // 英文那一副不用再写一条 `:lang(en)` —— Tailwind 默认值就是它，
    // 中文那条特异性更高，只在中文时压过它。
    expect(css, '不该有 :lang(en) 那条规则 —— 默认值已经是 didone').not.toMatch(
      /:lang\(en\)\s+\.font-menu/,
    )
  })

  it('应用自托管的那份 woff2 就是生成器指定的那张脸', () => {
    // 生成器里菜单用的那份原字体。
    const fontMatch = generator.match(/^MENU_FONT = BRAND_FONTS \/ "(.+)"$/m)
    expect(fontMatch, '生成器里没有找到 MENU_FONT').toBeTruthy()
    expect(fontMatch![1]).toBe('BodoniModa[opsz,wght].ttf')
    // 自托管是硬约束（内网无 CDN），文件必须在仓库里。
    const shipped = resolve('public/fonts/bodoni-moda-menu.woff2')
    expect(existsSync(shipped), '应用自托管的 woff2 不存在').toBe(true)
    expect(statSync(shipped).size).toBeGreaterThan(1000)
    // @font-face 指的就是这份文件。
    expect(css).toContain("url('/fonts/bodoni-moda-menu.woff2')")
    expect(css).toContain("font-family: 'Bodoni Moda'")
  })

  it('opsz 钉在 11 —— 14px 上发丝笔画不能消失', () => {
    // 钉在**字体**里，不在样式里：所以这里守的是生成器的常量，不是 CSS。
    const opszMatch = generator.match(/^MENU_OPSZ = (\d+)$/m)
    expect(opszMatch, '生成器里没有找到 MENU_OPSZ').toBeTruthy()
    expect(Number(opszMatch![1])).toBe(11)
    // 钉一个轴不能把另一个也钉死 —— wght 得留着 400–900。
    const face = css.match(/font-family:\s*'Bodoni Moda';[^}]*font-weight:\s*(\d+)\s+(\d+)/)
    expect(face, 'main.css 里没有找到 Bodoni Moda 的 @font-face').toBeTruthy()
    expect(Number(face![1])).toBe(400)
    expect(Number(face![2])).toBe(900)
  })

  it('界面正文仍然是 Geist（这副衬线不得蔓延）', () => {
    // body 的 font-family 还是 Geist —— 正文不换脸。
    expect(css).toMatch(/font-family:\s*'Geist',\s*-apple-system/)
    // sans 堆栈的第一项也还是 Geist。
    const sans = tailwind.match(/sans:\s*\[([^\]]*)\]/)
    expect(sans, 'tailwind.config.js 里没有 fontFamily.sans').toBeTruthy()
    expect(sans![1].match(/'([^']+)'/)![1]).toBe('Geist')
  })
})
