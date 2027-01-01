<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { Input } from '@/components/ui/input'
import type { ProviderField } from '@/api/endpoints'

const props = withDefaults(
  defineProps<{
    field: ProviderField
    modelValue: string
    disabled?: boolean
    small?: boolean
  }>(),
  { disabled: false, small: false },
)
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

const { t, te } = useI18n()

const label = computed(() => {
  const key = `login.field.${props.field.name}`
  return te(key) ? t(key) : props.field.label
})

const placeholder = computed(() => {
  if (props.field.name === 'password') return t('login.passwordPlaceholder')
  if (props.field.name === 'jumpserver_url') return t('login.jumpserverUrlPlaceholder')
  const key = `login.placeholder.${props.field.name}`
  if (te(key)) return t(key)
  return label.value
})

/**
 * 「这一框填什么、这东西从哪来」。
 *
 * 后端契约（`test_auth_plugins.py::test_every_field_carries_a_hint`）要求每个
 * 字段都带 hint，并写明「hint 住在插件里，**前端只负责把它显示出来**」—— 而
 * 这个组件从来没有渲染过它。JumpServer 的 `known_hosts` 那一栏写着
 * 「ssh-keyscan -p <端口> <主机> 的输出」，读者看不到那句话，只能对着空框猜。
 *
 * 前端有 `login.fieldHint.<name>` 时优先用它（本地化优先），没有就回退到插件
 * 那句 —— 插件才是知道「自己要什么凭据」的那一方，键不存在时不能显示空框。
 */
const hint = computed(() => {
  const key = `login.fieldHint.${props.field.name}`
  return te(key) ? t(key) : (props.field.hint ?? '')
})
const hintId = computed(() => `login-${props.field.name}-hint`)

const value = computed({
  get: () => props.modelValue,
  set: (v: string) => emit('update:modelValue', v),
})
</script>

<template>
  <div class="space-y-1.5">
    <template v-if="field.type === 'checkbox'">
      <label class="flex items-center gap-2 min-h-6 cursor-pointer" :class="small ? 'text-xs text-muted-foreground' : 'text-base text-foreground'" :for="`login-${field.name}`">
        <input
          :id="`login-${field.name}`"
          v-model="value"
          type="checkbox"
          true-value="true"
          false-value=""
          class="h-3.5 w-3.5 rounded-sm border-input accent-foreground"
          :disabled="disabled"
          :aria-describedby="hint ? hintId : undefined"
        >
        <span>{{ label }}</span>
      </label>
      <p v-if="hint" :id="hintId" data-hint class="text-xs text-muted-foreground">{{ hint }}</p>
    </template>

    <template v-else-if="field.type === 'textarea'">
      <label class="font-medium block" :class="small ? 'text-xs' : 'text-base'" :for="`login-${field.name}`">{{ label }}</label>
      <textarea
        :id="`login-${field.name}`"
        v-model="value"
        rows="4"
        spellcheck="false"
        :placeholder="placeholder"
        class="flex w-full rounded-md border border-input bg-background px-3 py-2 font-mono text-xs leading-relaxed ring-offset-background placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
        :disabled="disabled"
        :aria-describedby="hint ? hintId : undefined"
      />
      <p v-if="hint" :id="hintId" data-hint class="text-xs text-muted-foreground">{{ hint }}</p>
    </template>

    <template v-else>
      <label class="font-medium block" :class="small ? 'text-xs' : 'text-base'" :for="`login-${field.name}`">{{ label }}</label>
      <Input
        :id="`login-${field.name}`"
        v-model="value"
        variant="glass"
        :type="field.type === 'password' ? 'password' : 'text'"
        :autocomplete="field.type === 'password' ? 'current-password' : 'off'"
        :placeholder="placeholder"
        :disabled="disabled"
        :required="field.required"
        :aria-describedby="hint ? hintId : undefined"
      />
      <p v-if="hint" :id="hintId" data-hint class="text-xs text-muted-foreground">{{ hint }}</p>
    </template>
  </div>
</template>
