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
