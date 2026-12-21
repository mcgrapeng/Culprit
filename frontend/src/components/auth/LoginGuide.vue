<script setup lang="ts">
/**
 * 第一次用 Culprit 的引导。
 *
 * ## 为什么需要它
 *
 * 登录页原来只有一句话加一个按钮：
 *
 *   「此部署未启用登录，无需凭据即可进入。」 + [直接进入]
 *
 * 一个刚拿到 Culprit 的人看到的是：**有个登录页，而它说我不需要登录**。
 * 于是「我到底是该登录还是不该登录？」「令牌从哪来？」「用户名填什么？」
 * —— 三个问题一个都没回答。
 *
 * 而答案**不在这一页**：它在仓库的 LOGIN.md 与 DEPLOY.md 里。读代码仓库
 * 不是读者此刻能做的事 —— 他刚拿到一个地址，浏览器里一张登录页。
 *
 * 所以界面必须自己回答。
 *
 * ## 分两层，因为两类读者要的东西不一样
 *
 *   - **你现在该做什么**（默认展开）：当前这台部署的情况与下一步。读者
 *     要的是「我现在按哪个按钮」。
 *   - **全部登录方式**（收在后面）：每种方式的部署 / 集群 / 登录三段。
 *     这是给**要部署这台机器的人**看的 —— 他不在登录页上，他在自己的终端
 *     里。
 *
 * 先给前者、后给后者：读者此刻要的是前者，后者是「顺便告诉他还有这些」
 * —— 而不是把他从答案里拽走。
 *
 * ## 全部方式那一层是按 provider 顺序排的，不是按字母
 *
 * 开放 → 令牌 → 自带凭据 → Teleport → SSH 跳板机 → 自定义。
 * 这个顺序是**部署难度递增**的（一个环境变量 → 两个 → 一堆），也是一个人
 * 从零搭一台机器会走的路。
 */
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ChevronDown, ChevronRight, CircleHelp } from '@lucide/vue'
import { cn } from '@/lib/utils'

const { t } = useI18n()

const props = defineProps<{
  /**
   * 当前部署的登录方式（`status.provider.id`）：`token` / `credentials` /
   * `teleport` / `ssh_tunnel`，或者第三方插件的 id。
   *
   * 空 = 开放模式（不需要登录）。
   */
  providerId?: string | null
  /**
   * 这台部署需不需要登录。
   *
   * 区分它与 `providerId` 是必要的：**需要登录但没有可用插件**（bearer
   * only）也是一种状态，而那种状态下读者要找的是管理员，不是表单。
   */
  authRequired?: boolean
}>()

/** 全部登录方式那一层，展开还是收着。 */
const showAll = ref(false)

/**
 * 「你现在该做什么」的第一段。
 *
 * 三种情况：不需要登录 / 要登录且有插件 / 要登录但没插件。
 */
const headline = computed(() => {
  if (!props.authRequired) return t('login.firstTimeOpenBody')
  if (!props.providerId) return t('login.firstTimeUnknownBody')
  return t('login.firstTimeAuthBody')
})

/** 第二段：卡住的时候找谁。 */
const next = computed(() =>
  props.authRequired ? t('login.firstTimeAuthNext') : t('login.firstTimeOpenNext'),
)

/**
 * 全部登录方式。
 *
 * 每一项是「部署 / 集群 / 登录」三段 —— 那是**部署者**的视角：他要知道
 * 服务端 .env 里写什么、集群要提供什么、登录时填什么。
 */
const allModes = computed(() => [
  { key: 'open', title: t('login.guideOpenTitle'), body: t('login.guideOpenBody') },
  { key: 'token', title: t('login.guideTokenTitle'), body: t('login.guideTokenBody') },
  { key: 'credentials', title: t('login.guideCredentialsTitle'), body: t('login.guideCredentialsBody') },
  { key: 'teleport', title: t('login.guideTeleportTitle'), body: t('login.guideTeleportBody') },
  { key: 'ssh_tunnel', title: t('login.guideSshTitle'), body: t('login.guideSshBody') },
  { key: 'custom', title: t('login.guideCustomTitle'), body: t('login.guideCustomBody') },
])
</script>

<template>
  <div class="rounded-md border border-border bg-muted/30 text-sm">
    <!--
      「第一次用 Culprit？」

      用问句而不是「说明」：读者在登录页上找的正是这个问题的答案，而
      「说明」是个名词，读起来像一段要通读的文档。
    -->
    <button
      type="button"
      class="flex w-full items-center gap-2 px-3 py-2 text-left font-medium text-foreground hover:bg-sidebar-accent/40 transition-colors ease-app dur-fast focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
      :aria-expanded="true"
      aria-controls="login-first-time"
      @click="showAll = !showAll"
    >
      <CircleHelp :size="15" :stroke-width="1.75" class="shrink-0 text-muted-foreground" aria-hidden="true" />
      <span class="flex-1">{{ t('login.firstTimeTitle') }}</span>
      <ChevronDown
        v-if="showAll"
        :size="14"
        :stroke-width="1.75"
        class="shrink-0 text-muted-foreground"
        aria-hidden="true"
      />
      <ChevronRight
        v-else
        :size="14"
        :stroke-width="1.75"
        class="shrink-0 text-muted-foreground"
        aria-hidden="true"
      />
    </button>

    <div id="login-first-time" class="px-3 pb-3 space-y-2">
      <!-- 第一段：现在这台部署是怎么个情况。 -->
      <p class="text-muted-foreground leading-relaxed">{{ headline }}</p>

      <!--
        第二段：卡住的时候找谁。

        **这里没有「每个模式该填什么」。** 那是**字段自己的事** —— 后端随
        字段一起给（\`FormField.hint\`），表单里每个输入框下面都写着。
        写死在这里的话，每加一种登录方式就要改一次前端文案，而漏改的那
        一种就会给读者一句错的话 ——「用你的 Teleport 账号登录」出现在一
        个用 token 的部署上，那是关于部署的**假事实**。
      -->
      <p class="text-muted-foreground leading-relaxed">{{ next }}</p>

      <!--
        「全部登录方式」那一层，收在最后。

        它是给要部署这台机器的人的 —— 他在自己的终端里，不在登录页上。
        放在最后是因为读者此刻要的是上面那三段。
      -->
      <div v-if="showAll" class="pt-2 mt-1 border-t border-border space-y-3">
        <p class="text-xs text-muted-foreground leading-relaxed">{{ t('login.guideIntro') }}</p>
        <div v-for="mode in allModes" :key="mode.key" class="space-y-1">
          <h3 class="text-xs font-semibold text-foreground">{{ mode.title }}</h3>
          <!--
            `whitespace-pre-line`：这三段（部署 / 集群 / 登录）是用换行分的，
            压成一行就成了一长串读不下去的话。
          -->
          <p class="text-xs text-muted-foreground whitespace-pre-line leading-relaxed">
            {{ mode.body }}
          </p>
        </div>
        <p class="text-xs text-muted-foreground pt-1 border-t border-border">
          {{ t('login.guideFooter') }}
        </p>
      </div>

      <!--
        「看全部可用方式」。

        **命中区不小于 24×24。** 它是纯文字链接，而 a11y 门禁量的是**布局
        尺寸**（不是 coarse pointer 下的外扩）—— 纯文字的行高是 16px，于是
        门禁判它「低于 24×24 的 target-size 下限」。`min-h-6`（24px）把它
        撑到下限，`touch-target-y` 再把触屏上的命中区扩到 44px。

        另外：这个按钮在**表单里**，所以它的可访问名不能包含「登录」二字 ——
        `getByRole('button', { name: '登录' })` 是子串匹配，表单里任何
        名字里带「登录」的按钮都会抢走那个选择器（提交按钮自己叫「登录」）。
      -->
      <button
        v-else
        type="button"
        class="text-xs text-muted-foreground underline underline-offset-2 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background rounded-sm inline-flex items-center gap-1 min-h-6 touch-target-y"
        @click="showAll = true"
      >
        {{ t('login.firstTimeShowAll') }}
        <ChevronRight :size="12" :stroke-width="2" aria-hidden="true" />
      </button>
    </div>
  </div>
</template>
