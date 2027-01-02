/**
 * 用量摘要 —— 一个数加一个比例。
 *
 * 守的是那件最容易被弄错的事：**读不到不能显示成 0**。
 *
 * 0% 是一句关于资源的假事实（「这个容器一点 CPU 都没用」）；「读不到」
 * 是关于权限与 metrics-server 存在性的事实。两者混了，读者就会去查一个
 * 并不存在的问题。
 */
import { beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import UsageSummary from '@/components/common/UsageSummary.vue'
import { getI18n } from '@/i18n'

const i18n = getI18n()

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
})

describe('UsageSummary', () => {
  it('读得到时给出用量、限额与百分比', () => {
    const wrapper = mount(UsageSummary, {
      props: {
        cpu: 1.2,
        cpuLimit: 4,
        memory: 512 * 1024 ** 2,
        memoryLimit: 1024 ** 3,
      },
      global: { plugins: [i18n] },
    })
    expect(wrapper.text()).toContain('1.2')
    expect(wrapper.text()).toContain('30%')
    expect(wrapper.text()).toContain('512.0 MiB')
    expect(wrapper.text()).toContain('50%')
  })

  it('读不到时写「读不到」，不写 0%', () => {
    const wrapper = mount(UsageSummary, {
      props: { cpu: null, cpuLimit: null, memory: null, memoryLimit: null },
      global: { plugins: [i18n] },
    })
    expect(wrapper.text()).toContain('读不到')
    expect(wrapper.text()).not.toContain('0%')
  })

  it('没有限额时不写百分比（那是「不限」，不是 0%）', () => {
    const wrapper = mount(UsageSummary, {
      props: { cpu: 1.2, cpuLimit: null, memory: 100, memoryLimit: null },
      global: { plugins: [i18n] },
    })
    expect(wrapper.text()).toContain('1.2')
    expect(wrapper.text()).not.toContain('0%')
  })

  it('真的 0 就是 0% —— 与「读不到」分开', () => {
    const wrapper = mount(UsageSummary, {
      props: { cpu: 0, cpuLimit: 4, memory: 0, memoryLimit: 1024 },
      global: { plugins: [i18n] },
    })
    expect(wrapper.text()).toContain('0%')
  })
})
