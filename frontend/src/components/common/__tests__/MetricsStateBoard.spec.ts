/**
 * 资源用量的状态板 —— 三种「没有」必须长得不一样。
 *
 * | 状态 | 含义 | 能重试吗 |
 * |---|---|---|
 * | `unreadable` | metrics API 读不到（没装 metrics-server / 被裁 / 没权限） | 不能 |
 * | `failed` | 请求失败（网络断了 / 后端 500） | 能 |
 * | `empty` | API 活着，但没有节点上报 | 不能（等它报） |
 *
 * 混起来的后果：页面对着一个读不到的集群说「这里没有用量」—— 那是关于
 * 集群的假话（真相是「没读到」）。
 */
import { beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import MetricsStateBoard from '@/components/common/MetricsStateBoard.vue'
import { getI18n } from '@/i18n'

const i18n = getI18n()

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
})

describe('MetricsStateBoard', () => {
  it('读不到时说出原因，并说清「不是没有」', () => {
    const wrapper = mount(MetricsStateBoard, {
      props: { unreadableReason: '集群未安装 metrics-server' },
      global: { plugins: [i18n] },
    })
    expect(wrapper.text()).toContain('读不到资源用量')
    expect(wrapper.text()).toContain('集群未安装 metrics-server')
    // 这半句是重点：把「没读到」与「没有」分开。
    expect(wrapper.text()).toContain('不是「没有用量」')
  })

  it('请求失败与读不到说不同的话', () => {
    const wrapper = mount(MetricsStateBoard, {
      props: { errorStatus: 500 },
      global: { plugins: [i18n] },
    })
    expect(wrapper.text()).toContain('用量读取失败')
    expect(wrapper.text()).toContain('500')
    expect(wrapper.text()).not.toContain('不是「没有用量」')
  })

  it('加载中不说「没有」—— 那是关于集群的假话', () => {
    const wrapper = mount(MetricsStateBoard, {
      props: { hasData: false, loading: true },
      global: { plugins: [i18n] },
    })
    // 加载中不是任何一种「没有」—— 状态板什么都不显示。
    expect(wrapper.find('.glass-state').exists()).toBe(false)
  })

  it('API 活着但没有节点上报 —— 与「读不到」分开', () => {
    const wrapper = mount(MetricsStateBoard, {
      props: { hasData: false },
      global: { plugins: [i18n] },
    })
    expect(wrapper.text()).toContain('没有节点上报用量')
    expect(wrapper.text()).not.toContain('读不到资源用量')
  })

  it('有数据时不渲染状态板', () => {
    const wrapper = mount(MetricsStateBoard, {
      props: { hasData: true },
      global: { plugins: [i18n] },
    })
    expect(wrapper.find('.glass-state').exists()).toBe(false)
  })
})
