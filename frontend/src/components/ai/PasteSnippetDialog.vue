<script setup lang="ts">
/**
 * 粘贴日志 / 文本 → 直接让 AI 分析。
 *
 * 「分析任意日志片段」的入口之一：读者从工单、聊天记录、或别的工具里拷来
 * 一段内容，不必先在集群里找到它对应的 Pod。与 Pod 日志同一条遮蔽 / 降噪 /
 * 预算链路，只是 prompt 头写明来源是粘贴的。
 */
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { Bot } from '@lucide/vue'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/input'
import { useAiStore } from '@/stores/ai'

const open = defineModel<boolean>('open', { default: false })
const { t } = useI18n()

const text = ref('')
const lineCount = computed(() => (text.value.trim() ? text.value.split('\n').length : 0))

function submit(): void {
  const content = text.value.trim()
  if (!content) return
  // 取 store 放到动作里：命令面板在无 Pinia 的测试里也会挂载本对话框。
  const ai = useAiStore()
  ai.openSnippet({
    logContent: content,
    scope: `source=pasted lines=${lineCount.value}`,
    // 粘贴的是读者**特意选出来**的一段 —— 不按摘录档位切尾：对话框显示
    // 「2000 行」而面板默认只发最后 200 行，读者无从知道。
    explicitSelection: true,
  })
  open.value = false
  text.value = ''
}
</script>

<template>
  <Dialog v-model:open="open">
    <DialogContent class="sm:max-w-lg font-sans">
      <DialogTitle class="flex items-center gap-2">
        <Bot :size="14" :stroke-width="1.75" aria-hidden="true" />
        {{ t('ai.pasteEntry') }}
      </DialogTitle>
      <p class="text-xs text-muted-foreground">
        {{ t('ai.pasteEntryHint') }}
      </p>
      <Textarea
        v-model="text"
        :rows="8"
        class="font-mono text-xs"
        :placeholder="t('ai.pastePlaceholder')"
        :aria-label="t('ai.pastePlaceholder')"
      />
      <div class="mt-3 flex items-center justify-end gap-2">
        <span v-if="lineCount" class="mr-auto text-xs text-muted-foreground tabular-nums">
          {{ t('ai.pasteLines', { count: lineCount }) }}
        </span>
        <Button variant="outline" size="sm" @click="open = false">{{ t('ai.close') }}</Button>
        <Button size="sm" :disabled="!text.trim()" @click="submit">{{ t('ai.pasteSubmit') }}</Button>
      </div>
    </DialogContent>
  </Dialog>
</template>
