/**
 * 资源用量的格式化。
 *
 * ## 为什么单独一个模块
 *
 * 「1.5 核」与「1.2 GiB」这两句话在 Overview、节点页、Pod 详情页都要说，
 * 而三处的说法必须一致 —— 同一个数在两个页面上印成两种样子，读者会以为
 * 它们是两份不同的数据。所以格式化只有这一份。
 *
 * ## 为什么字节要换算
 *
 * metrics.k8s.io 原生给的是**字节**。`402653184` 读者读不出来，而
 * `384 MiB` 一眼就知道是多大。CPU 不换算 —— 「核」本来就是人能用的单位。
 *
 * **换算只在这里做。** 后端给的就是字节，别的层不要再换一遍。
 */

/** 字节 → 人类可读的二进制单位。 */
export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes)) return '—'
  if (bytes === 0) return '0 B'
  const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB']
  let value = Math.abs(bytes)
  let unit = 0
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024
    unit += 1
  }
  const sign = bytes < 0 ? '-' : ''
  // 整数单位（字节）不写小数；其余保留一位。
  const digits = unit === 0 ? 0 : 1
  return `${sign}${value.toFixed(digits)} ${units[unit]}`
}

/** 核 → 「1.5 核」这样的短形式（单位名由 i18n 补，这里只给数字）。 */
export function formatCores(cores: number | null | undefined): string {
  if (cores === null || cores === undefined || !Number.isFinite(cores)) return '—'
  if (cores === 0) return '0'
  // 小于 0.1 核时写毫核 —— 0.03 核读者读不出「很闲」。
  if (cores < 0.1) return `${Math.round(cores * 1000)}m`
  return cores < 10 ? cores.toFixed(2).replace(/\.?0+$/, '') : cores.toFixed(1)
}

/**
 * 百分比 → 短形式。**读不到（null）不是 0%。**
 *
 * 「0%」是一句关于资源的事实，「读不到」是关于权限与 metrics-server
 * 存在性的事实。混起来，页面就会对着一个读不到的集群说「所有 Pod 的
 * CPU 都是 0」。
 */
export function formatPct(pct: number | null | undefined): string {
  if (pct === null || pct === undefined || !Number.isFinite(pct)) return '—'
  if (pct === 0) return '0%'
  if (pct < 10) return `${pct.toFixed(1)}%`
  return `${Math.round(pct)}%`
}
