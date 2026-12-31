/**
 * 判定格子的颜色 —— 对象级（Node / Service / Workload / Ingress / PVC / HPA）
 * 判定格的**唯一**映射。
 *
 * ## 为什么要有这个文件
 *
 * 四个视图（NodesView / ServicesView / WorkloadsView / AccessView）各自写了
 * 一份 `acuityClass`，四份都把「tone 是 success」直接映成 `bg-success`。于是
 * 一个**全维度读不到**的对象（判定 tone 仍是 success，因为没有哪个维度是坏
 * 的 —— 只是全都没读到）在界面上是一颗绿格子：「稳定」。
 *
 * DESIGN.md 的 Acuity Cell Rule 说四个颜色只表达四件事：立即处理（红）/
 * 需要看一眼（琥珀）/ 稳定（绿）/ 没有级别（灰）。读不到的维度既不是「稳定」
 * 也不是「需要看一眼」——它是「没有级别可看」，落在灰。
 *
 * 与 `severityAcuity.ts` 同一条配色：灰是「没有级别可看」，`bg-muted-foreground/65`
 * 是那一档里最弱的（WCAG 1.4.11 非文字对比度标定过，≥3:1）。
 *
 * ## 只改 tone 为 success / 缺省时的格子
 *
 * tone 已经是 error / warning 的，保留它的颜色 —— 那是一个更硬的信号，
 * 读不到的维度不该把它抹平。
 */
export function verdictAcuityClass(
  tone: string | null | undefined,
  unknownDimensions: readonly string[] | null | undefined,
): string {
  if (tone === 'error') return 'bg-error'
  if (tone === 'warning') return 'bg-warning'
  // tone 是 success（或旧后端的缺省）但仍有读不到的维度：不是「稳定」。
  if (unknownDimensions && unknownDimensions.length > 0) return 'bg-muted-foreground/65'
  return 'bg-success'
}
