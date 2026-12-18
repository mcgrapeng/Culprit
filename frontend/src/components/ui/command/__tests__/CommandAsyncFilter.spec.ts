/**
 * 异步条目的过滤表 —— 三个已实测过的缺陷的回归守卫（full-QA 2026-12-17）。
 *
 * ## 1. 假空状态
 *
 * 命令面板的 Pod 结果是异步拉回来的：读者先打字、Pod 后到。而过滤表只在
 * `filterState.search` 变化时算一次，于是后到的条目从未被计分，
 * `filtered.count` 停在 0 —— `<CommandEmpty>` 说「没有匹配」，列表里却
 * 列着 2 个 Pod。**两句话同时出现在一个面板上。**
 *
 * ## 2. 关键词搜不到
 *
 * 条目把搜索关键词都放在 `:value` 里（双语别名、路径），而注册进过滤表的
 * 是 DOM 的 `textContent`（只有一句标签）。于是搜 `bookmark`、`收藏`、
 * `容器`、`preferences` 一条都搜不到 —— 那些关键词全部白写。
 *
 * ## 3. 收缩后再放宽
 *
 * 搜索词变窄时条目会被 `v-if` 卸掉，`onUnmounted` 把它从 `allItems` 删掉。
 * 光靠 `watch(search)` 重算时，条目可能还没重新挂载（甚至永远不挂载）——
 * 这一条守的是那杯未发生：放宽后条目必须回得来。
 *
 * 三条都是同一个根因：**过滤表只在搜索词变化时算**，而它描述的是会变的
 * 集合。这里直接对组件库的行为做断言，不经过命令面板。
 */
import { describe, expect, it } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { defineComponent, h, ref, type Ref } from 'vue'
import Command from '../Command.vue'
import CommandInput from '../CommandInput.vue'
import CommandList from '../CommandList.vue'
import CommandEmpty from '../CommandEmpty.vue'
import CommandGroup from '../CommandGroup.vue'
import CommandItem from '../CommandItem.vue'

const EMPTY_TEXT = 'No results'

/** 一张可增长的表：`items` 是响应式的，模拟「先打字、结果后到」。 */
function harness(items: Ref<Array<{ value: string; label: string }>>) {
  const Comp = defineComponent({
    setup() {
      return () => h(Command, null, {
        default: () => [
          h(CommandInput, { placeholder: 'q' }),
          h(CommandList, null, {
            default: () => [
              h(CommandEmpty, null, { default: () => EMPTY_TEXT }),
              h(CommandGroup, null, {
                default: () => items.value.map(i =>
                  h(CommandItem, { key: i.value, value: i.value }, { default: () => i.label }),
                ),
              }),
            ],
          }),
        ],
      })
    },
  })
  return mount(Comp, { attachTo: document.body })
}

const options = (w: ReturnType<typeof harness>) => w.findAll('[role="option"]').length

describe('Command 的过滤表跟着条目走，不只是跟着搜索词走', () => {
  it('搜索词先到、条目后到：不出现「No results」与结果并存', async () => {
    const items = ref<Array<{ value: string; label: string }>>([])
    const w = harness(items)
    await flushPromises()

    await w.find('input').setValue('timeline')
    await flushPromises()
    // 还没结果时，空状态是对的。
    expect(w.text()).toContain(EMPTY_TEXT)

    // 异步结果到货。
    items.value = [{ value: 'timeline what changed', label: 'What changed' }]
    await flushPromises()
    await flushPromises()

    expect(options(w)).toBe(1)
    expect(w.text(), '空状态与结果并存 —— 读者看到的是「没找到」').not.toContain(EMPTY_TEXT)
    w.unmount()
  })

  it('关键词在 :value 里，不在 DOM 文本里 —— 搜得到', async () => {
    const items = ref([
      { value: 'timeline what changed 时间线 变更 bookmark', label: 'What changed' },
    ])
    const w = harness(items)
    await flushPromises()

    for (const q of ['bookmark', '时间线', '变更']) {
      await w.find('input').setValue(q)
      await flushPromises()
      expect(options(w), `搜 "${q}" 没搜到（关键词只在 :value 里）`).toBe(1)
    }
    w.unmount()
  })

  it('DOM 文本也参与匹配（?:value 只放了值、标签是人看的字）', async () => {
    // AppSelect 的形状：`:value` 是选项值（`_all`），标签才是读者看到的名字。
    const items = ref([{ value: '_all', label: 'All namespaces' }])
    const w = harness(items)
    await flushPromises()

    await w.find('input').setValue('namespaces')
    await flushPromises()
    expect(options(w)).toBe(1)
    w.unmount()
  })

  it('收缩后再放宽，条目不丢', async () => {
    const items = ref([
      { value: 'events 事件', label: 'Events' },
      { value: 'nodes 节点', label: 'Nodes' },
    ])
    const w = harness(items)
    await flushPromises()

    await w.find('input').setValue('nonsense')
    await flushPromises()
    expect(options(w)).toBe(0)

    await w.find('input').setValue('events')
    await flushPromises()
    await flushPromises()
    expect(options(w), '放宽搜索词后条目没回来').toBe(1)
    w.unmount()
  })
})
