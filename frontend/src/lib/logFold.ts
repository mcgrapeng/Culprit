/**
 * 折叠规则：哪些相邻的行并成一组。
 *
 * 从 LogViewer.vue 里抽出来的纯函数。它决定「506 行日志在面板上是几行」，
 * 这是这个面板最容易出错、也最容易测的一块。
 *
 * 规则只有一条：**折叠「字面重复」，不折叠「看着像」**。折叠签名把
 * 附带的数字（端口、版本号、IP 分段、带单位的量）换成 N，因为那是同
 * 一条消息里的噪声；裸数字保留，因为它是事件本身：`user 123 logged in`
 * 和 `user 456 logged in` 是两条事件，`200 OK` 和 `500 OK` 也是。
 */

export interface FoldGroup<T> {
  /** 'run' = 折起来的连续重复；'single' = 单独一行；'date' = 日期分隔。 */
  kind: 'run' | 'single' | 'date'
  /** 分组的稳定标识（取这一组最老那行的 key，它跨刷新不变）。 */
  key: string
  lines: T[]
  expanded: boolean
  /** 只有 kind === 'date' 时有值：分隔条上写的日期。 */
  label?: string
}

export function normalize(text: string): string {
  return text
    .toLowerCase()
    .replace(/\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/g, 'UUID')
    .replace(/\b0x[a-f0-9]+\b/g, '0xN')
    // IPv4 整体归一化（端口单独走下面那条），否则两个客户端地址
    // 会把同一条 health check 分成两组。
    .replace(/\b\d{1,3}(?:\.\d{1,3}){3}\b/g, 'ip')
    // 附带的数字：紧跟 `:` `/` `.` 的（端口、版本号、路径段），
    // 以及带单位的量（100ms、512MB、12%）。它们是同一条消息里的
    // 噪声，折叠掉是对的。
    .replace(/(?<=[:/.])\d+/g, 'N')
    .replace(/\b\d+(?:\.\d+)?(ms|s|m|h|kb|mb|gb|tb|%|px|b)\b/g, 'N$1')
    // 裸数字是事件本身。
    .replace(/\s+/g, ' ')
    .trim()
}

/**
 * 把 `lines` 切成折叠组。连续 ≥3 行签名相同的并成一个 run，其余每行一组。
 *
 * `lines` 的顺序由调用方决定；run 的 key 取这一组**最后**那行（对 newest-first
 * 的输入来说就是最老的那条），因为 SSE 刷新只在前端接长，末尾是稳定锚点。
 */
export function foldRuns<T>(
  lines: T[],
  sigOf: (line: T) => string,
  keyOf: (line: T) => string,
  isExpanded: (key: string) => boolean,
): Array<FoldGroup<T>> {
  const out: Array<FoldGroup<T>> = []
  let i = 0
  while (i < lines.length) {
    const sig = sigOf(lines[i]!)
    let j = i + 1
    while (j < lines.length && sigOf(lines[j]!) === sig) j++
    if (j - i >= 3) {
      const key = keyOf(lines[j - 1]!)
      out.push({ kind: 'run', key, lines: lines.slice(i, j), expanded: isExpanded(key) })
      i = j
    } else {
      for (let k = i; k < j; k++) {
        out.push({ kind: 'single', key: keyOf(lines[k]!), lines: [lines[k]!], expanded: false })
      }
      i = j
    }
  }
  return out
}

/**
 * 在折叠组之间插入日期分隔。
 *
 * **时间列只有 HH:MM:SS。** 一个存在了 3 天的 Pod，缓冲里跨了两天时，两天
 * 的行长得一模一样 —— 而读者正要回答的常常是「这行是昨天还是今天」。
 * 日期以前只在 hover 的 title 里，不看 tooltip 就不知道。
 *
 * 分隔条说清楚哪一段是哪一天。
 *
 * **按「本地日」分**（与时间列同一个时区）—— 跨日的判断必须与读者看到
 * 的时间一致，否则分隔条会落在读者以为的同一天中间。
 *
 * @param dayOf  一行的本地日（如 `2026-12-10`）
 * @param label  日期分隔条上写的文字
 */
/**
 * 日期分隔组的形状 —— 它借用组的形状，只是 `lines` 是空的、`kind` 是 'date'。
 *
 * 借用而不是另立一个类型：面板里的组数组是同质的（一个数组装两类东西），
 * 而每处访问 `group.lines[0]` 的代码都靠「日期组没有行」这个事实避开它
 * —— 同一个类型让那些守卫只需要一处（`kind === 'date'` 的判断）。
 */
export interface DateSeparator<T> {
  kind: 'date'
  key: string
  lines: T[]
  expanded: boolean
  label: string
}

export function insertDateSeparators<T extends { key: string; lines: unknown[] }>(
  groups: T[],
  dayOf: (g: T) => string | null,
  label: (day: string) => string,
): Array<T | (T & DateSeparator<T['lines'][number]>)> {
  // **只有跨天才插。** 缓冲里只有一天时插一条分隔条是在最上面加一道
  // 没有人需要的横线 —— 而且它占一行高度，把日志往下推。
  const days = new Set<string>()
  for (const g of groups) {
    const day = dayOf(g)
    if (day) days.add(day)
  }
  if (days.size <= 1) return groups as Array<T | (T & DateSeparator<T['lines'][number]>)>

  const out: Array<T | (T & DateSeparator<T['lines'][number]>)> = []
  let prevDay: string | null = null
  for (const g of groups) {
    const day = dayOf(g)
    if (day && day !== prevDay) {
      // 分隔条的 key 用日期本身 —— 同一秒内重建时它是稳定的。
      out.push({
        ...g,
        kind: 'date',
        key: `date:${day}`,
        lines: [],
        expanded: false,
        label: label(day),
      } as T & DateSeparator<T['lines'][number]>)
      prevDay = day
    }
    out.push(g)
  }
  return out
}
