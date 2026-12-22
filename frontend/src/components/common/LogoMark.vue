<script setup lang="ts">
import { computed, ref, useId } from 'vue'
import { motion, useReducedMotion } from 'motion-v'
import { useMediaQuery } from '@vueuse/core'
import {
  CELL_POP_DELAY_MS,
  CELL_POP_MS,
  CELL_POP_SCALE,
  MARK,
  MARK_CENTER,
  RING_DIM,
  RING_DIM_MS,
  SCAN_DASH,
  SCAN_MS,
  SCAN_SPACING,
  SWEEP_Y0,
  SWEEP_Y1,
  scanArcPath,
} from '@/lib/logoMotion'

/**
 * 标志 —— 平时是静的，悬停时扫一遍。
 *
 * 悬停时它做三件事：环暗下去 → 一道光沿环带中线跑完一整圈 → 回到缺口时
 * 方块弹一下。控制台扫了一遍，然后点了名。
 *
 * 一次，**不循环**：离开即复位（DESIGN.md 的「不做常驻循环动效」）。
 *
 * ## 三样东西，三种做法
 *
 * | 部件 | 做法 | 为什么 |
 * |---|---|---|
 * | 环变暗 | **CSS 过渡**（`opacity`） | `opacity` 在 motion 里走 WAAPI 加速路径，而 happy-dom 的 WAAPI 垫片在动画**结束**时会抛（`tracks` undefined）—— 那会让每个挂了这个组件的测试都红。见下面的「为什么环变暗不走 motion」。 |
 * | 扫描线 | motion 的 `pathLength` / `pathOffset` | 弧长是运行时才知道的数（`getTotalLength()`），motion-dom 的 SVG 归一化把它变成 0–1 的比例：它把路径的 `pathLength` 属性写成 1，浏览器自己算弧长。 |
 * | 方块弹起 | motion 的 `scale` | transform-only，不触发重排、不抖周围的字（DESIGN.md 的 Transform-Only Rule）。 |
 *
 * ## 为什么环变暗不走 motion
 *
 * `opacity` 在 motion-dom 的 `acceleratedValues` 里（与 `transform` /
 * `clipPath` / `filter` 并列），于是它走 WAAPI 加速路径。happy-dom 21 的
 * WAAPI 垫片在动画结束（`onfinish`）时，`onNativeFinish` 读一个已经清空
 * 的 `native.tracks` —— 于是抛 `TypeError: Cannot read properties of
 * undefined (reading 'tracks')`。
 *
 * 这不是这个组件的错：任何走 WAAPI 加速路径的 motion 动画在 happy-dom
 * 下都会这样（实测 `motion.div` 的 `opacity` 也一样崩，而 `scale` 与
 * `pathLength` 不崩 —— 它们不在加速集里）。
 *
 * 但它会**落到这个仓库的头上**：顶栏与登录页都挂着这个组件，于是每个渲染
 * 顶栏的测试都会多一条 unhandled error。环变暗是一个 200ms 的颜色变化，
 * CSS 过渡做同一件事、且不经过 WAAPI —— 所以它走 CSS。
 *
 * （`scale` 与 `pathLength` 不在加速集里，所以扫描线与方块仍然走 motion：
 * 那里需要的是弧长归一化与关键帧数组，CSS 做不了。）
 *
 * ## 静止时它是什么
 *
 * 静止时**只有环与方块**，扫描线根本不在 DOM 里。挂一个 `opacity: 0` 的
 * 元素在那儿等着，等于每天在顶栏放一条看不见的路径 —— 而顶栏是全站每一
 * 次滚动都会经过的地方。
 */
const props = withDefaults(
  defineProps<{
    size?: number | string
    /**
     * 关掉悬停动效（有一处入口只需要一枚静止的标志）。
     */
    still?: boolean
  }>(),
  { size: 24, still: false },
)

/**
 * 渐变的 id 必须每处唯一。
 *
 * SVG 渐变靠 id 寻址，两个 `LogoMark` 撞了 id，第二个的 `url(#…)` 就会解析
 * 到第一个的渐变。今天顶栏和登录卡不会同时在场（`/login` 是绕过
 * `AppLayout` 的裸路由），所以现在撞不上 —— 但组件不该靠这个巧合活着：
 * `useId`（Vue 3.5）给每个实例自己的 id，跨渲染稳定。
 */
const gid = `cmark-${useId()}`
const scanGid = `cmark-scan-${useId()}`

const reduceMotion = useReducedMotion()

/**
 * 只有真正的精细指针才有 hover。
 *
 * 触屏在点按时会留下一个粘住的 `:hover`，于是触屏用户点一下标志，标志就
 * 自己扫了一遍然后停在那儿 —— 而他没要求任何东西。与 `useLiftMotion` 同一
 * 个理由。
 */
const finePointer = useMediaQuery('(hover: hover) and (pointer: fine)')

const canAnimate = computed(
  () => !props.still && finePointer.value && !reduceMotion.value,
)

/**
 * 扫描是否在跑。
 *
 * 它是**状态**而不是一个 CSS 类：扫描线要能被挂上去（`v-if`），也要能在
 * 扫完之后被摘下来 —— 顶栏每滚动一次就重新挂一次，等于动画重播。
 *
 * 摘下来的时机是「扫完」而不是「鼠标离开」：光跑完一圈就消失，环自己暗
 * 回去。读者悬停着不动，看到的是一次扫描，而不是一段停在半路的动画。
 */
const scanning = ref(false)

function startScan(): void {
  if (!canAnimate.value) return
  scanning.value = true
}

function stopScan(): void {
  scanning.value = false
}

/** 扫描线的那条弧（中线上的 270° 弧）。 */
const arc = scanArcPath()
</script>

<template>
  <!--
    品牌标志 —— Culprit。一个 C 形的环，缺口里坐着一方朱红的方块：控制台，
    以及它里面那个显眼的东西。

    环戴品牌渐变 —— 朱红在上，一路走到品红、紫、蓝 —— 方块是渐变起点的
    那个朱红。下面的路径是 `scripts/gen-brand-assets.py` 里的 `ring_path()`
    逐字照抄，所以应用里的标志与 README 头图里的那个不可能长歪：同一套几
    何，同一套颜料。

    渐变画在形状自己的包围盒（`objectBoundingBox`）上，不是 256 单位的
    viewBox 上 —— 路径在一个缩放过的 `<g>` 里，用户空间渐变会按组的坐标量，
    四段色标就落到错的位置。
  -->
  <svg
    xmlns="http://www.w3.org/2000/svg"
    viewBox="0 0 256 256"
    aria-hidden="true"
    focusable="false"
    :width="size"
    :height="size"
    class="logo-mark"
    @pointerenter="startScan"
    @pointerleave="stopScan"
  >
    <defs>
      <linearGradient :id="gid" x1="0.5" y1="0" x2="0.5" y2="1">
        <stop offset="0" stop-color="#E5482C" />
        <stop offset="0.3333" stop-color="#E0407F" />
        <stop offset="0.6667" stop-color="#9B4DFF" />
        <stop offset="1" stop-color="#3A78FF" />
      </linearGradient>

      <!--
        扫描线自己的渐变：`userSpaceOnUse`，画在**与环同一段 y** 上。

        环的包围盒正好是 `MARK_CENTER ± RING_R`，而它的渐变是竖直的
        `objectBoundingBox` —— 于是环上任意一点 y 的颜色是确定的：t = (y -
        SWEEP_Y0) / (SWEEP_Y1 - SWEEP_Y0)。

        扫描线用同一段 y、同一套色标，于是那道光与它底下那一段环**逐点同
        色**。它不是「另一条彩色的线压在环上」，它就是环自己被照亮的那一段
        —— 这是这道光读起来像光、而不像贴纸的原因。

        环自己的渐变**不能**改成 `userSpaceOnUse`：品牌资产里的标志画在一
        个缩放过的 `<g>` 里，用户空间渐变会按组的坐标量，四段色标就落到错的
        位置。那套构造是 `scripts/gen-brand-assets.py` 的地基，动不得。
      -->
      <linearGradient
        :id="scanGid"
        gradientUnits="userSpaceOnUse"
        :x1="MARK_CENTER"
        :y1="SWEEP_Y0"
        :x2="MARK_CENTER"
        :y2="SWEEP_Y1"
      >
        <stop offset="0" stop-color="#E5482C" />
        <stop offset="0.3333" stop-color="#E0407F" />
        <stop offset="0.6667" stop-color="#9B4DFF" />
        <stop offset="1" stop-color="#3A78FF" />
      </linearGradient>
    </defs>

    <!--
      环。扫描时它暗下去，让下面那道光读得出来。

      暗到 0.55：再暗那道光就自己浮起来了（它比环亮），不暗就看不出「扫
      过」。

      过渡走 CSS（`transition-[opacity]`），不走 motion —— 理由见上面那段
      「为什么环变暗不走 motion」。
    -->
    <path
      :fill="`url(#${gid})`"
      d="M176 26.81 A112 112 0 1 0 176 229.19 L176 181.67 A72 72 0 1 1 176 74.33 Z"
      class="logo-mark__ring"
      :class="{ 'logo-mark__ring--dim': scanning }"
      :style="{ '--ring-dim': RING_DIM, '--ring-dim-ms': `${RING_DIM_MS}ms` }"
    />

    <!--
      扫描线。

      只有悬停时才在 DOM 里（`scanning`），而且只在**精细指针 + 未要求
      reduced-motion** 时才可能进去（`canAnimate`）。触屏上它连 DOM 都不
      进 —— 触屏的点按会留下一个粘住的 `:hover`，标志会自己扫一遍然后停住，
      而读者没要求过任何东西。

      路径是环带**中线**上的弧（RING_R - RING_W/2 = 92），于是光跑在带子
      里面，不骑到外沿、也不掉进内圈的空白。

      `pathLength` / `pathSpacing` / `pathOffset` 是 motion-dom 的 SVG 归一
      化：它把路径的 `pathLength` 属性写成 1，于是这三个值都是 0–1 的归一化
      数，弧长由浏览器自己算 —— 不需要 `getTotalLength()`。

      空隙取 1（不是 `1 - SCAN_DASH`）：空隙比整条路径还长，于是光**跑出路
      径末端**而不是绕回起点。绕回起点会在最后一帧跳一下。
    -->
    <motion.path
      v-if="scanning"
      :d="arc"
      fill="none"
      :stroke="`url(#${scanGid})`"
      stroke-linecap="round"
      :stroke-width="MARK.ringW / 2"
      :initial="{ pathLength: 0, pathSpacing: SCAN_SPACING, pathOffset: 0 }"
      :animate="{ pathLength: SCAN_DASH, pathSpacing: SCAN_SPACING, pathOffset: 1 }"
      :transition="{ duration: SCAN_MS / 1000, ease: [0.16, 1, 0.3, 1] }"
      :on-animation-complete="() => { scanning = false }"
    />

    <!--
      方块 —— 那个显眼的东西。

      扫描线回到缺口时它弹一下（`scale`），然后落回原位。transform-only：
      不触发重排，不抖周围的字。

      静止时它是 `motion.rect` 而不是普通 `<rect>`：静止状态下 motion 的
      transform 与普通元素等价，而用同一个组件可以让「弹起」与「静止」共用
      一份几何，不会出现两个地方各自写一遍坐标。
    -->
    <motion.rect
      x="176"
      y="96"
      width="64"
      height="64"
      fill="#E5482C"
      tabindex="-1"
      focusable="false"
      :animate="{ scale: scanning ? [1, CELL_POP_SCALE, 1] : 1 }"
      :transition="{
        duration: CELL_POP_MS / 1000,
        delay: scanning ? CELL_POP_DELAY_MS / 1000 : 0,
        ease: [0.16, 1, 0.3, 1],
      }"
    />
  </svg>
</template>

<style scoped>
/**
 * 标志的盒子不裁剪内容。
 *
 * 扫描线画在环带的中线上，本来就在环里面，不需要溢出 —— 但方块弹起时
 * `scale` 会让它长出原来的 64×64，而它就坐在缺口上：缺口那一侧已经贴着
 * 环的外沿了。不裁剪就是让弹起的那一下不被切掉。
 */
.logo-mark {
  overflow: visible;
}

/**
 * 环变暗走 CSS 过渡。
 *
 * `opacity` 在 motion 里走 WAAPI 加速路径，而 happy-dom 的 WAAPI 垫片在
 * 动画结束时会抛 —— 那会让每个渲染顶栏的测试都多一条 unhandled error。
 * 环变暗是一个 200ms 的颜色变化，CSS 过渡做同一件事、且不经过 WAAPI。
 *
 * 时长与目标值由组件经 CSS 变量传进来（`--ring-dim-ms` / `--ring-dim`），
 * 于是「这套标志的手感」只有 `lib/logoMotion.ts` 一个地方说了算。
 */
.logo-mark__ring {
  opacity: 1;
  transition: opacity var(--ring-dim-ms, 200ms) var(--ease, cubic-bezier(0.16, 1, 0.3, 1));
}

.logo-mark__ring--dim {
  opacity: var(--ring-dim, 0.55);
}

/**
 * reduced-motion 下不做任何过渡。
 *
 * 环暗下去是**颜色**变化，而 DESIGN.md 的 Reduced-Motion Rule 保留颜色与
 * 透明度过渡（只砍位移/缩放/变形）—— 所以这条过渡本身是合规的，不必关。
 * 而扫描线与方块根本不会挂载（`canAnimate`），因为它们动的是几何。
 */
</style>
