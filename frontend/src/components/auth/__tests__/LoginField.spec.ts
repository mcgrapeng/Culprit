/**
 * 登录字段的 hint —— 「这一框填什么、这东西从哪来」。
 *
 * 后端契约（`test_auth_plugins.py::test_every_field_carries_a_hint`）要求
 * **每个字段都带 hint**，并写明「hint 住在插件里，前端只负责把它显示出来」。
 * 而 `LoginField.vue` 从来没有渲染过它：`FormField.hint` 定义了、插件配了
 * （JumpServer 10 个字段全有）、后端也发了（`routes/auth.py` 的 `hint=f.hint`）
 * —— 唯独界面上一个字节都没有。
 *
 * JumpServer 的 `known_hosts` 那一栏写着「ssh-keyscan -p <端口> <主机> 的输出」，
 * 读者看不到这句话，只能对着一个空框猜。
 */
import { beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import LoginField from '@/components/auth/LoginField.vue'
import type { ProviderField } from '@/api/endpoints'
import { getI18n } from '@/i18n'

const i18n = getI18n()

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
})

function mountField(field: ProviderField) {
  return mount(LoginField, {
    props: { field, modelValue: '' },
    global: { plugins: [i18n] },
    attachTo: document.body,
  })
}

describe('LoginField — hint', () => {
  it('把插件给的 hint 显示出来', () => {
    const w = mountField({
      name: 'known_hosts', label: 'known_hosts', type: 'textarea', required: false,
      hint: 'ssh-keyscan -p <端口> <主机> 的输出',
    })
    expect(w.text()).toContain('ssh-keyscan')
    w.unmount()
  })

  it('hint 挂在输入框的 aria-describedby 上（读屏也能听到）', () => {
    const w = mountField({
      name: 'koko_port', label: 'KoKo 端口', type: 'text', required: false,
      hint: '默认 2222（跳板机容器的 SSH 端口）',
    })
    const input = w.find('input')
    const id = input.attributes('aria-describedby')
    expect(id, '输入框没有 aria-describedby').toBeTruthy()
    const described = document.getElementById(id!)
    expect(described?.textContent ?? '').toContain('2222')
    w.unmount()
  })

  it('没有 hint 时不渲染那句话（不留一个空段落）', () => {
    const w = mountField({
      name: 'server', label: 'API Server 地址', type: 'text', required: false,
    })
    // 标签还在，hint 那一句不该出现。
    expect(w.text()).toContain('API Server 地址')
    expect(w.find('[data-hint]').exists(), '没有 hint 时不该渲染 hint 元素').toBe(false)
    w.unmount()
  })

  it('checkbox 也有 hint', () => {
    const w = mountField({
      name: 'skip_known_hosts', label: '拿不到 known_hosts 行', type: 'checkbox',
      required: false, hint: '仅当拿不到 known_hosts 行时勾选',
    })
    expect(w.text()).toContain('仅当拿不到 known_hosts 行时勾选')
    w.unmount()
  })

  it('前端有 fieldHint.<name> 时优先用它（本地化优先，后端文案兜底）', () => {
    // `ProviderField.hint` 的注释：「login 页优先 `login.fieldHint.<name>`，
    // 再回退到后端那句」。键不存在时必须回退 —— 不能因此显示一个空框。
    const w = mountField({
      name: 'password', label: '密码', type: 'password', required: true,
      hint: '你的 JumpServer 账号密码',
    })
    expect(w.text()).toContain('你的 JumpServer 账号密码')
    w.unmount()
  })
})
