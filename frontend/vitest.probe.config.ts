import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath, URL } from 'node:url'

/**
 * 探针专用的 vitest 配置。
 *
 * 探针住在 `../audit/probes/frontend/`，**不在** `src/` 下 —— 主配置只收
 * `src/` 下的 `.test.ts` / `.spec.ts`，所以 CI 不会碰它们。这是故意的：探针先在
 * 基线上验证为红（对未修改的代码给「不合格」的分数），放在正常路径里 CI 会红。
 *
 * 探针是评测工具，不是仓库的测试 —— 它们对着**产物**跑，由 harness
 * （`audit/scripts/run-one.sh`）显式调用，不是 `npm test` 的一部分。
 *
 * ## 为什么走 symlink
 *
 * 探针必须在 `frontend/src/` 之外（否则 CI 会收它），但它 import 的是
 * `@vue/test-utils`、`pinia` 和 `@/...` —— 这些包在 `frontend/node_modules` 与
 * `frontend/src` 里。文件一旦搬到 `frontend/` 之外，Node 的模块解析从它自己的
 * 目录往上找，就找不到 frontend 的依赖了。
 *
 * 两处配置是配套的，缺一不可：
 *
 *   - `frontend/audit-probes` 是指向 `../audit/probes/frontend` 的**符号链接**。
 *     文件在版本库里的位置是 `audit/probes/frontend/`（不在 `src/` 下），但
 *     vitest 看到的是 `frontend/audit-probes/...`，于是模块解析从 `frontend/`
 *     往上走，依赖找得到。
 *   - `preserveSymlinks: true`：Vite 默认会把 symlink 解析成**真实路径**，
 *     于是又回到 `frontend/` 之外，fs 检查把它拒了
 *     （报 "Cannot find module '/@fs/...'"）。保留 symlink 路径就不会。
 *
 * 用法（必须在 frontend/ 目录下跑，setupFiles 与别名都相对于它）：
 *
 *   node_modules/.bin/vitest run --config vitest.probe.config.ts
 */
export default defineConfig({
  plugins: [vue()],
  resolve: {
    // 见上：少了这一行，Vite 会把 symlink 解析成真实路径再拒掉。
    preserveSymlinks: true,
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
  },
  test: {
    environment: 'happy-dom',
    globals: true,
    include: ['audit-probes/**/*.{test,spec}.{ts,js}'],
    exclude: ['node_modules', 'dist'],
    setupFiles: ['./vitest.setup.ts'],
    // 与主配置同一个预算：机器忙的时候 5 秒会切断用例，报出来的是超时而
    // 不是断言失败 —— 那样的红没有信息量。
    testTimeout: 30000,
  },
})
