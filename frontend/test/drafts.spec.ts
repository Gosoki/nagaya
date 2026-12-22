/**
 * 离线草稿写不进本机时，不许假装存上了（审计 #64）。
 *
 * 站点存储被整个禁用（iOS「阻止所有 Cookie」）时 setItem 会抛。原来 add() 把异常吞掉、
 * 草稿照样挂进内存里的列表：记一笔那屏提示「没网，先存在本地了」并清空表单，横幅也挂着 ——
 * 可那一笔只活在内存里，PWA 被系统杀掉、或者整页重载换新版之后就没了。
 */
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../src/api/client'
import type { EntryPayload } from '../src/api/types'
import { shouldKeepAsDraft, useDrafts } from '../src/stores/drafts'

vi.mock('src/api/client', () => ({ ApiError: class extends Error {} }))
// 登录人要切得动：普通对象的话 mine 这个 computed 不会跟着重算
const authBox = vi.hoisted(() => ({ v: null as unknown as { me: { id: number } | null } }))
vi.mock('src/stores/auth', async () => {
  const { reactive } = await import('vue')
  authBox.v = reactive({ me: { id: 1 } })
  return { useAuth: () => authBox.v }
})
/** 实际交上去的那几笔（金额） */
const submitted = vi.hoisted(() => [] as number[])
/** 交到这个金额就断网 */
const cutAt = vi.hoisted(() => ({ v: 0 }))
vi.mock('src/stores/ledger', () => ({
  useLedger: () => ({
    create: (p: EntryPayload) => {
      submitted.push(p.amount_jpy)
      if (p.amount_jpy === cutAt.v) return Promise.reject(Object.assign(new ApiError('network', ''), { code: 'network' }))
      return Promise.resolve({ id: 9, ...p, statement_id: null })
    },
  }),
}))

const body: EntryPayload = { kind: 'expense', date: '2026-10-29', amount_jpy: 777, payer_id: 1, client_key: 'k1' }

describe('离线草稿', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    localStorage.removeItem('nagaya.drafts')
    vi.restoreAllMocks()
    authBox.v.me = { id: 1 }
    submitted.length = 0
  })

  it('本机存不进去：add 返回 false，也不留一份只活在内存里的', () => {
    const drafts = useDrafts()
    vi.spyOn(localStorage, 'setItem').mockImplementation(() => {
      throw new Error('SecurityError')
    })
    expect(drafts.add(body, 1)).toBe(false)
    expect(drafts.count, '横幅不该挂着一笔重载就没了的草稿').toBe(0)
    expect(localStorage.getItem('nagaya.drafts')).toBeNull()
  })

  it('存得进去：add 返回 true；单条丢得掉，别的留着', () => {
    const drafts = useDrafts()
    expect(drafts.add(body, 1)).toBe(true)
    expect(drafts.add({ ...body, amount_jpy: 888, client_key: 'k2' }, 1)).toBe(true)
    expect(drafts.count).toBe(2)
    drafts.remove(drafts.mine[0]!.id)
    expect(drafts.mine.map((d) => d.payload.amount_jpy)).toEqual([888])
    expect(JSON.parse(localStorage.getItem('nagaya.drafts')!)).toHaveLength(1)
  })

  it('补交把交上去的那几笔原样还回来（横幅逐笔报「已记下」、给撤销）', async () => {
    const drafts = useDrafts()
    drafts.add(body, 1)
    const { ok, saved } = await drafts.submitAll()
    expect(ok).toBe(1)
    expect(saved.map((e) => e.amount_jpy)).toEqual([777])
    expect(drafts.count).toBe(0)
  })

  it('连不上就停：后面的不再一笔笔等超时，也都算没交上', async () => {
    const drafts = useDrafts()
    for (const [i, n] of [100, 200, 300].entries()) drafts.add({ ...body, amount_jpy: n, client_key: `n${i}` }, 1)
    cutAt.v = 200
    const { ok, offline } = await drafts.submitAll()
    cutAt.v = 0
    expect(submitted).toEqual([100, 200])
    expect({ ok, offline }).toEqual({ ok: 1, offline: 2 })
    expect(drafts.mine.map((d) => d.payload.amount_jpy), '交上的那笔去掉，剩下的都留着').toEqual([200, 300])
  })

  it('谁存的只给谁看、谁补交、谁丢弃；没记名的谁都给看（第四轮 §B-4）', async () => {
    const drafts = useDrafts()
    drafts.add({ ...body, amount_jpy: 100, client_key: 'a' }, 1)
    drafts.add({ ...body, amount_jpy: 200, client_key: 'b' }, 2)
    drafts.add({ ...body, amount_jpy: 300, client_key: 'c' }, null)
    const amounts = () => drafts.mine.map((d) => d.payload.amount_jpy)
    expect(amounts()).toEqual([100, 300])

    authBox.v.me = { id: 2 }
    expect(amounts()).toEqual([200, 300])
    await drafts.submitAll()
    expect(submitted, 'B 不许补交 A 的那笔（账会记成 created_by=B）').toEqual([200, 300])

    authBox.v.me = { id: 1 }
    expect(amounts()).toEqual([100])
    drafts.clear()
    authBox.v.me = { id: 2 }
    expect(amounts()).toEqual([])
    expect(JSON.parse(localStorage.getItem('nagaya.drafts')!)).toHaveLength(0)
  })
})

describe('两个页面同时开着（主屏 PWA ＋ 浏览器标签共用本机存储）', () => {
  const amounts = () =>
    (JSON.parse(localStorage.getItem('nagaya.drafts') ?? '[]') as { payload: EntryPayload }[]).map((d) => d.payload.amount_jpy)
  /** 各开一个页面：两个独立的 pinia，都在「还没有草稿」时初始化 */
  function twoPages() {
    setActivePinia(createPinia())
    const a = useDrafts()
    setActivePinia(createPinia())
    const b = useDrafts()
    return { a, b }
  }

  beforeEach(() => {
    localStorage.removeItem('nagaya.drafts')
    vi.restoreAllMocks()
    authBox.v.me = { id: 1 }
    submitted.length = 0
  })

  it('A 存一笔、B 存一笔：两笔都在', () => {
    const { a, b } = twoPages()
    a.add({ ...body, amount_jpy: 3200, client_key: 'a' }, 1)
    b.add({ ...body, amount_jpy: 980, client_key: 'b' }, 1)
    expect(amounts()).toEqual([3200, 980])
  })

  it('A 交掉 / 丢掉自己的，不连带冲掉 B 刚存、A 还没看到的', () => {
    const { a, b } = twoPages()
    a.add({ ...body, amount_jpy: 500, client_key: 'a' }, 1)
    b.add({ ...body, amount_jpy: 980, client_key: 'b' }, 1)
    a.remove(a.mine[0]!.id)
    expect(amounts()).toEqual([980])

    a.add({ ...body, amount_jpy: 700, client_key: 'c' }, 1)
    b.add({ ...body, amount_jpy: 1200, client_key: 'd' }, 1)
    // A 眼前看到的是 980（add 时顺带读到了）和 700；1200 是 B 刚存的
    a.clear()
    expect(amounts()).toEqual([1200])
  })

  it('别的页面写了，本页的横幅计数跟着变（storage 事件）', () => {
    const target = new EventTarget()
    vi.stubGlobal('window', target)
    try {
      const { a, b } = twoPages()
      b.add({ ...body, amount_jpy: 980, client_key: 'b' }, 1)
      expect(a.count).toBe(0)
      target.dispatchEvent(Object.assign(new Event('storage'), { key: 'nagaya.drafts' }))
      expect(a.count).toBe(1)
    } finally {
      vi.unstubAllGlobals()
    }
  })
})

describe('存一笔失败时转不转存草稿', () => {
  const err = (code: string) => Object.assign(new ApiError(code, code), { code })
  it('连不上、登录过期：转存（401 时后端什么都没写，同一个键补交不会记两遍）', () => {
    expect(shouldKeepAsDraft(err('network'))).toBe(true)
    expect(shouldKeepAsDraft(err('unauthorized'))).toBe(true)
  })
  it('服务器明确拒收的：不转存（D15）', () => {
    for (const code of ['version_conflict', 'bad_request', 'period_closed']) expect(shouldKeepAsDraft(err(code))).toBe(false)
    expect(shouldKeepAsDraft(new Error('x'))).toBe(false)
  })
})
