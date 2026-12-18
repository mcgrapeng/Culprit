/**
 * 服务端降噪之后，前端要重现「模型看到的那份片段」—— 为了引用角标能定位。
 *
 * ## 为什么前端也要做这一步
 *
 * 降噪（相邻重复行折成一行 + `(xN)`）发生在**服务端**（`log_denoise.py`）：
 * 那是不该由浏览器说了算的决定。但模型引用的是**它看到的那一行**，也就是
 * 折叠后的 `boom  (x3)`。而 `aiCitations.ts` 只认「整行精确相等」—— 手里的
 * 片段如果还是原始的 500 行 `boom`，那句引用永远匹配不上，角标永远不出现。
 *
 * 所以服务端在 `evidence` 帧里把**折叠记录**发回来：`collapsed = [[原下标, 次数]]`。
 * 这里按记录机械地重现折叠结果 —— 同样的输入产生同样的输出，而且与遮蔽是
 * 同一条链（先遮蔽、再折叠）。
 *
 * ## 反查原文
 *
 * 角标点下去要跳到日志里那一行，面板里只有原文。所以把 `boom  (x3)` 的
 * 计数标记剥掉就得到原始文本 —— 那正是服务端折叠时用的那一行（第一次出现）。
 * 反向映射与遮蔽的 `originalLineFor` 是同一条思路。
 */

/** 服务端发回来的折叠记录：`[原下标, 连续次数]`。 */
export type CollapsedRecord = [number, number]

/** 折叠标记的格式，与 `log_denoise.py` 的 `"{line}  (x{count})"` 一致。 */
const MARKER = /\s{2}\(x(\d+)\)$/

/**
 * 按折叠记录把片段重现成模型看到的样子。
 *
 * `lines` 是已经**遮蔽过**的那份（遮蔽与折叠同链，顺序不能颠倒）。
 * 返回的新片段里：被折的行只留一行 + `(xN)`，其余原样。
 *
 * 记录里的下标越界就跳过 —— 那是一份与片段对不上的数据，硬改只会把
 * 角标指向更错的地方。
 */
export function applyCollapse(
  lines: string[],
  collapsed: readonly CollapsedRecord[],
): string[] {
  if (!collapsed.length) return lines
  const out: string[] = []
  // 先按原下标排序，再一个个复制：折叠是「在原始顺序上」发生的。
  const sorted = [...collapsed].sort((a, b) => a[0] - b[0])
  let i = 0
  let c = 0
  while (i < lines.length) {
    const rec = sorted[c]
    if (rec && rec[0] === i && rec[1] > 1) {
      out.push(`${lines[i]}  (x${rec[1]})`)
      i += rec[1]
      c++
      continue
    }
    if (rec && rec[0] < i) {
      // 记录已经过了这个位置（重复/乱序）—— 丢掉它，继续。
      c++
      continue
    }
    out.push(lines[i]!)
    i++
  }
  return out
}

/**
 * 折叠后的那一行 → 原始文本。
 *
 * 模型引用的是 `boom  (x3)`，日志面板里是 `boom`。把计数标记剥掉就回去。
 * 不是折叠行就原样返回。
 */
export function originalFromCollapsed(text: string): string {
  return text.replace(MARKER, '')
}

/** 这一行是不是折叠出来的（带 `  (xN)` 标记）。 */
export function isCollapsed(text: string): boolean {
  return MARKER.test(text)
}
