/**
 * 一行日志的**前后上下文** —— grep `-C` 的那件事。
 *
 * ## 为什么值得做
 *
 * 一条报错行本身几乎没有信息量：`connection refused` 说明连接被拒，不说明
 * 谁在连谁、它前后那两行做了什么准备、下一行是不是又重试了一次。值班时真正
 * 要看的是**它周围的几行** —— 而在一个几千行的轴上，把报错行前后的行
 * 捞到眼前需要滚动、数行、再滚动回来。
 *
 * ## 口径
 *
 * - `before` / `after` 是轴上**相邻**的行（同一批筛选后的可见行），不是
 *   「同一 Pod 的行」也不是「同一容器」 —— 聚合轴的意义就是多副本按时间
 *   并在一起；跨副本的相邻正是排障要看的东西（另一个副本在同一时刻做了什么）。
 * - 越界就是没有（不绕回、不补空行）—— 第一行的「上下文」是空的，这本身
 *   就是「它前面没有东西」这个事实。
 * - 不筛选、不裁剪：上下文按原样给出，每行自带归属与级别，由调用方渲染。
 */
export interface ContextSlice<T> {
  before: T[]
  after: T[]
  /** 该行在输入数组里的下标；-1 = 找不到。 */
  index: number
}

/**
 * 取第 `index` 行的前后 `radius` 行。
 *
 * `radius <= 0` 或下标越界时返回空上下文（`index: -1`），而不是抛错 ——
 * 读者可能刚好在下标失效的同一刻点了按钮（筛选变化把行挤掉了）。
 */
export function contextAround<T>(
  lines: ReadonlyArray<T>,
  index: number,
  radius = 3,
): ContextSlice<T> {
  if (index < 0 || index >= lines.length || radius <= 0) {
    return { before: [], after: [], index: -1 }
  }
  const start = Math.max(0, index - radius)
  const end = Math.min(lines.length, index + radius + 1)
  return {
    before: lines.slice(start, index),
    after: lines.slice(index + 1, end),
    index,
  }
}

/** 上下文窗口的半径（前后各几行）。 */
export const DEFAULT_CONTEXT_RADIUS = 3
export const MAX_CONTEXT_RADIUS = 10
