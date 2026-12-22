/**
 * 备忘里打了没存上的字：切走不丢、网回来补存，但**补存不许盖掉别人这期间改的**，也不许留给下一个人。
 */
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useAuth } from '../src/stores/auth'
import { useMemos } from '../src/stores/memos'
import { useMeta } from '../src/stores/meta'
import { pendingUi } from '../src/unsaved'

type M = { id: number; title: string; body: string }
let server: M[] = []
let cats: { id: number; note: string }[] = []
let offline = false
let gate: Promise<void> | null = null
const patches: [string, Record<string, string>][] = []

vi.mock('src/api/client', () => ({
  errorText: String,
  ApiError: class extends Error {
    constructor(public code: string, message: string, public detail: Record<string, unknown> = {}) { super(message) }
  },
  getToken: () => 't',
  setToken: () => {},
  api: {
    get: async (path: string) => {
      if (offline) throw new Error('network')
      return (path.startsWith('/api/memos') ? server : cats).map((x) => ({ ...x }))
    },
    patch: async (path: string, { was, ...b }: Record<string, string>) => {
      if (offline) throw new Error('network')
      const { ApiError } = (await import('src/api/client')) as unknown as {
        ApiError: new (code: string, message: string, detail?: object) => Error
      }
      const id = Number(path.split('/').pop())
      const row = (path.startsWith('/api/memos') ? server : cats).find((x) => x.id === id) as Record<string, unknown> | undefined
      if (!row) throw new ApiError('not_found', '')
      // 和后端 errors.refuse_stale 同一条规则
      const [field, value] = Object.entries(b)[0]!
      if (was !== undefined && row[field] !== was && row[field] !== value) throw new ApiError('text_changed', '', { now: row[field] })
      patches.push([path, b])
      Object.assign(row, b)
      const saved = { ...row }
      await gate
      return saved
    },
    del: async (path: string) => {
      server = server.filter((x) => x.id !== Number(path.split('/').pop()))
    },
  },
}))

const BODY = 'memo:1:body' as const
let memos: ReturnType<typeof useMemos>

beforeEach(async () => {
  setActivePinia(createPinia())
  server = [{ id: 1, title: '备用钥匙', body: '鞋柜' }]
  cats = [{ id: 3, note: '备注三' }]
  offline = false
  gate = null
  patches.length = 0
  useMeta().categories = cats.map((c) => ({ ...c })) as never
  useAuth().me = { id: 1 } as never
  memos = useMemos()
  await memos.load()
})

/** 断网写一段、失焦，没存上 */
async function writeOffline(key: Parameters<typeof memos.type>[0], text: string) {
  offline = true
  memos.type(key, text)
  await expect(memos.save(key)).rejects.toThrow()
  offline = false
}

describe('没存上的字', () => {
  it.each([[BODY], ['cat:3'], ['memo:1:title']] as const)('%s：留着、记着没存上，网回来补存', async (key) => {
    await writeOffline(key, '断网写的')
    expect(memos.text(key)).toBe('断网写的')
    expect(memos.failed).toBe(1)
    expect(pendingUi(), '整页重载会把它冲掉，得挡着').toBeGreaterThan(0)
    await memos.retry()
    expect(patches).toHaveLength(1)
    expect(memos.failed).toBe(0)
    expect(memos.drafts.size).toBe(0)
    expect(memos.text(key)).toBe('断网写的')
  })

  it('这期间别人改了同一条：不存，两份都摆出来；选「用我写的」才盖', async () => {
    await writeOffline(BODY, '我写的')
    server[0]!.body = '别人写的'
    await memos.retry()
    await memos.save(BODY)                    // 再点进去、失焦，也一样不许盖
    expect(patches).toEqual([])
    expect(memos.text(BODY)).toBe('我写的')
    expect(memos.theirs(BODY)).toBe('别人写的')
    expect(memos.failed).toBe(1)
    await memos.settle(BODY, true)
    expect(server[0]!.body).toBe('我写的')
    expect(memos.theirs(BODY)).toBeNull()
    expect(memos.failed).toBe(0)
  })

  it('选「换成这份」：放掉自己的，不发请求', async () => {
    await writeOffline('cat:3', '我写的')
    cats[0]!.note = '别人写的'
    await memos.retry()
    await memos.settle('cat:3', false)
    expect(memos.text('cat:3')).toBe('别人写的')
    expect(patches).toEqual([])
    expect(memos.failed).toBe(0)
  })

  it('改的是同一条的另一格：不算撞上', async () => {
    await writeOffline(BODY, '我写的')
    server[0]!.title = '备用钥匙（新）'
    await memos.retry()
    expect(server[0]).toMatchObject({ title: '备用钥匙（新）', body: '我写的' })
  })

  it('其实存上了、只是回话没到：不说撞上', async () => {
    await writeOffline(BODY, '我写的')
    server[0]!.body = '我写的'
    await memos.retry()
    expect(memos.theirs(BODY)).toBeNull()
    expect(memos.drafts.size).toBe(0)
  })

  it.each(['重取列表', '补存'])('那一条被别人删了（%s时发现）：不再挂着「没存上」，写的字交还给人', async (how) => {
    await writeOffline(BODY, '我写的')
    server = []
    await (how === '补存' ? memos.retry() : memos.load())
    expect(memos.failed).toBe(0)
    expect(memos.items).toEqual([])
    expect(memos.lost).toEqual([{ name: '备用钥匙', text: '我写的', title: '备用钥匙', body: '我写的' }])
  })

  it('没写过字、或者自己删的：不提', async () => {
    memos.type(BODY, '写了一半')
    await memos.remove(1)
    expect(memos.lost).toEqual([])
    expect(memos.drafts.size).toBe(0)
  })

  it('其实存上了、回话没到，人又接着打：那不是别人改的，接着存', async () => {
    let lose!: () => void
    gate = new Promise((_, no) => (lose = () => no(new Error('network'))))
    memos.type(BODY, '一')
    const first = memos.save(BODY)
    await vi.waitFor(() => expect(server[0]!.body).toBe('一'))
    memos.type(BODY, '一二')
    lose()
    await expect(first).rejects.toThrow()
    gate = null
    await memos.retry()
    expect(server[0]!.body).toBe('一二')
    expect(memos.drafts.size).toBe(0)
  })
})

it('正打着字，别人那份随列表一起来了：失焦不盖', async () => {
  memos.type(BODY, '我正打着')
  server[0]!.body = '别人写的'
  await memos.load()
  await memos.save(BODY)
  expect(patches).toEqual([])
  expect(memos.theirs(BODY)).toBe('别人写的')
})

it('屏上那份是老的、别人早改过了：在线也不盖，两份摆出来', async () => {
  server[0]!.body = '鞋柜，房东新电话 080'
  memos.type(BODY, '鞋柜第二层')
  await memos.save(BODY)
  expect(patches).toEqual([])
  expect(memos.theirs(BODY)).toBe('鞋柜，房东新电话 080')
  expect(memos.failed).toBe(1)
})

it('同一条的名字和内容同时在路上、名字的回话晚到：刚存的内容不许在屏上退回旧字', async () => {
  let open!: () => void
  gate = new Promise((r) => (open = r))
  memos.type('memo:1:title', '钥匙')
  const title = memos.save('memo:1:title')
  await vi.waitFor(() => expect(patches).toHaveLength(1))     // 服务器先处理了名字，回话卡着，里头的内容是旧的
  gate = null
  memos.type(BODY, '鞋柜第二层')
  await memos.save(BODY)
  open()
  await title
  expect(memos.items[0]).toMatchObject({ title: '钥匙', body: '鞋柜第二层' })
  expect(memos.failed).toBe(0)
})

it('连着两次没等到回话：第一次其实存上了，也认得出是自己写的', async () => {
  let lose!: () => void
  gate = new Promise((_, no) => (lose = () => no(new Error('network'))))
  memos.type(BODY, '一')
  const first = memos.save(BODY)
  await vi.waitFor(() => expect(server[0]!.body).toBe('一'))
  lose()
  await expect(first).rejects.toThrow()
  gate = null
  await writeOffline(BODY, '一二')              // 这一发根本没到
  await memos.save(BODY)
  expect(memos.theirs(BODY)).toBeNull()
  expect(server[0]!.body).toBe('一二')
  expect(memos.drafts.size).toBe(0)
})

it('存着的时候接着打、又失焦一次：排着队存，最后一份是新的', async () => {
  let open!: () => void
  gate = new Promise((r) => (open = r))
  memos.type(BODY, '一')
  const first = memos.save(BODY)
  await vi.waitFor(() => expect(patches).toHaveLength(1))
  memos.type(BODY, '一二')
  await memos.save(BODY)
  expect(patches).toHaveLength(1)
  open()
  await first
  expect(patches.map(([, b]) => b.body)).toEqual(['一', '一二'])
  expect(server[0]!.body).toBe('一二')
  expect(memos.drafts.size).toBe(0)
})

describe('换人', () => {
  it('token 过期、还是本人登录：字留着', async () => {
    await writeOffline(BODY, '我写的')
    useAuth().me = null
    useAuth().me = { id: 1 } as never
    expect(memos.text(BODY)).toBe('我写的')
  })

  it('换个人登录：清掉，也不会拿他的身份补存', async () => {
    await writeOffline(BODY, '上一个人写的')
    useAuth().me = null
    useAuth().me = { id: 2 } as never
    expect(memos.text(BODY)).toBe('鞋柜')
    expect(memos.failed).toBe(0)
    await memos.retry()
    expect(patches).toEqual([])
  })
})
