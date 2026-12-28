import type { GlassOptics } from '@thegw/liquidglass-vue'

/**
 * 登录卡的玻璃。
 *
 * 这张卡上面全是字，所以折射、色散、镜面都收小一档 —— 强色散会把背后彩带的
 * 颜色掰进卡面，字就落在不均匀的底色上；而 rimShine / mirror 拉满时，卡片上缘
 * 会浮出一层被提亮的雾，字落在上面读不清。
 *
 * 保留 bevel 与一点点折射，是因为卡片边缘仍要看出是玻璃，而不是一块实色板。
 *
 * （同文件原来还有一个 `culpritGlassOptics`，注释说它是「仪表盘那张卡」用的。
 * 仪表盘后来改成了显式实心底 —— `DashboardView.spec.ts` 断言首屏**没有**
 * `.glass-card` —— 于是那个导出一个引用都没有了，删掉。）
 */
export const loginGlassOptics: GlassOptics = {
  bendMode: 'bezel',
  bendDepth: 0.16,
  refraction: 1.15,
  dispersion: 0.16,
  saturation: 1.12,
  rimShine: 0.5,
  rim: 1,
  // 库把 1 个「设计单位」定成玻璃高度的 1/120：这张卡从旧版的 680×374
  // 变成 440×742 之后，单位从 3.1px 涨到 6.2px，轮廓灯（rim）那条线的
  // 宽度（1 单位）也跟着翻倍 —— 卡边上糊出一条 10px 宽的亮带。收窄到
  // 0.5 单位，线宽回到旧版那根 3px 细边。
  rimWidth: 0.5,
  inner: 0.5,
  mirror: 0.4,
  // 顶面的反光（reflection）与热斑（caustic）在满值时会把卡片上缘提亮一层雾
  // —— 字就坐在那层雾上。收小，只留一点玻璃的弧面感。
  fresnel: 0.6,
  reflection: 0.35,
  caustic: 0.4,
  borderAlpha: 0.4,
  cursorLight: true,
}
