import { describe, expect, it } from 'vitest'
import { modelEndpoint, nameCoversModel } from '../modelEndpoint'

describe('model endpoint classification', () => {
  it('recognises a loopback address as local', () => {
    expect(modelEndpoint('http://localhost:11434/v1').local).toBe(true)
    expect(modelEndpoint('http://127.0.0.1:8000/v1').local).toBe(true)
  })

  it('recognises a private-network address as local', () => {
    expect(modelEndpoint('http://10.0.3.7:8080/v1').local).toBe(true)
    expect(modelEndpoint('http://192.168.1.10/v1').local).toBe(true)
    expect(modelEndpoint('http://172.16.4.9/v1').local).toBe(true)
    expect(modelEndpoint('http://vllm.internal/v1').local).toBe(true)
  })

  it('recognises an IPv6 loopback address as local', () => {
    // 按 ':' 切分会把 ::1 切成空串 —— 回环地址会被误判成外部，
    // 而后端明确允许 ::1 走 http。
    expect(modelEndpoint('http://[::1]:11434/v1').local).toBe(true)
  })

  it('recognises an IPv6 private address as local', () => {
    // fc00::/7 唯一本地地址，fe80::/10 链路本地
    expect(modelEndpoint('http://[fd00::1]:8080/v1').local).toBe(true)
    expect(modelEndpoint('http://[fe80::1]:8080/v1').local).toBe(true)
  })

  it('treats a public address as external', () => {
    const e = modelEndpoint('https://api.openai.com/v1')
    expect(e.local).toBe(false)
    expect(e.defaultRoute).toBe(false)
    expect(e.host).toBe('api.openai.com')
  })

  it('treats an IPv6 public address as external', () => {
    const e = modelEndpoint('https://[2606:4700:4700::1111]/v1')
    expect(e.local).toBe(false)
  })

  it('treats a single-label name as internal', () => {
    // 单标签名字（没有点）只有集群 DNS 或 hosts 文件能解析——公网根域
    // 不返回这种记录，所以它必然在某个内部 DNS 上。
    expect(modelEndpoint('http://ollama:11434/v1').local).toBe(true)
    expect(modelEndpoint('http://llm.svc.cluster.local:8080/v1').local).toBe(true)
  })

  it('knows a bare host[:port] without a scheme', () => {
    const e = modelEndpoint('llm.example.com:443')
    expect(e.host).toBe('llm.example.com:443')
    expect(e.local).toBe(false)
  })

  it('reports the default route when no address is configured', () => {
    // 没有 api_base 时 LiteLLM 按 provider 类型路由到默认端点。
    const e = modelEndpoint(null, 'openai')
    expect(e.defaultRoute).toBe(true)
    expect(e.local).toBe(false)
  })

  it('treats a local provider type with no address as local', () => {
    // Ollama 的默认端点就在本机（http://localhost:11434）。
    expect(modelEndpoint('', 'ollama').local).toBe(true)
    expect(modelEndpoint(null, 'Ollama').defaultRoute).toBe(false)
  })

  it('judges by the provider type, not by the name the operator gave it', () => {
    // 名字是随便写的。一个叫「本地模型」的 openai provider 照样连的是
    // 厂商 API；一个叫「OpenAI」的 ollama provider 连的是本机。
    // 判定用类型（provider.provider），不是名字（provider.name）。
    expect(modelEndpoint(null, 'openai').local).toBe(false)
    expect(modelEndpoint(null, 'ollama').local).toBe(true)
  })
})

describe('nameCoversModel', () => {
  it('名字里带了模型名 → 不必再说一遍', () => {
    expect(nameCoversModel('本地 Ollama (qwen3:8b)', 'qwen3:8b')).toBe(true)
    expect(nameCoversModel('Qwen3.8-Flash-Next', 'Qwen3.8-Flash-Next')).toBe(true)
  })

  it('忽略大小写 —— 模型名的大小写不该决定它算不算同一个', () => {
    expect(nameCoversModel('本地 (QWEN3:8B)', 'qwen3:8b')).toBe(true)
  })

  it('名字没提模型名 → 要显示', () => {
    expect(nameCoversModel('远端模型', 'Qwen3.8-Flash-Next')).toBe(false)
    expect(nameCoversModel('便宜那套', 'gpt-4o-mini')).toBe(false)
  })

  it('缺一边不算覆盖', () => {
    expect(nameCoversModel('', 'm')).toBe(false)
    expect(nameCoversModel('n', '')).toBe(false)
    expect(nameCoversModel(null, null)).toBe(false)
  })
})
