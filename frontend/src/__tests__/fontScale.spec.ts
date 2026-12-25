/**
 * 字号档的 rem 化与最小字号（07-P3-1 回归守卫）。
 *
 * 这两件事都修过、都没有闸门，而两件都退化过：
 *   - 字号档曾是 px 硬值：浏览器字号偏好（root 16→32px）对整个应用零效果
 *     （WCAG 1.4.4）——「rem-px 反转」修完没有守卫；
 *   - 11px 中文字笔画粘连（DESIGN.md：中文不使用 12px 以下）——「最小字号」
 *     修完同样没有守卫。
 *
 * 有人写个 `text-[11px]` 或把 fontSize 改回 px，CI 全绿，回归无声发生
 * （和 media-preferences.spec.ts / strokeWidth.spec.ts 同一个守卫形状）。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, resolve } from 'node:path'

const tailwind = readFileSync(resolve('tailwind.config.js'), 'utf8')
const css = readFileSync(resolve('src/styles/main.css'), 'utf8')

/** fontSize 配置块（第一个 `fontSize: {` 到它的配对收尾）。 */
function fontSizeBlock(): string {
  const start = tailwind.indexOf('fontSize: {')
  expect(start, 'tailwind.config.js 里找不到 fontSize').toBeGreaterThan(-1)
  let depth = 0
  for (let i = start; i < tailwind.length; i++) {
    if (tailwind[i] === '{') depth++
    if (tailwind[i] === '}') {
      depth--
      if (depth === 0) return tailwind.slice(start, i)
    }
  }
  return tailwind.slice(start)
}

function sourceFiles(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) {
      if (name !== '__tests__') sourceFiles(p, out)
    } else if (/\.(vue|ts)$/.test(name) && !name.endsWith('.d.ts')) {
      out.push(p)
    }
  }
  return out
}

describe('字号档：全 rem，最小 12px', () => {
  it('每一档都以 rem 声明', () => {
    const block = fontSizeBlock()
    const sizes = [...block.matchAll(/:\s*\[\s*'([^']+)'/g)].map((m) => m[1])
    expect(sizes.length, 'fontSize 档没解析出来').toBeGreaterThanOrEqual(7)
    for (const s of sizes) {
      expect(s, `字号档 ${s} 不是 rem —— 浏览器字号偏好会失效`).toMatch(/rem$/)
    }
  })

  // 决策 3-A：13px 中间档已删（12/13/14 相邻不到 2px，层级只能靠字重区分）。
  // Tailwind 默认自带 sm（14px）—— fontSize 必须整体替换默认表，extend 会
  // 把 sm 合并回来，于是 text-sm 与 text-base 又是同一个尺寸两个名字。
  it('没有 13px 中间档，且 fontSize 不在 extend 里', () => {
    const block = fontSizeBlock()
    expect(block, '13px 档回来了').not.toMatch(/\bsm:\s*\[/)
    expect(block).not.toContain('0.8125rem')
    // extend 内部不能有第二个 fontSize 声明（那会是合并而非替换）。
    const extendAt = tailwind.indexOf('extend: {')
    expect(extendAt).toBeGreaterThan(-1)
    expect(tailwind.slice(extendAt)).not.toContain('fontSize: {')
  })

  it('最小一档 ≥ 0.75rem（12px，中文字笔画不粘连的下限）', () => {
    const block = fontSizeBlock()
    const sizes = [...block.matchAll(/:\s*\[\s*'([\d.]+)rem'/g)].map((m) => parseFloat(m[1]))
    expect(sizes.length).toBeGreaterThanOrEqual(7)
    expect(Math.min(...sizes), '出现了 12px 以下的字号档').toBeGreaterThanOrEqual(0.75)
  })

  it('源码里没有已删除的 text-sm 档（13px 不存在了）', () => {
    for (const f of sourceFiles(resolve('src'))) {
      const src = readFileSync(f, 'utf8')
        .replace(/<!--[\s\S]*?-->/g, '')
        .replace(/\/\*[\s\S]*?\*\//g, '')
        .replace(/(^|\s)\/\/.*$/gm, '$1')
      expect(
        src,
        `${f} 还在用 text-sm —— 13px 档已删，这个类不生成任何样式，文字会退回继承字号`,
      ).not.toMatch(/\btext-sm\b/)
    }
  })

  it('源码里没有 12px 以下的任意值字号', () => {
    for (const f of sourceFiles(resolve('src'))) {
      const src = readFileSync(f, 'utf8')
      // text-[9px] / text-[0.65rem] 这类绕过档位的写法。
      for (const m of src.matchAll(/text-\[([\d.]+)(px|rem)\]/g)) {
        const v = parseFloat(m[1])
        const px = m[2] === 'px' ? v : v * 16
        expect(px, `${f} 里有 ${m[0]}（< 12px）`).toBeGreaterThanOrEqual(12)
      }
    }
  })

  it('root 字号没有被钉死', () => {
    // 钉死 html { font-size: 16px } 会让整个应用对用户的字号偏好零响应。
    // 剥掉注释再断言：main.css 头部就写着这句历史（「这里曾经钉死…」），
    // 那是文档不是规则。
    const code = css.replace(/\/\*[\s\S]*?\*\//g, '')
    expect(code).not.toMatch(/html\s*\{[^}]*font-size:\s*16px/)
  })
})
