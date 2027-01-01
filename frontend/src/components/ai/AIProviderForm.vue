<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ChevronRight, Save, X } from '@lucide/vue'
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Button } from '@/components/ui/button'
import AppSelect from '@/components/ui/AppSelect.vue'
import type { AIProviderIn } from '@/api/types'

const { t } = useI18n()

const props = defineProps<{
  open: boolean
  initial?: Partial<AIProviderIn> & { id?: number }
  /**
   * 当前有别的模型在用吗？
   *
   * **勾「启用」会接管它** —— 而「接管」是一件读者该知道的事，不是一个
   * 静默的副作用。所以表单得说清楚「勾上会停用现在那个」。
   */
  hasEnabledOther?: boolean
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  save: [data: AIProviderIn]
}>()

function buildForm(v?: Partial<AIProviderIn>): AIProviderIn {
  return {
    name: v?.name ?? '',
    provider: v?.provider ?? 'openai',
    model: v?.model ?? 'gpt-4o-mini',
    api_base: v?.api_base ?? null,
    api_key: v?.api_key ?? '',
    temperature: v?.temperature ?? 0.7,
    max_tokens: v?.max_tokens ?? 2048,
    context_window: v?.context_window ?? 0,
    is_default: v?.is_default ?? false,
    // **新建时默认不启用。** 启用是单选，而读者配一个新模型常常只是想
    // 「先存着」—— 或者只是想把它配好，稍后再切过去。默认就抢走「启用」
    // 的名额会让配置这件事有副作用。
    enabled: v?.enabled ?? false,
    extra: v?.extra ?? {},
  }
}

const form = ref<AIProviderIn>(buildForm(props.initial))

// The dialog keeps its component instance between opens, so the form is
// re-read from `initial` every time it opens. Without this an edit shows
// the creation defaults — an empty name, the wrong model — and the save
// is rejected (or, worse, saved over the provider being edited).
watch(
  [() => props.open, () => props.initial],
  () => { form.value = buildForm(props.initial) },
  { immediate: true },
)

const apiBaseInput = computed<string>({
  get: () => form.value.api_base ?? '',
  set: (v: string) => { form.value.api_base = v || null },
})

// 自定义 OpenAI 兼容端点：底层就是 provider='openai' + api_base（LiteLLM 对任意
// OpenAI 协议网关的原生支持），不污染 provider 枚举，后端模型调用零改动。
const customCompat = ref(false)
watch(
  [() => props.open, () => props.initial],
  () => {
    customCompat.value = form.value.provider === 'openai' && !!form.value.api_base
  },
  { immediate: true },
)
watch(customCompat, (on) => {
  if (on) {
    form.value.provider = 'openai'
  }
})

const providerOptions = [
  { value: 'openai',    label: 'OpenAI' },
  { value: 'anthropic', label: 'Anthropic' },
  { value: 'azure',     label: 'Azure' },
  { value: 'gemini',    label: 'Gemini' },
  { value: 'ollama',    label: 'Ollama' },
  { value: 'deepseek',  label: 'DeepSeek' },
]

/**
 * 任意 LiteLLM provider 名（openrouter / groq / bedrock / mistral / …）。
 *
 * 后端只校验 `^[a-zA-Z][a-zA-Z0-9_-]{0,39}$`，而表单此前只有 6 个预设 ——
 * 「可配置任意模型」的卖点被一个下拉框挡住了。勾选后用自由输入框填名字。
 */
const customProvider = ref(false)
watch(
  [() => props.open, () => props.initial],
  () => {
    customProvider.value = !!form.value.provider
      && !providerOptions.some((o) => o.value === form.value.provider)
  },
  { immediate: true },
)

/**
 * 提交前的必填校验。
 *
 * 后端 `AIProviderConfig.validate` 抛的是英文句子（`name required`），而表单
 * 此前不做任何检查就提交 —— 读者看到的是一个关掉的弹窗加一行英文 toast，
 * 既不知道哪个字段错了，也不知道填好的内容还在不在（答案是不在）。
 *
 * 校验在这里做，错误就地显示在字段下面，弹窗不关。
 */
const errors = ref<{ name?: string; model?: string; api_key?: string; context_window?: string }>({})

watch(() => props.open, (open) => { if (open) errors.value = {} })

function validate(): boolean {
  const next: typeof errors.value = {}
  if (!form.value.name.trim()) next.name = t('ai.validation.nameRequired')
  if (!form.value.model.trim()) next.model = t('ai.validation.modelRequired')
  // ollama 是本机端点，不需要密钥；其它服务商都要。
  //
  // **编辑时留空是合法的**：API 只发搪码后的 key，所以回填的 api_key 永远是
  // 空的 —— 后端把空 key 读作「保留已存的那把」。新建时不能空。
  const editing = !!props.initial?.id
  if (!editing && form.value.provider !== 'ollama' && !form.value.api_key.trim()) {
    next.api_key = t('ai.validation.apiKeyRequired')
  }
  // 窗口：0 = 留空（自动探测）合法；填了就必须在 2048–2,000,000 之间 ——
  // 与后端 `domain/services/model_window.valid_window` 同一档。
  const cw = form.value.context_window
  if (cw !== 0 && (!Number.isFinite(cw) || cw < 2048 || cw > 2_000_000)) {
    next.context_window = t('ai.validation.contextWindowRange')
  }
  errors.value = next
  return Object.keys(next).length === 0
}

/**
 * 高级参数（`extra`）—— 原样透传给 LiteLLM 的 provider 参数。
 *
 * 后端早就接受 `extra`，而表单**从来没有入口**：「可配置任何符合协议标准的
 * 模型」这条承诺里，`top_p` / `seed` / `num_ctx`（Ollama）/ `thinking`
 * （Anthropic 扩展思考）/ `reasoning_effort` 这些模型专属参数一个都配不上。
 *
 * 用 JSON 文本而不是一组「键 + 值」输入框：值可以是浮点、数组、对象（见
 * `AIProviderIn.extra`），键值对输入框要么把类型抹平成字符串、要么得为每种
 * 形状做一个控件。解析失败时**不提交**并就地说明 —— 把半截 JSON 发给后端只
 * 会得到一句「模型拒绝了请求」，读者不知道错在哪。
 */
const extraText = ref('')
/** 占位符在组件里拼：i18n 的消息编译器把 `{…}` 当插值占位符。 */
const extraPlaceholder = `${t('ai.fieldExtraPlaceholder')}{ "top_p": 0.9, "num_ctx": 8192 }`
const extraError = ref('')
const extraOpen = ref(false)

watch(
  [() => props.open, () => props.initial],
  () => {
    const extra = form.value.extra ?? {}
    extraText.value = Object.keys(extra).length ? JSON.stringify(extra, null, 2) : ''
    extraError.value = ''
    extraOpen.value = Object.keys(extra).length > 0
  },
  { immediate: true },
)

/** 解析 `extraText`。空 = `{}`；解析不了 = null（调用方据此拒绝提交）。 */
function parseExtra(): Record<string, unknown> | null {
  const raw = extraText.value.trim()
  if (!raw) return {}
  try {
    const parsed: unknown = JSON.parse(raw)
    if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
      extraError.value = t('ai.fieldExtraNotObject')
      return null
    }
    extraError.value = ''
    return parsed as Record<string, unknown>
  } catch {
    extraError.value = t('ai.fieldExtraInvalid')
    return null
  }
}

function onSubmit() {
  // 两个门都过了才提交：字段校验（必填项、窗口范围）与 extra 的 JSON 解析。
  // 任一没过都不提交 —— 对话框不关，错误就地显示，读者能看见填好的内容还在。
  if (!validate()) return
  const extra = parseExtra()
  // 解析失败就别提交：一个读不懂的 JSON 发到后端只会得到一句「模型拒绝了
  // 请求」，而对话框已经关了 —— 读者既看不到哪一行错了，也没法改。
  if (extra === null) return
  emit('save', { ...form.value, extra })
  emit('update:open', false)
}

function close() {
  emit('update:open', false)
}
</script>

<template>
  <Dialog :open="open" @update:open="(v) => emit('update:open', v)">
    <DialogContent class="sm:max-w-[480px]">
      <DialogHeader>
        <DialogTitle>{{ initial ? t('ai.editTitle') : t('ai.addTitle') }}</DialogTitle>
        <DialogDescription>
          {{ t('ai.subtitle') }}
        </DialogDescription>
      </DialogHeader>

      <form class="grid gap-4 py-4" @submit.prevent="onSubmit">
        <div class="grid gap-1.5">
          <label class="text-base font-medium" for="provider-name">
            {{ t('ai.fieldName') }} <span class="text-destructive" aria-hidden="true">*</span>
          </label>
          <Input
            id="provider-name"
            v-model="form.name"
            :placeholder="t('ai.fieldNamePlaceholder')"
            :aria-invalid="!!errors.name"
            required
          />
          <p v-if="errors.name" class="text-xs text-destructive">{{ errors.name }}</p>
        </div>

        <div class="grid gap-1.5">
          <label class="text-base font-medium" for="provider-provider">{{ t('ai.fieldProvider') }}</label>
          <AppSelect
            v-if="!customProvider"
            id="provider-provider"
            v-model="form.provider"
            :options="providerOptions"
            class="w-full"
            :disabled="customCompat"
          />
          <Input
            v-else
            id="provider-provider-custom"
            v-model="form.provider"
            class="w-full font-mono"
            placeholder="openrouter / groq / bedrock / mistral"
            required
          />
        </div>

        <label class="flex items-start gap-2 text-xs text-muted-foreground -mt-1 cursor-pointer">
          <input id="custom-provider" v-model="customProvider" type="checkbox" class="mt-0.5 h-4 w-4 rounded-sm border-input" />
          <span>
            <span class="block text-foreground font-medium">{{ t('ai.customProvider') }}</span>
            {{ t('ai.customProviderHint') }}
          </span>
        </label>

        <label class="flex items-start gap-2 text-xs text-muted-foreground -mt-1 cursor-pointer">
          <input id="custom-openai-compatible" v-model="customCompat" type="checkbox" class="mt-0.5 h-4 w-4 rounded-sm border-input" />
          <span>
            <span class="block text-foreground font-medium">{{ t('ai.customOpenaiCompat') }}</span>
            {{ t('ai.customOpenaiCompatHint') }}
          </span>
        </label>

        <div class="grid gap-1.5">
          <label class="text-base font-medium" for="provider-model">
            {{ t('ai.fieldModel') }} <span class="text-destructive" aria-hidden="true">*</span>
          </label>
          <Input
            id="provider-model"
            v-model="form.model"
            placeholder="gpt-4o-mini"
            :aria-invalid="!!errors.model"
            required
          />
          <p v-if="errors.model" class="text-xs text-destructive">{{ errors.model }}</p>
        </div>

        <div class="grid gap-1.5">
          <label class="text-base font-medium" for="provider-key">
            {{ t('ai.fieldApiKey') }}
            <span
              v-if="!initial?.id && form.provider !== 'ollama'"
              class="text-destructive"
              aria-hidden="true"
            >*</span>
          </label>
          <Input
            id="provider-key"
            v-model="form.api_key"
            type="password"
            :placeholder="initial?.id ? t('ai.fieldApiKeyKeepPlaceholder') : 'sk-...'"
            :aria-invalid="!!errors.api_key"
          />
          <p v-if="errors.api_key" class="text-xs text-destructive">{{ errors.api_key }}</p>
        </div>

        <div class="grid gap-1.5">
          <label class="text-base font-medium" for="provider-base">{{ t('ai.fieldBaseUrl') }}</label>
          <Input id="provider-base" v-model="apiBaseInput" :placeholder="customCompat ? 'https://llm-gw.internal.example/v1' : 'https://api.openai.com/v1'" :required="customCompat" />
        </div>

        <div class="grid grid-cols-2 gap-3">
          <div class="grid gap-1.5">
            <label class="text-base font-medium" for="provider-temperature">{{ t('ai.fieldTemperature') }}</label>
            <Input
              id="provider-temperature"
              :model-value="form.temperature"
              type="number"
              min="0"
              max="2"
              step="0.1"
              @update:model-value="(v) => { form.temperature = Number(v) || 0 }"
            />
          </div>
          <div class="grid gap-1.5">
            <label class="text-base font-medium" for="provider-max-tokens">{{ t('ai.fieldMaxTokens') }}</label>
            <Input
              id="provider-max-tokens"
              :model-value="form.max_tokens"
              type="number"
              min="1"
              max="8192"
              step="1"
              @update:model-value="(v) => { form.max_tokens = Number(v) || 1 }"
            />
          </div>
        </div>

        <!--
          上下文窗口。

          **留空 = 让服务端按模型目录自动探测**；填了就永远以填的为准。
          这个数决定「能发多少日志证据」—— 此前它是写死的字符预算，对一个
          8k 窗口的本地模型是撑爆，对一个 128k 的模型是浪费。
        -->
        <div class="grid gap-1.5">
          <label class="text-base font-medium" for="provider-context-window">
            {{ t('ai.fieldContextWindow') }}
          </label>
          <Input
            id="provider-context-window"
            :model-value="form.context_window || ''"
            type="number"
            min="2048"
            max="2000000"
            step="1024"
            :placeholder="t('ai.fieldContextWindowPlaceholder')"
            :aria-invalid="!!errors.context_window"
            @update:model-value="(v) => { form.context_window = v === '' ? 0 : Number(v) }"
          />
          <p v-if="errors.context_window" class="text-xs text-destructive">{{ errors.context_window }}</p>
          <p v-else class="text-xs text-muted-foreground">{{ t('ai.fieldContextWindowHint') }}</p>
        </div>

        <label class="flex items-center gap-2 text-base">
          <input v-model="form.is_default" type="checkbox" class="h-4 w-4 rounded-sm border-input" />
          {{ t('ai.formSetDefault') }}
        </label>

        <!--
          启用 / 停用。

          **这个开关以前不在界面上** —— `enabled` 在表单里默认为 true，而
          读者看不见也改不了。于是「添加模型」总是带着 enabled=true 去，
          后端一看已有启用的就回 409：「系统限制同时只能启用一个模型」。
          读者被告知的是「系统限制」，却不知道自己本来就可以先配好、
          再切过去。

          现在它是一个显式的开关，而且**默认关**（新建时不抢名额），
          勾上它才会接管当前启用的那个 —— 而接管这件事得说在明面上。
        -->
        <label class="flex items-center gap-2 text-base">
          <input v-model="form.enabled" type="checkbox" class="h-4 w-4 rounded-sm border-input" />
          {{ t('ai.formEnabled') }}
        </label>
        <p v-if="form.enabled && hasEnabledOther" class="-mt-2 text-xs text-muted-foreground">
          {{ t('ai.formEnableTakesOver') }}
        </p>

        <!--
          高级参数。

          收在 disclosure 后面：大多数模型不需要它，而需要它的读者找得到。
          展开状态跟着内容走 —— 编辑一个已经配了 `extra` 的模型时它本来就是
          打开的。
        -->
        <div class="grid gap-1.5">
          <button
            type="button"
            class="flex items-center gap-2 text-left text-base text-muted-foreground hover:text-foreground"
            :aria-expanded="extraOpen"
            aria-controls="provider-extra"
            @click="extraOpen = !extraOpen"
          >
            <ChevronRight
              :size="14"
              :stroke-width="1.75"
              class="transition-transform"
              :class="extraOpen ? 'rotate-90' : ''"
            />
            {{ t('ai.fieldExtra') }}
          </button>
          <template v-if="extraOpen">
            <textarea
              id="provider-extra"
              v-model="extraText"
              rows="4"
              spellcheck="false"
              :placeholder="extraPlaceholder"
              :aria-invalid="!!extraError"
              aria-describedby="provider-extra-hint"
              class="flex w-full rounded-md border border-input bg-background px-3 py-2 font-mono text-xs ring-offset-background placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
            />
            <!--
              解析失败时这句话就是**为什么没保存**。对话框不会关，读者能当场改。
            -->
            <p
              v-if="extraError"
              id="provider-extra-hint"
              class="text-xs text-error"
              role="alert"
            >{{ extraError }}</p>
            <p v-else id="provider-extra-hint" class="text-xs text-muted-foreground">
              {{ t('ai.fieldExtraHint') }}
            </p>
          </template>
        </div>
      </form>

      <DialogFooter>
        <Button variant="outline" type="button" @click="close">
          <X :size="14" :stroke-width="1.75" class="mr-1" />
          {{ t('ai.cancel') }}
        </Button>
        <Button type="submit" @click="onSubmit">
          <Save :size="14" :stroke-width="1.75" class="mr-1" />
          {{ t('ai.save') }}
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>
