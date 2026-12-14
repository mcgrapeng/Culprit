/**
 * 分诊板的行动行必须点名那个最该看的对象。
 *
 * ## 为什么守这条
 *
 * DESIGN.md 的 **The Name-Your-Culprit Rule** 说：行动行不只给「有多少」，
 * 还要给「是谁」。
 *
 * 这条规则是从一次实拍里长出来的。行动行原来的副行只有跳转说明（「按重启
 * 次数倒序，罪魁在前」），于是主位上那个 284 —— 它是**单个** Pod 的重启
 * 次数（桶里的最高值），不是 284 个 Pod —— 没有任何地方说这是谁的。读者
 * 第一眼会读成「284 个 Pod」。而这一屏回答的是「先看谁」：给了量却省了
 * 身份，等于把这个问题又推回给读者。
 *
 * 这类缺口不写闸门就会退回去 —— 因为「加一个名字」比「加一段解释」更
 * 麻烦，而且不点名的界面**不算坏**，只是少说了一句话。没有守卫，下一个人
 * 会觉得副行已经够满了。
 *
 * 形状和 `strokeWidth.spec.ts` / `motionTokens.spec.ts` 同族：文档说了 X，
 * 实现必须真的是 X。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const design = readFileSync(resolve('../DESIGN.md'), 'utf8')
const dashboard = readFileSync(resolve('src/views/DashboardView.vue'), 'utf8')
const subline = readFileSync(resolve('src/components/common/ActionSubline.vue'), 'utf8')

/** 剥掉注释 —— 注释里提到一个名字不算它真的点了名。 */
function codeOnly(text: string): string {
  return text
    .replace(/<!--[\s\S]*?-->/g, '')
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/^\s*\/\/.*$/gm, '')
}

describe('The Name-Your-Culprit Rule：行动行要点名', () => {
  it('DESIGN.md 里这条规则在', () => {
    expect(design).toContain('The Name-Your-Culprit Rule')
    expect(design).toContain('行动行不只给「有多少」，还要给「是谁」')
  })

  it('行动行的两个 Pod 桶都带了 culprit', () => {
    const code = codeOnly(dashboard)
    // 「坏了」桶和「需要人看一眼」桶。
    const culprits = code.match(/culprit: culpritOf\(/g) ?? []
    expect(culprits.length, '两个 Pod 桶里至少有一个没带 culprit').toBe(2)
    // 点名必须来自判定桶，不能是别的数组。
    expect(code).toContain('culprit: culpritOf(verdict.value.error)')
    expect(code).toContain('culprit: culpritOf(attention)')
  })

  it('副行渲染用的是 ActionSubline（不是原来那个只放跳转说明的 div）', () => {
    const code = codeOnly(dashboard)
    expect(code).toContain('<ActionSubline')
    // 原来那个只放 detail 的 div 必须已经没了。
    expect(code).not.toMatch(/text-xs text-muted-foreground truncate.*\{\{\s*(?:item|hero)\.detail\s*\}\}/)
  })

  it('点名那段用前景色 + mono —— 它是内容，不是注释', () => {
    const code = codeOnly(subline)
    // 注释用 text-muted-foreground，内容用 text-foreground。
    expect(code).toMatch(/font-mono text-foreground/)
  })

  it('点名不说次数：次数留在主位，副行只补身份', () => {
    const code = codeOnly(subline)
    // 副行里不能出现重启次数的格式化调用。
    expect(code).not.toContain('formatNumber')
    // 而组件的注释里要说清为什么（防止下一个人「补全」它）。
    expect(subline).toContain('为什么不说次数')
  })

  it('跳转说明在点名之后就整句删掉了，不再重复', () => {
    // 「按重启次数倒序，罪魁在前」在点名之后是废话 —— 罪魁就在前面写着。
    const code = codeOnly(dashboard)
    expect(code).not.toContain('actionNeedsAttentionDetail')
    // 两个语言文件里那条文案也要跟着没了。
    for (const locale of ['zh-CN', 'en']) {
      const text = readFileSync(resolve(`src/i18n/locales/${locale}.ts`), 'utf8')
      expect(text, `${locale}.ts 里还有 actionNeedsAttentionDetail`).not.toContain('actionNeedsAttentionDetail')
    }
  })
})
