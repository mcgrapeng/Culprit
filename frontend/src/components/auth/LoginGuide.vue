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
 * 而答案**不在这一页**：它在仓库的 DEPLOY.md 里。读代码仓库
 * 不是读者此刻能做的事 —— 他刚拿到一个地址，浏览器里一张登录页。
 *
 * 所以界面必须自己回答。
 *
 * ## 分两层，因为两类读者要的东西不一样
 *
 *   - **你现在该做什么**（卡片上）：当前这台部署的情况与下一步。读者
 *     要的是「我现在按哪个按钮」。
 *   - **全部登录方式**（弹窗里）：每种方式的部署 / 集群 / 登录三段。
 *     这是给**要部署这台机器的人**看的 —— 他不在登录页上，他在自己的终端
 *     里。
 *
 * ## 为什么全部方式进弹窗，而不是在卡片里展开
 *
 * 原来是在卡片里展开的，六种方式的长文把登录卡片撑成了一屏文档：读者要
 * 滚过两屏才能看到**他真正要用的那两个输入框**。那不是「更多资料」，那是
 * 把主线埋了。
 *
 * 长文档进弹窗是项目自己的范式 —— 命令面板的快捷键说明（`CommandPalette`
 * 里的那个 Dialog）就是这么做的：它有标题、有 Esc、有自己的滚动区，不与
 * 主线抢位置。
 *
 * 而卡片上那一块也不再是「灰框套灰框」：登录卡片本身是玻璃的，里面再套
 * 一个带边框的灰块，读起来是框中框。它现在是一条**没有边框的行** ——
 * 一个图标、一句话、一个入口。
 */
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { BookOpen, ChevronRight, CircleHelp } from '@lucide/vue'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'

const { t } = useI18n()

const props = defineProps<{
  /**
   * 当前部署的登录方式（`status.provider.id`）：`credentials` / `teleport` /
   * `jumpserver`，或者第三方插件的 id。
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

/** 全部登录方式那个弹窗开着没有。 */
const guideOpen = ref(false)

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
const next = computed(() => {
  // bearer-only：上一句已经说了「找管理员检查服务端 .env 里的 AUTH_PROVIDER」，
  // 再说一遍「拿不到凭据？找管理员确认 AUTH_PROVIDER」是同一件事说两次。
  if (props.authRequired && !props.providerId) return ''
  return props.authRequired ? t('login.firstTimeAuthNext') : t('login.firstTimeOpenNext')
})

/**
 * 全部登录方式。
 *
 * 每一项是「部署 / 集群 / 登录」三段 —— 那是**部署者**的视角：他要知道
 * 服务端 .env 里写什么、集群要提供什么、登录时填什么。
 *
 * 顺序是**部署难度递增**（一个环境变量 → 两个 → 一堆），也是一个人从零
 * 搭一台机器会走的路。
 */
const allModes = computed(() => [
  { key: 'open', title: t('login.guideOpenTitle'), body: t('login.guideOpenBody') },
  { key: 'credentials', title: t('login.guideCredentialsTitle'), body: t('login.guideCredentialsBody') },
  { key: 'teleport', title: t('login.guideTeleportTitle'), body: t('login.guideTeleportBody') },
  { key: 'jumpserver', title: t('login.guideJumpserverTitle'), body: t('login.guideJumpserverBody') },
  { key: 'custom', title: t('login.guideCustomTitle'), body: t('login.guideCustomBody') },
])
</script>

<template>
  <!--
    卡片上这一块：**没有边框、没有底色**。

    登录卡片本身是玻璃的（`GlassCard`），里面再套一个带边框的灰块，读起来
    是框中框 —— 而这一块承载的是**指引**，不是数据：它不该有自己的盒子，
    它该读起来像卡片的一部分。

    所以：图标 + 一句话 + 一个入口，剩下的靠留白分隔。
  -->
  <div class="space-y-2">
    <p class="flex items-start gap-2 text-base text-muted-foreground">
      <CircleHelp :size="15" :stroke-width="1.75" class="mt-0.5 shrink-0 opacity-70" aria-hidden="true" />
      <span class="min-w-0">
        <!--
          「第一次用 Culprit？」用问句而不是「说明」：读者在登录页上找的正是
          这个问题的答案，而「说明」是个名词，读起来像一段要通读的文档。

          它自己占一行：和后面那句挤在同一行时，窄栏里会折出「…登」/「录。」
          这种孤字。
        -->
        <span class="block font-medium text-foreground">{{ t('login.firstTimeTitle') }}</span>
        <span class="block text-muted-foreground">{{ headline }}</span>
      </span>
    </p>

    <p v-if="next" class="text-xs text-muted-foreground pl-[23px]">{{ next }}</p>

    <!--
      「看全部登录方式」的入口。

      **它是一个按钮，不是链接** —— 它打开一个弹窗，而链接是去别的地方。
      命中区不小于 24×24（a11y 门禁量的是布局尺寸，纯文字的行高是 16px）。

      **可访问名里不能有「登录」二字。** 提交按钮叫「登录」，而
      \`getByRole('button', { name: '登录' })\` 是**子串**匹配 —— 表单里任何
      名字里带「登录」的按钮都会抢走那个选择器。于是视觉上写着「看全部登录
      方式」，而读屏读到的是另一个名字（「登录方式的完整说明」）—— 两者指向
      同一个东西，而后者不与提交按钮撞。
    -->
    <div class="pl-[23px]">
      <button
        type="button"
        class="-ml-1.5 inline-flex items-center gap-1.5 min-h-6 px-1.5 rounded-md text-xs font-medium text-muted-foreground hover:text-foreground hover:bg-foreground/[0.06] transition-colors ease-app dur-fast focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background touch-target-y"
        :aria-label="t('login.firstTimeShowAllLabel')"
        @click="guideOpen = true"
      >
        <BookOpen :size="13" :stroke-width="1.75" aria-hidden="true" />
        {{ t('login.firstTimeShowAll') }}
        <ChevronRight :size="13" :stroke-width="2" aria-hidden="true" />
      </button>
    </div>
  </div>

  <!--
    全部登录方式 —— 长文档进弹窗。

    与命令面板的快捷键说明同一范式：它有自己的标题、自己的滚动区、Esc 可
    退，不与登录主线抢位置。展开在卡片里的那版把六种方式摊成两屏纸，读者
    要滚过它们才够得到自己要填的那两个框。
  -->
  <Dialog :open="guideOpen" @update:open="(v: boolean) => (guideOpen = v)">
    <DialogContent class="sm:max-w-lg max-h-[85dvh] flex flex-col">
      <DialogHeader>
        <DialogTitle class="flex items-center gap-2">
          <BookOpen :size="16" :stroke-width="1.75" aria-hidden="true" />
          {{ t('login.guideTitle') }}
        </DialogTitle>
        <DialogDescription class="text-base text-muted-foreground leading-relaxed">
          {{ t('login.guideIntro') }}
        </DialogDescription>
      </DialogHeader>
      <div class="overflow-y-auto -mx-6 px-6 pb-2 space-y-5">
        <section v-for="mode in allModes" :key="mode.key" class="space-y-1.5">
          <h3 class="text-base font-semibold text-foreground">{{ mode.title }}</h3>
          <!--
            `whitespace-pre-line`：这三段（部署 / 集群 / 登录）是用换行分的，
            压成一行就成了一长串读不下去的话。
          -->
          <p class="text-base text-muted-foreground whitespace-pre-line leading-relaxed">
            {{ mode.body }}
          </p>
        </section>
        <p class="text-xs text-muted-foreground pt-3 border-t border-border">
          {{ t('login.guideFooter') }}
        </p>
      </div>
    </DialogContent>
  </Dialog>
</template>
