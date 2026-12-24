<script setup lang="ts">
/**
 * 登录页的两条**动态光带**。
 *
 * 之前是两块 `glass-ribbon` —— 一个 44px 的胶囊形彩带，整条平移。它不好看，
 * 而且有两处结构性的毛病：
 *
 * 1. **它被网格切碎。** 背景的 `InteractiveGridPattern` 网格线压在彩带上，
 *    连续的一道光被切成一段段方块。那不是「光扫过网格」，那是「方块」。
 * 2. **它是静态贴图在滑动。** 形状永远不变，只有位置在动 —— 所以读作
 *    一条塑料管被推过屏幕。
 *
 * 现在换成**两条 SVG 路径 + 沿路径流动的高光**：
 *
 * - **形状本身在动。** 路径用 CSS 的 `d: path()` 做关键帧插值，光带是
 *   蜿蜒的、起伏的，不是直线。周期 18s / 26s。
 * - **光在路径上跑。** 一段白色高光用 `stroke-dasharray` + `stroke-dashoffset`
 *   沿着同一条路径流动，9s / 13s，速度不同所以永不同步。
 * - **网格不再切它。** 整层画在网格**上面**（`mix-blend-mode: screen`），
 *   光带与网格相加而不是被网格描边切断。
 * - **三层叠出体积**：粗辉光（blur 16）+ 主干（blur 7）+ 细芯（不模糊），
 *   叠起来读作一道有厚度的光，而不是一条线。
 *
 * **纯 CSS，没有 canvas、没有 JS 循环。** `d: path()` 的插值由合成器之外的
 * 主线程做，但这是登录页的背景 —— 一屏一个元素，没有列表几百行需要避让
 * （DESIGN.md「品牌层的循环」那条登记在案的例外）。
 *
 * 整层 pointer-events-none，永不拦截输入。reduced-motion 下全部静止 ——
 * 光带还在那儿，只是不再流动（DESIGN.md 承诺过这一条）。
 *
 * 品牌渐变（朱红 → 品红 → 紫 → 蓝）与标志同一套颜料；没有绿、没有琥珀 ——
 * 状态色只表达状态，不当地板装饰（Signal Rule）。
 */
</script>

<template>
  <div class="login-lightlines pointer-events-none absolute inset-0" aria-hidden="true">
    <svg
      class="login-lightlines__svg"
      viewBox="0 0 1200 700"
      preserveAspectRatio="xMidYMid slice"
      focusable="false"
    >
      <defs>
        <linearGradient id="ll-grad-one" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0%" stop-color="#e5482c" stop-opacity="0" />
          <stop offset="15%" stop-color="#e5482c" stop-opacity="0.85" />
          <stop offset="39%" stop-color="#e0407f" stop-opacity="1" />
          <stop offset="63%" stop-color="#9b4dff" stop-opacity="0.95" />
          <stop offset="85%" stop-color="#3a78ff" stop-opacity="0.85" />
          <stop offset="100%" stop-color="#3a78ff" stop-opacity="0" />
        </linearGradient>
        <linearGradient id="ll-grad-two" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0%" stop-color="#3a78ff" stop-opacity="0" />
          <stop offset="17%" stop-color="#3a78ff" stop-opacity="0.8" />
          <stop offset="43%" stop-color="#9b4dff" stop-opacity="0.9" />
          <stop offset="69%" stop-color="#e0407f" stop-opacity="0.85" />
          <stop offset="89%" stop-color="#e5482c" stop-opacity="0.65" />
          <stop offset="100%" stop-color="#e5482c" stop-opacity="0" />
        </linearGradient>
        <filter id="ll-blur-wide" x="-20%" y="-200%" width="140%" height="500%">
          <feGaussianBlur stdDeviation="17" />
        </filter>
        <filter id="ll-blur-tight" x="-20%" y="-200%" width="140%" height="500%">
          <feGaussianBlur stdDeviation="7" />
        </filter>
        <filter id="ll-blur-spark" x="-60%" y="-400%" width="220%" height="900%">
          <feGaussianBlur stdDeviation="5" />
        </filter>
      </defs>

      <!--
        第一条：朱红 → 品红 → 紫 → 蓝，屏幕偏上
      -->
      <g class="login-lightlines__one">
        <path
          class="login-lightlines__halo"
          d="M -200 320 C 120 200, 340 430, 660 270 S 1120 160, 1400 300"
          stroke="url(#ll-grad-one)"
          stroke-width="26"
          filter="url(#ll-blur-wide)"
        />
        <path
          class="login-lightlines__core"
          d="M -200 320 C 120 200, 340 430, 660 270 S 1120 160, 1400 300"
          stroke="url(#ll-grad-one)"
          stroke-width="7"
          filter="url(#ll-blur-tight)"
        />
        <path
          class="login-lightlines__core"
          d="M -200 320 C 120 200, 340 430, 660 270 S 1120 160, 1400 300"
          stroke="url(#ll-grad-one)"
          stroke-width="1.8"
        />
        <path
          class="login-lightlines__spark"
          d="M -200 320 C 120 200, 340 430, 660 270 S 1120 160, 1400 300"
          stroke="#f4ecff"
          stroke-width="3"
          filter="url(#ll-blur-spark)"
        />
      </g>

      <!-- 第二条：反向配色，屏幕偏下；与第一条交叉 -->
      <g class="login-lightlines__two">
        <path
          class="login-lightlines__halo"
          d="M -200 480 C 180 560, 420 380, 760 470 S 1180 560, 1400 430"
          stroke="url(#ll-grad-two)"
          stroke-width="19"
          filter="url(#ll-blur-wide)"
        />
        <path
          class="login-lightlines__core"
          d="M -200 480 C 180 560, 420 380, 760 470 S 1180 560, 1400 430"
          stroke="url(#ll-grad-two)"
          stroke-width="5"
          filter="url(#ll-blur-tight)"
        />
        <path
          class="login-lightlines__core"
          d="M -200 480 C 180 560, 420 380, 760 470 S 1180 560, 1400 430"
          stroke="url(#ll-grad-two)"
          stroke-width="1.3"
        />
        <path
          class="login-lightlines__spark login-lightlines__spark--slow"
          d="M -200 480 C 180 560, 420 380, 760 470 S 1180 560, 1400 430"
          stroke="#f4ecff"
          stroke-width="2.4"
          filter="url(#ll-blur-spark)"
        />
      </g>
    </svg>
  </div>
</template>
