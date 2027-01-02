/**
 * 分布条（minimap）的**指针 / 键盘交互** —— 点击跳转、拖拽、方向键滚动。
 *
 * 从 `LogViewer.vue` 里抽出来。它自己不做容器查询，所有几何都由调用方给
 * （见 `SeverityStripGeometry`），所以这块能单独测。
 *
 * ## 三条不能丢的保护
 *
 * 1. **滞回阈值（6px）**：分布条 24px 宽，在 390px 的手机上紧贴屏幕右缘。
 *    `pointerdown` 之后不判位移的话，手指落在条上就把上万行的滚动位置瞬移
 *    到落点 —— 而读者可能只是把拇指停在那里。越过阈值之后每一步仍然 1:1
 *    跟手，所以这不是延迟。
 * 2. **多指保护**：拖拽中再落一根手指（或非主指针）不重置基线。整条链路
 *    按 `pointerId` 认主，不是按 `isPrimary`（后者只在 down 事件上出现）。
 * 3. **只认真正的 `pointerup`**：`pointercancel` / `lostpointercapture` 是
 *    系统把指针抢走了（iOS 三指滑动、下拉通知中心）—— 那时读者没有「点
 *    一下」这个意图，跳过去等于替他做了一次他没要的长距离瞬移。
 */

/** 拖拽的滞回阈值（像素）。 */
export const STRIP_DRAG_THRESHOLD = 6

export interface SeverityStripGeometry {
  /** 当前滚动位置（px）。 */
  scrollTop(): number
  /** 视口高度（px）。 */
  viewportHeight(): number
  /** 内容总高（px）。 */
  totalHeight(): number
  /** 把滚动位置放到 `top`（px）。 */
  scrollTo(top: number): void
}

export interface SeverityStripInteraction {
  /** 读者正在拖这条分布条吗（模板要给它一个 pressed 样式）。 */
  readonly dragging: boolean
  onPointerDown(e: PointerEvent): void
  onPointerMove(e: PointerEvent): void
  onPointerUp(e: PointerEvent): void
  /** 方向键 / PageUp / Home / End 在条上。 */
  onKey(e: KeyboardEvent): void
  /** 条消失时清掉拖拽状态（否则标志位会永远卡在 true）。 */
  clear(): void
}

/** 指针对应内容里多高。 */
function fractionOf(e: { clientY: number }, strip: HTMLElement): number {
  const r = strip.getBoundingClientRect()
  if (r.height <= 0) return 0
  return Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))
}

export function createSeverityStripInteraction(
  geo: SeverityStripGeometry,
  onDraggingChange?: (dragging: boolean) => void,
): SeverityStripInteraction {
  let downY: number | null = null
  let moved = false
  /** 越过阈值那一刻的 scrollTop —— 增量拖拽的基准。 */
  let dragStartTop = 0
  /** 当前拖拽的指针。第二根手指的 move 不驱动拖拽。 */
  let pointerId: number | null = null
  let dragging = false

  function setDragging(v: boolean): void {
    if (dragging === v) return
    dragging = v
    onDraggingChange?.(v)
  }

  /**
   * 把滚动位置放到「手指所在的位置」—— **点击**时用。
   *
   * 必须是瞬时的：跨几千像素的平滑滚动既慢又自相矛盾（onScroll 每帧取一次
   * 锚点，落定会把读者拽回去，动画永远到不了）。外加上一小段「让目标居中」
   * 的偏移，点击那一行不会贴着视口顶边。
   */
  function jumpTo(e: PointerEvent): void {
    const total = geo.totalHeight()
    if (total <= 0) return
    const vh = geo.viewportHeight()
    const target = fractionOf(e, e.currentTarget as HTMLElement) * total - vh / 2
    geo.scrollTo(Math.max(0, Math.min(total - vh, target)))
  }

  /**
   * 把滚动位置放到「手指相对按下点的位移」对应的位置 —— **拖拽**时用。
   *
   * **增量，不是绝对位置。** 绝对位置在手指拖出条之外时就卡住了 —— 条只有
   * 24px 宽，手指往上滑 100px 之后它不再有任何反应，而读者想的是「我还在
   * 往上推」。
   */
  function dragTo(e: PointerEvent): void {
    if (downY === null) return
    const total = geo.totalHeight()
    if (total <= 0) return
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect()
    if (r.height <= 0) return
    // 条上 1px 对应内容里多少像素 —— 用拖拽起点的 scrollTop 推算，不读当前
    // scrollTop（否则每一帧都在累加自己的位移）。
    const pxPerStripPx = total / r.height
    const target = dragStartTop + (e.clientY - downY) * pxPerStripPx
    const vh = geo.viewportHeight()
    geo.scrollTo(Math.max(0, Math.min(total - vh, target)))
  }

  return {
    get dragging() { return dragging },

    onPointerDown(e: PointerEvent): void {
      // 拖拽中（或非主指针）再落指不重置基线 —— 见模块文档第 2 条。
      if (dragging || !e.isPrimary) return
      setDragging(true)
      pointerId = e.pointerId
      downY = e.clientY
      moved = false
      dragStartTop = geo.scrollTop()
      ;(e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId)
      // 不在这里跳：先看读者是要点一下还是拖（见 STRIP_DRAG_THRESHOLD）。
    },

    onPointerMove(e: PointerEvent): void {
      if (!dragging || downY === null) return
      if (pointerId !== null && e.pointerId !== pointerId) return
      if (!moved) {
        if (Math.abs(e.clientY - downY) < STRIP_DRAG_THRESHOLD) return
        moved = true
        // 越过阈值的那一刻对齐到手指下 —— 之后才是增量拖拽。
        jumpTo(e)
        downY = e.clientY
        dragStartTop = geo.scrollTop()
        return
      }
      dragTo(e)
    },

    onPointerUp(e: PointerEvent): void {
      const isRealUp = e.type === 'pointerup'
      const wasDragging = dragging
      const wasMoved = moved
      // 第二根手指抬起不结束拖拽（主指针还按着）。
      if (wasDragging && pointerId !== null && e.pointerId !== pointerId) return
      setDragging(false)
      pointerId = null
      downY = null
      moved = false
      // 没越过阈值就松手 = 点击：跳到手指落点。
      if (isRealUp && wasDragging && !wasMoved) jumpTo(e)
    },

    onKey(e: KeyboardEvent): void {
      const total = geo.totalHeight()
      const vh = geo.viewportHeight()
      const top = geo.scrollTop()
      let next: number | null = null
      if (e.key === 'ArrowDown') next = top + vh * 0.25
      else if (e.key === 'ArrowUp') next = top - vh * 0.25
      else if (e.key === 'PageDown') next = top + vh
      else if (e.key === 'PageUp') next = top - vh
      else if (e.key === 'Home') next = 0
      else if (e.key === 'End') next = total
      if (next === null) return
      e.preventDefault()
      geo.scrollTo(Math.max(0, Math.min(total - vh, next)))
    },

    clear(): void {
      setDragging(false)
      pointerId = null
      downY = null
      moved = false
    },
  }
}
