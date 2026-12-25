/**
 * 移动端安全区（07-P3-3 回归守卫）。
 *
 * `viewport-fit=cover` 让页面铺进刘海与底部指示条；只写这一句而不给内容
 * 让位，顶栏的标题会被状态栏压住、底部按钮落在 Home 指示条里。happy-dom
 * 不解析 `env(safe-area-inset-*)`（都算 0），所以这里守的是三件事：viewport
 * 声明还在、让位规则写了且用 `env(..., 0px)` 兜底、裸路由（登录页）不再
 * 用固定 padding 把安全区盖掉。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const html = readFileSync(resolve('index.html'), 'utf8')
const css = readFileSync(resolve('src/styles/main.css'), 'utf8')
const loginView = readFileSync(resolve('src/views/LoginView.vue'), 'utf8')
const code = css.replace(/\/\*[\s\S]*?\*\//g, '')

describe('移动端安全区', () => {
  it('viewport 声明带 viewport-fit=cover（否则 env() 恒为 0）', () => {
    const meta = html.match(/<meta\s+name="viewport"\s+content="([^"]+)"/)
    expect(meta, 'index.html 里找不到 viewport meta').not.toBeNull()
    expect(meta![1]).toContain('viewport-fit=cover')
  })

  it('外壳与抽屉用 env(safe-area-inset-*) 让位，并带 0px 兜底', () => {
    for (const sel of ['.shell-root', '.shell-glass-header', '.shell-glass-drawer', '.shell-main']) {
      const at = code.indexOf(`${sel} {`)
      expect(at, `main.css 里找不到 ${sel} 的安全区规则`).toBeGreaterThan(-1)
    }
    // env() 不带兜底的话，不支持安全区的旧浏览器里整条声明失效。
    expect(code).toMatch(/env\(safe-area-inset-top, 0px\)/)
    expect(code).toMatch(/env\(safe-area-inset-bottom, 0px\)/)
    expect(code).toMatch(/env\(safe-area-inset-left, 0px\)/)
    expect(code).toMatch(/env\(safe-area-inset-right, 0px\)/)
  })

  it('登录页裸路由用 .login-safe 让位，不再用固定 px-4 py-6', () => {
    expect(code).toMatch(/\.login-safe\s*\{[^}]*env\(safe-area-inset-top/)
    // 根模板行（min-h-dvh）上挂 .login-safe。
    expect(loginView).toMatch(/<div class="login-safe[^"]*min-h-dvh/)
    expect(loginView).not.toMatch(/min-h-dvh[^"]*px-4 py-6/)
  })
})
