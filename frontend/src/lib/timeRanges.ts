/**
 * 日志的时间窗档位 —— 单 Pod 日志面板与聚合日志页共用这一份清单。
 *
 * 一份而不是两份：两处各写一个数组，迟早会有一处多出「7d」而另一处没有，
 * 而读者在两个页面上看到的档位不一样时，没人说得清哪个才是产品的口径。
 *
 * 它是**窗口**不是筛选 —— 换窗口是重新回填证据（哪一段日志被读了回来），
 * 不是把已经回来的行再筛一遍。所以 `null`（不限）是其中一档，而不是「没选」。
 */
export const TIME_RANGES = [
  { value: null, labelKey: 'log.timeRangeAll' },
  { value: '5m', labelKey: 'log.timeRange5m' },
  { value: '15m', labelKey: 'log.timeRange15m' },
  { value: '1h', labelKey: 'log.timeRange1h' },
  { value: '6h', labelKey: 'log.timeRange6h' },
  { value: '24h', labelKey: 'log.timeRange24h' },
] as const

/** 一档窗口的值（`null` = 不限）。发给接口的也是这个原样 token。 */
export type TimeRangeValue = (typeof TIME_RANGES)[number]['value']

/**
 * 一档窗口对应的文案 key；值不在清单里时返回 `null`。
 *
 * 调用方拿到 `null` 就原样显示那个值（后端也接受 ISO）—— 编一个档位名
 * 出来会是关于窗口的假事实。
 */
export function timeRangeLabelKey(value: string | null): string | null {
  const hit = TIME_RANGES.find((r) => r.value === (value ?? null))
  return hit ? hit.labelKey : null
}
