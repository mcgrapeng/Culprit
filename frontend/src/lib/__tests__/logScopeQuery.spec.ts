/**
 * 查询语法 × 范围声明的接缝契约：
 * `pod:<name>` / 字段 payload 引号剥离的解析，以及 `buildLogScope` 把一条
 * 组合查询压成范围 token 的方式 —— 读者与模型看到同一句「这些行怎么筛的」。
 */
import { describe, expect, it } from 'vitest'
import { parseLogQuery } from '../logQuery'
import { buildLogScope } from '../logScope'

const clean = { search: '', minSeverity: 0, unknownOnly: false, container: null }
const uuid = '9f2c1a3b-4d5e-4f60-8a7b-0c1d2e3f4a5b'
const uuid2 = '11111111-2222-3333-4444-555555555555'

describe('parseLogQuery — pod 条件与 payload 引号剥离', () => {
  it('pod:<name> 是 pod 条件（小写归一）', () => {
    expect(parseLogQuery('pod:Web-1').terms).toEqual([
      { exclude: false, field: 'pod', value: 'web-1' },
    ])
  })

  it('-pod:<name> 是排除', () => {
    expect(parseLogQuery('-pod:web-1').terms).toEqual([
      { exclude: true, field: 'pod', value: 'web-1' },
    ])
  })

  it('container/trace/pod 的 payload 支持成对双引号剥离', () => {
    expect(parseLogQuery('container:"app"').terms).toEqual([
      { exclude: false, field: 'container', value: 'app' },
    ])
    expect(parseLogQuery(`trace:"${uuid2}"`).terms).toEqual([
      { exclude: false, field: 'trace', value: uuid2 },
    ])
    expect(parseLogQuery('pod:"web 1"').terms).toEqual([
      { exclude: false, field: 'pod', value: 'web 1' },
    ])
  })

  it('trace 引号剥离后才过 TRACE_PAYLOAD_RE；非法载荷回落子串（原样保留）', () => {
    expect(parseLogQuery('trace:"abc"').terms).toEqual([
      { exclude: false, field: 'text', value: 'trace:"abc"' },
    ])
  })

  it('剥完为空的 payload 不算字段条件（回落子串）', () => {
    expect(parseLogQuery('container:""').terms).toEqual([
      { exclude: false, field: 'text', value: 'container:""' },
    ])
    expect(parseLogQuery('pod:""').terms).toEqual([
      { exclude: false, field: 'text', value: 'pod:""' },
    ])
  })

  it('字段条件之外的引号语义不变（"level": 仍是字面量 token）', () => {
    expect(parseLogQuery('"level":').terms).toEqual([
      { exclude: false, field: 'text', value: '"level":' },
    ])
  })
})

describe('buildLogScope — 组合查询的范围声明', () => {
  it('trace 条件从 search 提取为 trace=；剩余词（含排除）拼回 search=', () => {
    const s = buildLogScope({ ...clean, search: `trace:${uuid} timeout -healthz` })
    expect(s).toBe(`trace=${uuid} search="timeout -healthz"`)
    expect(s).toContain('timeout')
    expect(s).toContain('-healthz')
    expect(s).not.toContain('search="trace:')
  })

  it('多个 trace 条件输出多个 trace= token', () => {
    expect(buildLogScope({ ...clean, search: `trace:${uuid2} trace:${uuid}` }))
      .toBe(`trace=${uuid2} trace=${uuid}`)
  })

  it('level:err（minSeverity=0）声明为 level>=error，不再进 search=', () => {
    expect(buildLogScope({ ...clean, search: 'level:err' })).toBe('level>=error')
    expect(buildLogScope({ ...clean, search: 'level:unknown' })).toBe('level=unknown')
  })

  it('芯片级别与 search 内 level 并存时按实际最强过滤档位声明', () => {
    // 实际过滤是 warn+ 且 level:err（rank>=3），真正发出去的是 error+ —— 不能写 level>=warn。
    expect(buildLogScope({ ...clean, minSeverity: 2, search: 'level:err timeout' }))
      .toBe('level>=error search=timeout')
    // unknownOnly 与 level:err 互斥组合时如实声明两层，不谎报
    const u = buildLogScope({ ...clean, unknownOnly: true, search: 'level:err' })
    expect(u).toContain('level=unknown')
    expect(u).toContain('level:')
  })

  it('container 条件输出 container=；与容器芯片相同则不重复', () => {
    expect(buildLogScope({ ...clean, search: 'container:app' })).toBe('container=app')
    expect(buildLogScope({ ...clean, search: 'container:app timeout', container: 'app' }))
      .toBe('container=app search=timeout')
    expect(buildLogScope({ ...clean, search: 'container:app timeout', container: 'sidecar' }))
      .toBe('container=sidecar container=app search=timeout')
  })

  it('pod 条件输出 pod=（含空格加引号），不进 search=', () => {
    expect(buildLogScope({ ...clean, search: 'pod:web-1 error' })).toBe('pod=web-1 search=error')
    expect(buildLogScope({ ...clean, search: 'pod:"web 1"' })).toBe('pod="web 1"')
  })

  it('排除条件保留进 search=（-level / -pod / -trace / -key=value）', () => {
    // -level:debug 归一到档位边界后回写成 -level:info —— 语义同一个下限。
    const s = buildLogScope({ ...clean, search: '-pod:web-1 -level:debug -trace:' + uuid + ' result=success' })
    expect(s).toBe('search="-pod:web-1 -level:info -trace:' + uuid + ' result=success"')
  })

  it('json key=value 条件留在 search=（它不是范围声明的结构化 token）', () => {
    expect(buildLogScope({ ...clean, search: 'result=success' })).toBe('search=result=success')
  })

  it('悬空引号保持旧行为：整串进 search=', () => {
    expect(buildLogScope({ ...clean, minSeverity: 3, search: '"dangling' }))
      .toBe('level>=error search="\\"dangling"')
  })

  it('窗口事实在结构化 token 之后；search= 之前', () => {
    // 窗口事实排在结构化 token（trace= / pod= / container=）之后，但在
    // `search=` 之前 —— 它是范围事实，search= 是「剩下的裸词」。
    expect(buildLogScope({ ...clean, search: `trace:${uuid}`, since: '1h' }))
      .toBe(`trace=${uuid} since=1h`)
    expect(buildLogScope({ ...clean, search: `trace:${uuid} timeout`, since: '1h' }))
      .toBe(`trace=${uuid} since=1h search=timeout`)
  })
})

describe('范围声明 token × parseLogQuery round-trip', () => {
  it('字段 token（level>= / container= / pod= / trace=）粘回搜索框按同语义解析', () => {
    const uuid = '9f2c1a3b-4d5e-4f60-8a7b-0c1d2e3f4a5b'
    const scope = buildLogScope({
      ...clean, minSeverity: 3, container: 'app', search: `pod:web-1 trace:${uuid}`,
    })
    expect(scope).toBe(`level>=error container=app pod=web-1 trace=${uuid}`)
    expect(parseLogQuery(scope).terms).toEqual([
      { exclude: false, field: 'level', rank: 3, unknownOnly: false },
      { exclude: false, field: 'container', value: 'app' },
      { exclude: false, field: 'pod', value: 'web-1' },
      { exclude: false, field: 'trace', value: uuid },
    ])
  })
})
