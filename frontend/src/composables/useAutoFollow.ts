import { onUnmounted, ref, watch, type Ref } from 'vue'

/**
 * 跟随尾部 —— 答案流式长出来时，视线跟着走。
 *
 * ## 为什么这个面板原来不会跟随
 *
 * AI 面板的答案是一段**几十秒里不断变长**的文本。面板原来完全没有滚动跟
 * 随逻辑，于是 `scrollTop` 一动不动：模型写出来的新段落全都堆在折线以下，
 * 读者盯着屏幕上一个字不动的「正在分析…」，直到流结束才发现下面已经有一整
 * 篇答案 —— 他必须手动一路拖到底。
 *
 * 而答案往往比面板高好几倍：**不滚到底就等于没读**。这不是「体验不好」，
 * 是这个面板的主功能（读一份分析）在默认状态下拿不到结果。
 *
 * 日志面板早就有同一套东西（`LogViewer` 的 auto-follow）。但那里的读者本来
 * 就住在日志尾部，而这里的读者**不看日志** —— 他盯着的是答案，答案在下面
 * 长出来。所以同一套模型在这里更必要，不是更可选。
 *
 * ## 与日志面板的差别
 *
 * 日志面板的尾部是**新日志到达**（外部事件），这里的尾部是**模型写入**
 * （同一段流的增量）。于是这里不需要「未读计数」那套缓冲逻辑 —— 内容是同
 * 一段流的增量，不是另一批数据；断流时尾部不动，跳转按钮也就没有意义。
 *
 * 所以这里只有两态：
 *   - **跟随**：读者在底部（或离底部很近），内容变长时把他带到底。
 *   - **断开**：读者自己往上滚了 —— 内容继续长，但不再抢他的位置。
 *
 * ## 断开的判据是「位置变小了」，不是「离底部多远」
 *
 * **这一条是这个 composable 里最容易写错的地方。**
 *
 * 内容长高时浏览器会把 `scrollTop` **留在原处**，于是「离底部的距离」会自
 * 己变大 —— 那是内容在长，不是读者在读历史。用距离判据，内容一长就把跟
 * 随断开，于是「跟随」这个状态活不过第一段，缺陷原样保留。
 *
 * 所以判据是**位置的变化方向**：
 *   - 位置**变小** → 读者往上滚了（唯一能变小的事）。
 *   - 位置**变大或不变** → 不是读者往上滚：要么是我们自己写的跟随，要么
 *     是浏览器在内容上方变高时做的锚点调整。
 *
 * 往上滚多少才真的断开：越过一条阈值（`BREAK_PX`）。读者从底部往上拖一
 * 小段（还在同一段话里）不该立刻断开。
 *
 * ## 自己写的 scrollTop 会不会被当成「读者动了」
 *
 * 不会 —— 跟随写的目标永远在**更下面**（尾部在下移），所以它让位置**变
 * 大**。而「位置变小」才是读者动的信号。方向本身就是回声的过滤器，不需要
 * 额外记住「我写到了哪里」。
 */
export interface AutoFollowOptions {
  /** 跟着内容走的滚动容器。 */
  scroller: Ref<HTMLElement | null>
  /**
   * 内容本身（答案文本），不是「长度变了」。
   *
   * 传内容而不是长度：长度变了但净高度没变（换了行）的情况也要重新贴底。
   */
  content: Ref<unknown>
  /**
   * 内容是不是「正在长出来的那一份」。
   *
   * 只有它配把读者带到底 —— 面板还回上一条答案时（`restored`）不跟：那
   * 条答案不是读者此刻在等的东西，一打开就跳到它的末尾，那行「这是上一
   * 次提问的答案」反而被顶到屏幕外去了。
   */
  live: Ref<boolean>
}

export interface AutoFollow {
  /** 读者是否还跟着尾部。 */
  following: Ref<boolean>
  /** 滚动容器上的 scroll 处理器。 */
  onScroll: () => void
  /** 读者主动回到尾部（点「跳到最新」）。 */
  jumpToBottom: () => void
  /** 新的一次回答开始 —— 跟随重新从头算。 */
  reset: () => void
}

/**
 * 读者往上滚多远才断开跟随。
 *
 * 小于它时跟随还在：读者可能只是在同一段话里往上翻。被拽回底部几十像素
 * 是可以忍的，被拽回一整屏不行。
 */
const BREAK_PX = 32

export function useAutoFollow(opts: AutoFollowOptions): AutoFollow {
  const { scroller, content, live } = opts

  /** 读者还跟着尾部吗。 */
  const following = ref(true)
  /** 上一次见到的位置 —— 判断「变小了」的基准。 */
  let lastTop = 0
  /** 排队的跟随（每帧最多一次）。 */
  let frame = 0

  function distanceFromBottom(el: HTMLElement): number {
    return el.scrollHeight - el.clientHeight - el.scrollTop
  }

  /**
   * 把读者带到底。
   *
   * `behavior: 'instant'`：跟随必须是**瞬时**的 —— 平滑滚动会让内容在几百
   * 毫秒里持续往上飘，而流式答案每帧都在长，两段动画叠在一起是抖的。
   *
   * 写完就把基准更新成新位置：浏览器发来的 scroll 事件未必跟上（测试环
   * 境里就没有），而基准若停在旧位置，读者稍后往上滚的那一下就会被算成
   * 「往下滚」—— 于是跟随断不开。
   */
  function jumpToBottom(): void {
    const el = scroller.value
    if (!el) return
    const next = Math.max(0, el.scrollHeight - el.clientHeight)
    if (Math.abs(next - el.scrollTop) > 1) {
      el.scrollTo({ top: next, behavior: 'instant' as ScrollBehavior })
    }
    lastTop = next
  }

  /**
   * 读者自己滚了。
   *
   * 位置**变小**才是读者往上滚 —— 位置变大是我们自己写的跟随（或浏览器
   * 的锚点调整）。回到尾部附近 → 重新接上；往上滚出缓冲区 → 断开。
   */
  function onScroll(): void {
    const el = scroller.value
    if (!el) return
    const top = el.scrollTop
    // 位置**变小** = 读者往上滚了。这是唯一能变小的方向。
    const movedUp = top < lastTop - 1
    lastTop = top

    if (distanceFromBottom(el) <= 1) {
      // 读者在底部：跟随接上（哪怕他刚刚是往上滚回来的）。
      following.value = true
      return
    }
    // 只有「往上滚」才可能断开跟随。
    if (movedUp && distanceFromBottom(el) > BREAK_PX) following.value = false
  }

  /**
   * 内容变高时贴底。
   *
   * 只有**还跟着**的时候才动 —— 读者自己滚走了就把位置留给他。
   */
  function sync(): void {
    const el = scroller.value
    if (!el) return
    if (!following.value) return
    jumpToBottom()
  }

  /**
   * 每一帧最多跟一次。
   *
   * 答案每帧都在长，而每帧都写一次 `scrollTop` 会与浏览器的滚动事件互相
   * 咬（我们自己写的 scrollTop → scroll 事件 → 又一次判断）。合批之后
   * 一帧只有一次写入。
   */
  function scheduleSync(): void {
    if (frame) return
    frame = requestAnimationFrame(() => {
      frame = 0
      sync()
    })
  }

  watch(
    content,
    () => {
      if (!live.value) return
      scheduleSync()
    },
    { flush: 'post' },
  )

  onUnmounted(() => {
    if (frame) cancelAnimationFrame(frame)
    frame = 0
  })

  return {
    following,
    onScroll,
    jumpToBottom,
    reset: () => {
      following.value = true
      lastTop = 0
    },
  }
}
