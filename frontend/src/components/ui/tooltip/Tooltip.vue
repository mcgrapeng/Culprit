<script setup lang="ts">
import type { HTMLAttributes } from 'vue'
import {
  TooltipContent,
  TooltipPortal,
  TooltipProvider,
  TooltipRoot,
  TooltipTrigger,
} from 'reka-ui'
import { cn } from '@/lib/utils'

/**
 * 一枚带说明的图标按钮的说明气泡。
 *
 * 以前工具栏全靠原生 `title=`：不可样式化、延迟固定（约 700ms 起）、触屏上
 * 完全不出现。换成 reka 的 Tooltip 之后有三件事变了：
 *
 *   - **首枚延迟、后续瞬开。** provider 记着「刚刚开过一个」，`skipDelayDuration`
 *     窗口内下一个不再等延迟，且 `data-state="instant-open"` 让它零动画出现
 *     （见 main.css 的 `.tooltip-content`）。整条工具栏因此显得快，而首枚仍然
 *     慢到不会因为鼠标掠过就弹出来。
 *   - **键盘与触屏也能拿到。** focus 触发，触屏点按也有。
 *   - **可样式化**，与产品的 token 一致。
 *
 * ## 为什么默认自带 Provider
 *
 * reka 的 `TooltipRoot` / `TooltipTrigger` 无条件 `injectTooltipProviderContext()`，
 * 而那个 inject **没有 fallback**（见 node_modules/reka-ui/dist/shared/
 * createContext.js：缺 provider 直接 throw）。这个组件被 LogViewer 用，而测试是
 * 直接 `mount(LogViewer)` 的 —— Provider 只放 App.vue 的话，92 个测试文件里
 * 每一个挂载日志面板的用例都会抛。
 *
 * ## 自带 Provider 的代价：瞬开窗口不共享
 *
 * `isOpenDelayed` 是 Provider 的**实例级 ref**（reka-ui/dist/Tooltip/
 * TooltipProvider.js:51），而 `TooltipRoot.onTriggerEnter` 读的正是它
 * （TooltipRoot.js:99）—— 读到 true 就走 400ms 延迟。所以**每枚自带 Provider 的
 * 按钮都独立等满 400ms**，上一枚弹开过对它没有任何影响。
 *
 * 这句原来写的是「工具栏那十枚按钮全在 LogViewer 里、且都经由这个组件 ——
 * 瞬开在它们之间照旧成立」，而那正是**错的**：9 枚按钮 = 9 个互不相干的
 * `isOpenDelayed`。要瞬开成立，同一条工具栏必须共用一个 Provider：外层包一个
 * `<TooltipProvider>`，内部的 `<Tooltip :standalone="false">`。
 *
 * `standalone` 默认 true 是为了零散使用与测试能自给自足；**要瞬开就传 false**。
 */
const props = withDefaults(
  defineProps<{
    /** 说明文字。空串时不渲染 tooltip（按钮照旧可点）。 */
    content?: string
    side?: 'top' | 'right' | 'bottom' | 'left'
    /** 触发器与气泡的间距。 */
    sideOffset?: number
    class?: HTMLAttributes['class']
    /**
     * 自己不带 Provider —— 调用方在外面包了一个共享的。
     *
     * **默认 true（自带 Provider）。** reka 的 `TooltipRoot` 无条件
     * `injectTooltipProviderContext()`，而那个 inject 没有 fallback（缺 provider
     * 直接 throw），所以零散使用与直接 `mount()` 的测试必须能自给自足。
     *
     * **false 时用的是外面那个 Provider 的 `isOpenDelayed`。** 而
     * `isOpenDelayed` 是 Provider 的**实例级 ref**（reka-ui/dist/Tooltip/
     * TooltipProvider.js:51），`onOpen` / `onClose` 只改自己那个实例 ——
     * 所以一枚按钮弹开后，**另一个 Provider 下的按钮照旧等满 400ms**。
     *
     * 这就是「首枚延迟、后续瞬开」原先不生效的原因：工具栏上每枚按钮各带一个
     * Provider，7 枚 = 7 个互不相干的 `isOpenDelayed`，而 `skipDelayDuration`
     * 只在同一个 Provider 内生效。要它成立，同一条工具栏上的按钮必须共用一个
     * Provider（`LogViewer` 的工具栏包一层，内部传 `:standalone="false"`）。
     */
    standalone?: boolean
  }>(),
  {
    content: '',
    side: 'bottom',
    sideOffset: 6,
    standalone: true,
  },
)
</script>

<template>
  <!--
    空内容时**不包 TooltipRoot**：否则 `TooltipTrigger` 会给触发器写一个
    `aria-describedby` 指向一个永远不渲染的元素（实测：content 为空时按钮上
    仍挂着 `aria-describedby="reka-tooltip-content-…"`），读屏会去念一个不存在的
    节点，而 `v-if` 只能让内容不渲染，管不住触发器。
  -->
  <slot v-if="!props.content" name="trigger" />
  <!--
    `standalone=false`：**不建 Provider**，用外面那个共享的。

    两种写法而不是一个动态组件：`TooltipProvider` 是有状态的（`isOpenDelayed`
    是个 ref），而一个 `v-if` 切换的 Provider 在 standalone 翻转时会重建上下文、
    丢掉「刚刚开过一个」的记忆。三条分支各自完整，切换只发生在调用方改 prop
    的时候。
  -->
  <TooltipRoot v-else-if="!props.standalone">
    <TooltipTrigger as-child>
      <slot name="trigger" />
    </TooltipTrigger>
    <TooltipPortal>
      <TooltipContent
        :side="props.side"
        :side-offset="props.sideOffset"
        :class="cn('tooltip-content', props.class)"
      >
        {{ props.content }}
      </TooltipContent>
    </TooltipPortal>
  </TooltipRoot>
  <TooltipProvider v-else :delay-duration="400" :skip-delay-duration="300">
    <TooltipRoot>
      <!--
        `as-child`：触发器就是调用方给的那个 <button>，不额外包一层。
        包一层会让工具栏的 flex 布局多出一个匿名盒子，而 `[&_svg]` 之类的
        选择器也会失效。
      -->
      <TooltipTrigger as-child>
        <slot name="trigger" />
      </TooltipTrigger>
      <TooltipPortal>
        <TooltipContent
          :side="props.side"
          :side-offset="props.sideOffset"
          :class="cn('tooltip-content', props.class)"
        >
          {{ props.content }}
        </TooltipContent>
      </TooltipPortal>
    </TooltipRoot>
  </TooltipProvider>
</template>
