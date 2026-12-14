<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { shortenMiddle } from '@/lib/podName'

/**
 * 行动行的副行 —— 两段：**点名谁** + **点了会看到什么**。
 *
 * ## 为什么拆成两段
 *
 * 之前副行只有后一段（“Pods 页已自动过滤「坏了」”、“按重启次数倒序，罪魁在
 * 前”），于是行动行给的是「有多少」而不是「是谁」：
 *
 *     3 个 Pod 需要人看一眼          284
 *     按重启次数倒序，罪魁在前
 *
 * 那个 284 是**单个** Pod 的重启次数，可这一行没有任何地方说这是谁的 ——
 * 读者第一眼会读成「284 个 Pod」。而这一屏是「先看谁」的板：给了量却省了
 * 身份，等于把这个问题又推回给读者。真正的答案在同一页往下 300px 的「现在
 * 在跑」清单第一行。
 *
 * 所以点名是**内容**，跳转说明是**导航契约**，两者都要，但不该混成一句。
 *
 * ## 点名的那段为什么是前景色
 *
 * 它是这一行真正的内容，不是注释。注释用 `text-muted-foreground`，内容用
 * `text-foreground` —— 层级用颜色深浅表达（DESIGN.md 的 Do's：不要用
 * opacity 做文字层级）。
 */
const props = withDefaults(defineProps<{
  /**
   * 点名的对象。
   *
   * 只有**名字**：副行不说次数（主位那个数字就是它的次数），也不说命名
   * 空间（同一个 Pod 名在不同命名空间下会出现，但那一行的标题已经说了是
   * 几个 Pod —— 名字是最强的那个标识）。
   */
  culprit?: { name: string } | null
  /** 跳转说明：点了会看到什么。 */
  detail: string
  /** 名字留多少字符。短屏上 Pod 名很长，要截。 */
  maxName?: number
}>(), {
  culprit: null,
  maxName: 28,
})

const { t } = useI18n()

/**
 * 副行点名那个最该看的对象。
 *
 * ## 为什么副行要点名
 *
 * 之前副行只说「点了会看到什么」（“按重启次数倒序，罪魁在前”），于是行动行
 * 给的是「有多少」而不是「是谁」：
 *
 *     3 个 Pod 需要人看一眼          284
 *     按重启次数倒序，罪魁在前
 *
 * 那个 284 是**单个** Pod 的重启次数，可这一行没有任何地方说这是谁的 ——
 * 读者第一眼会读成「284 个 Pod」。而这一屏是「先看谁」的板：给了量却省了
 * 身份，等于把这个问题又推回给读者。真正的答案在同一页往下 300px 的「现在
 * 在跑」清单第一行。
 *
 * ## 为什么不说次数
 *
 * 主位上那个数字**就是**这个对象的重启次数（`worst` 取自同一个桶）。副行再
 * 说一遍「284 次重启」，整行会出现两次 284 —— 而第二遍没有信息量。
 * 副行只补身份（谁），次数留在主位（多少）。
 *
 * ## 名字怎么截
 *
 * `shortenMiddle`（两头都保）而不是 `truncate`（只保头）。Pod 名是
 * `<工作负载>-<哈希>`：`webapp-001-a1b2c3`。只保头的话截成
 * `webapp-001-a1b2…`，哈希还在但工作负载名没了；只保尾的话名字没了。
 * 中间截才两边都在。
 */
const culpritText = computed(() => {
  const c = props.culprit
  if (!c || !c.name) return ''
  return t('dashboard.culpritPlain', { name: shortenMiddle(c.name, props.maxName) })
})
</script>

<template>
  <div class="flex items-baseline gap-2 min-w-0 text-xs">
    <!--
      点名：这一行的**内容**。前景色 + mono（Pod 名在列表里也是 mono）。
      `min-w-0 truncate` 让它在窄屏上可压缩而不溢出。
    -->
    <span
      v-if="culpritText"
      class="font-mono text-foreground min-w-0 truncate"
      :title="culprit?.name"
    >{{ culpritText }}</span>
    <!--
      跳转说明：导航契约（点了会看到什么）。弱一级，而且**在点名之后**
      —— 两段不是一句话，是两个层次：谁 / 点了会看到什么。

      分隔符只在两段都有时出现：没有点名的那一行（节点未就绪 / 告警事件）
      副行只有跳转说明，加个开头的 `·` 就是悬空的标点。

      分隔符不额外降一档（不用 `text-muted-foreground/60`）：那是用 alpha
      做文字层级，DESIGN.md 明写禁止 —— 透明度会把对比度一起拉下去。
    -->
    <span v-if="detail" class="text-muted-foreground truncate shrink-0 max-w-[55%]">
      <span v-if="culpritText" aria-hidden="true">·</span>
      {{ detail }}
    </span>
  </div>
</template>
