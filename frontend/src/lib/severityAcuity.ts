/**
 * 行级严重度 → 严重度格子（acuity cell）的**唯一**映射。
 *
 * ## 为什么要有这个文件
 *
 * `LogViewer.vue` 与 `AggregatedLogStage.vue` 各自写了一份 `acuity*Class`，
 * 对同一个词说两件事：一条 `debug` 行在单 Pod 面板里是灰的（「没有级别」），
 * 在聚合舞台上是绿的（「稳定」）—— 而 DESIGN.md 的 Acuity Cell Rule 写的
 * 是「四个颜色只说四件事：立即处理（红）/ 需要看一眼（琥珀）/ 稳定（绿）/
 * 没有级别（灰）」。同一条日志在两个界面上换了语义，读者要么重新学一遍
 * 图例，要么把一条 debug 行读成「这一行是健康的」。
 *
 * 分档与 `useLogSeverityCounts` 的五个桶（error / warn / info / debug /
 * unknown）同源：error 桶红、warn 桶琥珀、info 桶绿，**debug 桶与 unknown
 * 桶都是灰** —— 两档都只是「这一行没有需要人看的级别」，区别在计数器里，
 * 不在格子的颜色里。unknown 比 debug 再暗一档（65% vs 80%）：那是「分类器
 * 根本没读出级别」，比「读出来了，是 debug」更弱一档。
 *
 * 两档不透明度按 WCAG 1.4.11 的非文字对比度 ≥3:1 标定：旧写法 40% / 25%
 * 在亮色 muted 表面上实测 1.86:1 / 1.42:1，等于看不见。80% / 65% 在最差的
 * 三个表面（background / card / muted）上、两个主题下均 ≥3:1。
 *
 * 只给行级严重度用。Pod / 容器 / 节点这些**对象**的格子走各自的判定
 * （`lib/podVerdict.ts` / `lib/container.ts`）：对象的判定读过 facts，与
 * 「这一行日志上印着哪个级别词」不是同一个问题，但两套映射产出的是同一组
 * 四个类名 —— Verdict Cell Rule 要的「同一套四色」由此成立。
 */

/** 已识别为故障的级别（与 `isErrorSeverity` / 错误计数桶同一张表）。 */
const ERROR_SEVERITIES = new Set(['error', 'err', 'critical', 'fatal', 'alert', 'emergency'])

/**
 * 行级严重度格子的类名。
 *
 * 未识别 / 空值走最后一档，不猜、不默认成绿：一行没有级别词的日志不是
 * 「稳定的日志」，它只是没有级别 —— 这正是当初把 unknown 从 info 桶里
 * 拆出来的那条理由（见 `useLogSeverityCounts`）。
 */
export function severityAcuityClass(severity: string | null | undefined): string {
  const s = (severity ?? '').toLowerCase()
  if (ERROR_SEVERITIES.has(s)) return 'bg-error'
  if (s === 'warn' || s === 'warning') return 'bg-warning'
  if (s === 'info' || s === 'notice') return 'bg-success'
  if (s === 'trace' || s === 'debug') return 'bg-muted-foreground/80'
  return 'bg-muted-foreground/65'
}
