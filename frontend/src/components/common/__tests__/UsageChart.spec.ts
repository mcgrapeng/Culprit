/**
 * 用量图表 —— 读不到的类目不能被画成 0。
 *
 * uPlot 对 null 的处理是「不画那根条」。而「不画」与「画一根 0 高度的
 * 条」在视觉上分不出来 —— 读者会以为那个节点不用 CPU。所以类目名后面要
 * 带「读不到」的标记。
 *
 * canvas 在 jsdom 里画不出来，所以这里断言的是**数据与描述**（那正是
 * 驱动 canvas 的东西），渲染由 e2e 在真浏览器里验。
 */
import { beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import UsageChart from '@/components/common/UsageChart.vue'
import { USAGE_SCALES } from '@/lib/usageScales'
import { getI18n } from '@/i18n'

const i18n = getI18n()

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
})

const series = [
  { key: 'CPU', label: 'node-a', value: 1.2, limit: 4 },
  { key: 'CPU', label: 'node-c', value: null, limit: null },
]

describe('UsageChart', () => {
  it('读不到的类目在名字后面标出来', () => {
    const wrapper = mount(UsageChart, {
      props: {
        series,
        formatValue: (v) => String(v),
        chartLabel: '资源用量',
      },
      global: { plugins: [i18n] },
    })
    // canvas 里的字读不到，但容器有 role="img" + aria-label。
    const label = wrapper.attributes('aria-label')
    expect(label).toContain('node-c')
    expect(label).toContain('读不到')
  })

  it('读得到的类目不带标记', () => {
    const wrapper = mount(UsageChart, {
      props: {
        series: [{ key: 'CPU', label: 'node-a', value: 1.2, limit: 4 }],
        formatValue: (v) => String(v),
        chartLabel: '资源用量',
      },
      global: { plugins: [i18n] },
    })
    const label = wrapper.attributes('aria-label')
    expect(label).toContain('node-a')
    expect(label).not.toContain('读不到')
  })

  it('读屏描述给出每个类目的值与限额', () => {
    const wrapper = mount(UsageChart, {
      props: {
        series: [{ key: 'CPU', label: 'node-a', value: 1.2, limit: 4 }],
        formatValue: (v) => String(v),
        chartLabel: '资源用量',
      },
      global: { plugins: [i18n] },
    })
    const label = wrapper.attributes('aria-label')
    expect(label).toContain('CPU node-a 1.2 / 4')
  })

  it('图形本身对读屏隐藏（否则读屏会念一堆 canvas 噪声）', () => {
    const wrapper = mount(UsageChart, {
      props: {
        series,
        formatValue: (v) => String(v),
        chartLabel: '资源用量',
      },
      global: { plugins: [i18n] },
    })
    expect(wrapper.find('.usage-chart__canvas').attributes('aria-hidden')).toBe('true')
  })

  it('值轴从 0 起 —— 用量条从 0 起是事实', () => {
    // 从「最小值」起会把 0.5 核画得跟 5 核一样长，而读者要回答的问题是
    // 「它占了自己额度的多少」（DESIGN.md 的 The Usage Is Not A Signal Rule）。
    expect(USAGE_SCALES.s0?.range).toEqual([0, null])
    expect(USAGE_SCALES.s1?.range).toEqual([0, null])
  })
})
