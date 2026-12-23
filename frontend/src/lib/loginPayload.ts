/**
 * 登录表单的载荷组装：只把当前这一屏、这一种填法真正用到的字段发给后端。
 *
 * 为什么不让表单把 6 个字段都发过去：credentials 插件的后端契约是
 * 「kubeconfig / API Server / 账号密码 三选一」，多一个非空字段就直接
 * 401「只能选一种」。读者在一屏里根本看不到另一屏填过的值，自然也不该
 * 为它们背锅。
 */
import type { ProviderField } from '@/api/endpoints'

export type CredMode = 'kubeconfig' | 'server'

export function isOtpField(f: ProviderField): boolean {
  return f.type === 'otp' || f.name === 'otp'
}

export function buildLoginPayload(opts: {
  providerId: string
  fields: ProviderField[]
  values: Record<string, string>
  credMode: CredMode
  useBasic: boolean
  showOtp: boolean
}): Record<string, string> {
  const { providerId, fields, values, credMode, useBasic, showOtp } = opts
  if (providerId === 'credentials') {
    const payload: Record<string, string> = {
      kubeconfig: '',
      server: '',
      bearer_token: '',
      cluster_user: '',
      cluster_password: '',
      insecure: '',
    }
    if (credMode === 'kubeconfig') {
      payload.kubeconfig = values.kubeconfig ?? ''
    } else {
      payload.server = (values.server ?? '').trim()
      payload.insecure = values.insecure === 'true' ? 'true' : ''
      if (useBasic) {
        payload.cluster_user = (values.cluster_user ?? '').trim()
        payload.cluster_password = values.cluster_password ?? ''
      } else {
        payload.bearer_token = (values.bearer_token ?? '').trim()
      }
    }
    return payload
  }

  const payload: Record<string, string> = {}
  for (const f of fields) {
    if (isOtpField(f) && !showOtp) {
      payload[f.name] = ''
      continue
    }
    const raw = values[f.name] ?? ''
    payload[f.name] = f.type === 'textarea' ? raw : raw.trim()
  }
  return payload
}

/** 返回一句给读者看的报错文案（null = 通过）；纯校验，不发请求。 */
export function validateCredentialsInput(opts: {
  providerId: string
  values: Record<string, string>
  credMode: CredMode
  useBasic: boolean
}, t: (key: string) => string): string | null {
  if (opts.providerId !== 'credentials') return null
  const { values, credMode, useBasic } = opts
  if (credMode === 'kubeconfig') {
    return (values.kubeconfig ?? '').trim() ? null : t('login.kubeconfigRequired')
  }
  if (!(values.server ?? '').trim()) return t('login.serverRequired')
  if (useBasic) {
    return (values.cluster_user ?? '').trim() && (values.cluster_password ?? '')
      ? null
      : t('login.basicRequired')
  }
  return (values.bearer_token ?? '').trim() ? null : t('login.tokenRequired')
}
