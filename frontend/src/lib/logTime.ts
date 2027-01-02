/**
 * 日志时间戳的**显示层**格式化 —— 时间列、tooltip、时区芯片共用一份。
 *
 * 从 `LogViewer.vue` 里抽出来的纯函数。它没有任何 Vue 依赖（除了
 * `currentLocale()` 那个全局 locale 读取），所以能单独测。
 *
 * ## 三条不能退的口径
 *
 * 1. **`undefined` 不是 locale。** 交给 `Intl` 的 `undefined` 是「宿主报
 *    什么就用什么」—— 而那不是读者选的语言。没有 locale 环境的机器上
 *    （CI 容器、`LANG` 没设的终端）它会退化成 `und`，于是时间列印出
 *    `12 9` 这种没有月、没有日的形状。
 * 2. **24 小时制显式给。** `hour12: false` 让形状不依赖 locale —— 只有
 *    数字与分隔符跟着 locale 走。
 * 3. **纳秒要裁到毫秒。** apiserver 的时间戳是
 *    `2026-12-12T10:00:00.005646139Z`（九位小数），而 ECMAScript 的日期
 *    时间格式只允许三位 —— 浏览器拒绝解析时会**把原始 UTC 字符串原样印
 *    在时间列上**，读者看到的不是本地时间而是一串 ISO。
 */
import { currentLocale } from '@/lib/utils'

/**
 * 解析时间戳，裁到毫秒。
 *
 * 解析不了返回 `null` —— 调用方据此保留原始字符串（比伪造一个时间诚实）。
 */
export function toDate(ts: string): Date | null {
  const d = new Date(ts.replace(/(\.\d{3})\d+/, '$1'))
  return Number.isNaN(d.getTime()) ? null : d
}

/**
 * 时间列的格式器（本地时间，24 小时制）。
 *
 * 建在函数里而不是模块级常量：locale 是会变的（读者在设置里切语言），
 * 建一次的 `Intl.DateTimeFormat` 不跟着变。调用方自己缓存（`computed`）。
 */
export function makeLocalTimeFmt(locale: string = currentLocale()): Intl.DateTimeFormat {
  return new Intl.DateTimeFormat(locale, {
    hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
  })
}

/** 完整 UTC 时间戳（带日期）的格式器 —— tooltip 用。 */
export function makeUtcDateTimeFmt(): Intl.DateTimeFormat {
  return new Intl.DateTimeFormat('en-GB', {
    year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit',
    hour12: false, timeZone: 'UTC',
  })
}

/** `HH:MM:SS` 本地时间；解析不了就原样返回。 */
export function fmtLocalTime(
  ts: string, fmt: Intl.DateTimeFormat = makeLocalTimeFmt(),
): string {
  const d = toDate(ts)
  return d ? fmt.format(d) : ts
}

/**
 * 完整 UTC 时间戳（带日期）。
 *
 * 时间列只显示 `HH:MM:SS`，所以一个跑了几天的 Pod 会有一批看起来一模一样
 * 的行（不同日的同一时刻）。日期以前靠应用自己印在行首、那个前缀现在被剥
 * 掉了 —— 于是日期住进了 tooltip。
 */
export function fmtUtcDateTime(
  ts: string, fmt: Intl.DateTimeFormat = makeUtcDateTimeFmt(),
): string {
  const d = toDate(ts)
  return d ? fmt.format(d) + 'Z' : ts
}

/** 时区偏移，`UTC+08:00` 形状（tooltip 用）。 */
export function tzOffset(now: Date = new Date()): string {
  const off = -now.getTimezoneOffset()
  const sign = off >= 0 ? '+' : '-'
  const h = String(Math.floor(Math.abs(off) / 60)).padStart(2, '0')
  const m = String(Math.abs(off) % 60).padStart(2, '0')
  return `UTC${sign}${h}:${m}`
}

/** 同一个偏移，短到能放进一枚芯片：`UTC+8` / `UTC+5:30` / `UTC`。 */
export function tzShort(now: Date = new Date()): string {
  const off = -now.getTimezoneOffset()
  const sign = off >= 0 ? '+' : '-'
  const h = Math.floor(Math.abs(off) / 60)
  const m = Math.abs(off) % 60
  return `UTC${sign}${h}${m ? ':' + String(m).padStart(2, '0') : ''}`
}
