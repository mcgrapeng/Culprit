import type { GlassOptics } from '@thegw/liquidglass-vue'

/**
 * Liquid glass tuning for Culprit cards.
 *
 * Stronger bevel refraction and dispersion than the library default so moving
 * colour ribbons visibly bend at the rim; the tint stays translucent enough for
 * the backdrop to read through while text keeps its foreground tokens.
 */
export const culpritGlassOptics: GlassOptics = {
  bendMode: 'bezel',
  bendDepth: 0.4,
  refraction: 2.4,
  dispersion: 0.5,
  saturation: 1.65,
  rimShine: 0.92,
  rim: 1.12,
  inner: 0.7,
  mirror: 1.35,
  borderAlpha: 0.55,
  cursorLight: true,
}

/**
 * 登录卡的玻璃。
 *
 * 它和仪表盘那张卡（`culpritGlassOptics`）是两种用途：那张卡背后是数据区，
 * 这张卡上面全是字。所以这里的折射、色散、镜面都收小一档 —— 强色散会把
 * 背后彩带的颜色掰进卡面，字就落在不均匀的底色上；而 rimShine / mirror 拉满
 * 时，卡片上缘会浮出一层被提亮的雾，字落在上面读不清。
 *
 * 保留 bevel 与一点点折射，是因为卡片边缘仍要看出是玻璃，而不是一块实色板。
 */
export const loginGlassOptics: GlassOptics = {
  bendMode: 'bezel',
  bendDepth: 0.16,
  refraction: 1.15,
  dispersion: 0.16,
  saturation: 1.12,
  rimShine: 0.5,
  rim: 1,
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
