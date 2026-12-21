/**
 * 标志的那一个手势：**控制台扫一遍，然后点名**。
 *
 * 标志本身是两个东西：环（控制台/集群）与方块（那个显眼的东西）。平时它
 * 是静的 —— 每天看八小时的东西不该自己动。
 *
 * 悬停时它做三件事：
 *
 *   1. 环暗下去（让下面那道光读得出来）。
 *   2. 一道光沿环带的中线跑完一整圈，从缺口的上唇回到下唇 —— 扫过了整个
 *      控制台。
 *   3. 扫回来的时候，方块弹一下 —— 控制台点名了。
 *
 * 一次，**不循环**：离开即复位（DESIGN.md 的「不做常驻循环动效」）。
 *
 * ## 数字从哪来
 *
 * 这个模块里的常数是 `scripts/gen-brand-assets.py` 那套 256 单位构造的镜像。
 * 镜像会漂 —— 所以 `src/__tests__/logoMotion.spec.ts` 读生成器源码照着算一遍
 * （与 `brandMark.spec.ts` 同一个形状），生成器改了测试就红。
 */

/** 生成器里的那套 256 单位构造（镜像，改这里之前先看生成器）。 */
export const MARK = {
  /** viewBox 边长 */
  vb: 256,
  /** 环的外半径 */
  ringR: 112,
  /** 环的带宽 */
  ringW: 40,
  /** 缺口所在的竖切面（圆心右侧 48 单位） */
  cutX: 176,
  /** 方块的边长 */
  cell: 64,
} as const

/** 圆心。 */
export const MARK_CENTER = MARK.vb / 2

/**
 * 环带的中线半径 —— 扫描线跑在这里。
 *
 * 环是一条 40 单位宽的带（外半径 112 到内半径 72）。中线是 92：光于是**在
 * 带子里**跑，不骑到外沿上、也不掉进内圈的空白里。
 */
export const SCAN_R = MARK.ringR - MARK.ringW / 2

/** 扫描线那一道的长度：占整条弧的比例。 */
export const SCAN_DASH = 0.13

/**
 * 虚线的空隙。
 *
 * 取 1（而不是 `1 - SCAN_DASH`）是有意的：空隙比整条路径还长，于是光**跑出
 * 路径末端**而不是绕回起点。绕回起点会在最后一帧跳一下 —— 那一下在 26px 上
 * 看不出来，但它是错的。
 */
export const SCAN_SPACING = 1

/** 扫描跑完一整条弧要多久（毫秒）。 */
export const SCAN_MS = 900

/** 环变暗要多久（毫秒）。 */
export const RING_DIM_MS = 200

/** 扫描时环的亮度（平时的 1 是满色）。 */
export const RING_DIM = 0.55

/** 方块弹起的时刻 —— 扫描线正好回到缺口。 */
export const CELL_POP_DELAY_MS = 640

/** 方块弹起这一下要多久（毫秒）。 */
export const CELL_POP_MS = 260

/** 方块弹到多大。 */
export const CELL_POP_SCALE = 1.26

/**
 * 扫描线的渐变画在哪一段 y 上。
 *
 * 环的包围盒正好是从 `MARK_CENTER ± RING_R`（16 → 240）。环自己的渐变是
 * `objectBoundingBox` 的、竖直的，所以环上任意一点 y 的颜色 = t = (y-16)/224。
 *
 * 扫描线自己的渐变用 `userSpaceOnUse` 画在**同一段 y** 上，于是扫描线上的
 * 颜色与它底下那一段环**逐点相同** —— 那道光不是「另一条彩色的线」，它就是
 * 环自己被照亮的那一段。
 *
 * （环自己的渐变不能改成 `userSpaceOnUse`：品牌资产里的标志是画在一个缩放
 * 过的 `<g>` 里的，用户空间渐变会按组的坐标量，四段色标就落到错的位置。
 * 那套构造是 `scripts/gen-brand-assets.py` 的地基，动不得。）
 */
export const SWEEP_Y0 = MARK_CENTER - MARK.ringR
export const SWEEP_Y1 = MARK_CENTER + MARK.ringR

/**
 * 与生成器 `n()` 同一个格式化：最多两位小数、不留尾零。
 *
 * 同样的坐标、同样的写法 —— 扫描线的端点因此与环的端点对得上，而不是
 * 「差不多」。
 */
function n(v: number): string {
  const s = v.toFixed(2).replace(/0+$/, '').replace(/\.$/, '')
  return s === '-0' ? '0' : s
}

/**
 * 扫描线的那条弧：环带中线上的 270° 弧，两端落在同一道竖切面上。
 *
 * 与环的外弧同一条切面（x = CUT_X），方向也同（sweep=0，从缺口的**上唇**
 * 出发，绕左侧一整圈，从下唇回来）—— 于是那道光扫过的是控制台的整圈，
 * 终点就在缺口上。
 */
export function scanArcPath(): string {
  const d = MARK.cutX - MARK_CENTER
  const y = Math.sqrt(SCAN_R * SCAN_R - d * d)
  return (
    `M${n(MARK.cutX)} ${n(MARK_CENTER - y)} ` +
    `A${n(SCAN_R)} ${n(SCAN_R)} 0 1 0 ${n(MARK.cutX)} ${n(MARK_CENTER + y)}`
  )
}
