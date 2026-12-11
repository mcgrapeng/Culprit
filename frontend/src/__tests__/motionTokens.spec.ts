/**
 * 动效 token 的契约一致性（P1-9 回归守卫）。
 *
 * DESIGN.md 曾经三处与实现相反：`--ease-exit` 的值（契约写 ease-in 形状的
 * 曲线，与「退场要干脆」自相矛盾）、`--dur-press` 60ms（实现是零过渡，60ms
 * 在一次 60–100ms 的点击里只跑一半）、reduced-motion 的 0.01ms 全局压时长
 * （实现是白名单方案，0.01ms 曾把状态反馈一起砍掉）。文档与实现互相指控的
 * 代价是：下一个人按契约「修回归」，推翻的正是实测验证过的取舍。
 *
 * 这里交叉断言两边的一致性 —— 和 `strokeWidth.spec.ts` 守描边宽度同一个
 * 形状：文档不能说一句实现没做到的话。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const design = readFileSync(resolve('../DESIGN.md'), 'utf8')
const css = readFileSync(resolve('src/styles/main.css'), 'utf8')

function docToken(name: string): string {
  // 两种形态：曲线是 **`--ease`** = `cubic-bezier(...)`，时长是 **`--dur-fast`** 120ms：颜色 …
  const m = design.match(new RegExp('\\*\\*`' + name + '`\\*\\*\\s*(?:=\\s*`([^`]+)`|([\\d.]+ms))'))
  return (m?.[1] ?? m?.[2] ?? '').trim()
}

function cssToken(name: string): string {
  const m = css.match(new RegExp('^\\s*' + name + ':\\s*([^;]+);', 'm'))
  return m?.[1]?.trim() ?? ''
}

describe('DESIGN.md 的动效 token 与 main.css 一致', () => {
  it('曲线与时长的值两边相同', () => {
    for (const name of ['--ease', '--ease-exit', '--dur-fast', '--dur-base']) {
      const fromDoc = docToken(name)
      const fromCss = cssToken(name)
      expect(fromDoc, `DESIGN.md 里读不到 ${name}`).not.toBe('')
      expect(fromCss, `main.css 里读不到 ${name}`).not.toBe('')
      expect(fromDoc, `${name} 的值两边不一致`).toBe(fromCss)
    }
  })

  // 实现里按下反馈是即时的独立 scale 属性、零过渡 —— token 两边都不存在。
  it('--dur-press 两边都没有（按下反馈即时生效、不过渡）', () => {
    expect(css).not.toContain('--dur-press')
    expect(design).not.toContain('--dur-press')
  })

  // 白名单方案：全局压 0.01ms 会把状态反馈一起砍掉（回归过一次）。
  it('reduced-motion 是白名单方案，不是全局压 0.01ms', () => {
    const at = css.indexOf('@media (prefers-reduced-motion: reduce)')
    expect(at).toBeGreaterThan(-1)
    const block = css.slice(at, at + 900)
    expect(block).not.toContain('0.01ms')
    expect(block).toContain('animation-iteration-count: 1')
    // 契约也得说白名单，不能还在教 0.01ms。
    expect(design).toContain('白名单')
    expect(design).toContain('曾经的方案是全局压到 0.01ms')
  })

  // 登记表说「只有三处」animate-pulse（实时圆点 / 最新行点 / AI 流式光标），
  // 代码里的站点必须对得上 —— 第四处曾是「分析中」的 Bot 图标（语义是
  // 「请求在飞」，不是「数据在流动」），已删。
  it('animate-pulse 的站点与登记表一致', () => {
    const aipanel = readFileSync(resolve('src/components/ai/AIPanel.vue'), 'utf8')
    const logViewer = readFileSync(resolve('src/components/log/LogViewer.vue'), 'utf8')
    // 整体剥注释再数：多行注释的续行骗不过逐行过滤（模板里就有这么一段
    // 说明「为什么这里不带 animate-pulse」的注释）。
    const codeLines = (src: string) =>
      src
        .replace(/<!--[\s\S]*?-->/g, '')
        .replace(/\/\*[\s\S]*?\*\//g, '')
        .split('\n')
        .filter((l) => l.includes('animate-pulse') && !l.trim().startsWith('//'))
    // AI 面板恰好一处：流式光标「▍」。
    expect(codeLines(aipanel), 'AIPanel 的 animate-pulse 站点数不对').toHaveLength(1)
    expect(codeLines(aipanel)[0]).toContain('▍')
    // 日志面板是登记的另外两处（实时圆点 + 最新一行的点）。
    expect(codeLines(logViewer).length).toBeGreaterThanOrEqual(2)
    expect(design).toContain('**只有三处**')
  })
})
