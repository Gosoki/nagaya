/**
 * 发版之后换页撞上旧 chunk：整页重载之前，等写请求落地、**也等固定费面板**（src/unsaved，审计 R9）。
 *
 * 面板失焦存一行撞上 409（量级闸、版本冲突）时，写请求已经落地、计数归零，询问框这才弹出来、
 * 那一行还 dirty。只等写请求的话，正好在框底下整页重载 —— 框和填的数一起没了，
 * 整页卸载也不跑「这几项没存上」那条提示。
 */
import { readFileSync } from 'node:fs'

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

let onError: ((err: unknown, to: { fullPath: string }) => void) | null = null
let writes = 0
let changed: boolean | null = true
let afterEachHook: ((to: { name: string; fullPath: string }, from: unknown, failure?: unknown) => void) | null = null
const applyUpdate = vi.fn()
const notify = vi.fn()

vi.mock('vue-router', () => ({
  createWebHistory: () => ({}),
  createRouter: () => ({
    beforeEach: () => {},
    afterEach: (fn: typeof afterEachHook) => {
      afterEachHook = fn
    },
    onError: (fn: typeof onError) => {
      onError = fn
    },
    currentRoute: { value: { name: 'bill', fullPath: '/bill' } },
  }),
}))
vi.mock('quasar', () => ({ Notify: { create: (o: unknown) => notify(o) } }))
vi.mock('src/i18n', () => ({ i18n: { global: { t: (k: string) => k } } }))
vi.mock('src/update', () => ({ entryChanged: async () => changed, applyUpdateIfReady: (p: string) => applyUpdate(p) }))
const ledger = { search: '' }
vi.mock('src/stores/ledger', () => ({ useLedger: () => ledger }))
vi.mock('src/api/client', () => ({
  getToken: () => 'token',
  setUnauthorizedHandler: () => {},
  pendingWrites: () => writes,
}))

const { holdReload } = await import('../src/unsaved')
const { warmPages } = await import('../src/router/index')

const replace = vi.fn()
const fetched = vi.fn()
const CHUNK = new Error('Failed to fetch dynamically imported module: /assets/BillPage-old.js')

describe('换 chunk 的整页重载：固定费面板没存上就别刷（R9）', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.stubGlobal('location', { replace })
    replace.mockClear()
    notify.mockClear()
    sessionStorage.clear()
    writes = 0
    changed = true
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('写请求都落地了、面板上还有没存上的行（询问框开着）：一直不刷，到点说一句', async () => {
    const release = holdReload(() => true)
    try {
      onError!(CHUNK, { fullPath: '/entries' })
      await vi.advanceTimersByTimeAsync(11_000)
      expect(replace, '在询问框底下整页重载了').not.toHaveBeenCalled()
      expect(notify).toHaveBeenCalledWith(expect.objectContaining({ message: 'common.waitingWrite' }))
    } finally {
      release()
    }
  })

  it('人答完、那一行存上了：照常按点的那一页整页打开', async () => {
    let dirty = true
    const release = holdReload(() => dirty)
    try {
      onError!(CHUNK, { fullPath: '/entries' })
      await vi.advanceTimersByTimeAsync(300)
      expect(replace).not.toHaveBeenCalled()
      dirty = false
      await vi.advanceTimersByTimeAsync(200)
      expect(replace).toHaveBeenCalledWith('/entries')
    } finally {
      release()
    }
  })

  it('摘掉之后（面板卸载了）不再挡着', async () => {
    holdReload(() => true)()
    onError!(CHUNK, { fullPath: '/entries' })
    await vi.advanceTimersByTimeAsync(50)
    expect(replace).toHaveBeenCalledWith('/entries')
  })
})

describe('断网时点过的那一页，网回来之后', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.stubGlobal('location', { replace })
    vi.stubGlobal('document', { querySelector: () => ({ src: 'http://nagaya/assets/index-a1.js' }) })
    vi.stubGlobal('fetch', fetched)
    fetched.mockReset()
    fetched.mockResolvedValue({ text: async () => 'import("./SettingsPage-b2.js"),["assets/SettingsPage-b2.js","assets/SettingsPage-c3.css"]' })
    replace.mockClear()
    notify.mockClear()
    sessionStorage.clear()
    writes = 0
  })
  afterEach(() => {
    vi.useRealTimers()
  })
  type Offer = { message: string; actions: { handler: () => void }[] }

  it('版本没旧：不替人刷，给一条能「重新打开」的提示；点了等写请求落地再开', async () => {
    changed = false
    onError!(CHUNK, { fullPath: '/settings' })
    await vi.advanceTimersByTimeAsync(50)
    expect(replace).not.toHaveBeenCalled()
    const offer = notify.mock.calls[0]![0] as Offer
    expect(offer.message).toBe('common.pageFailed')
    writes = 1
    offer.actions[0]!.handler()
    await vi.advanceTimersByTimeAsync(300)
    expect(replace, '写请求还在路上就整页重载了').not.toHaveBeenCalled()
    writes = 0
    await vi.advanceTimersByTimeAsync(200)
    expect(replace).toHaveBeenCalledWith('/settings')
    // 重开之前各页的文件都绕过缓存重取了一遍（WebKit 会记住那次失败，不重取就是白屏）
    expect(fetched.mock.calls.slice(1).map(([u, o]) => [String(u), o])).toEqual([
      ['http://nagaya/assets/SettingsPage-b2.js', { cache: 'reload' }],
      ['http://nagaya/assets/SettingsPage-c3.css', { cache: 'reload' }],
    ])
  })

  it('点「重新打开」时又断网了：不重开，说一句', async () => {
    changed = false
    onError!(CHUNK, { fullPath: '/settings' })
    await vi.advanceTimersByTimeAsync(50)
    fetched.mockRejectedValue(new TypeError('Load failed'))
    ;(notify.mock.calls[0]![0] as Offer).actions[0]!.handler()
    await vi.advanceTimersByTimeAsync(50)
    expect(replace).not.toHaveBeenCalled()
    expect(notify).toHaveBeenLastCalledWith(expect.objectContaining({ message: 'errors.network' }))
  })

  it('还断着网：只说连不上', async () => {
    changed = null
    onError!(CHUNK, { fullPath: '/settings' })
    await vi.advanceTimersByTimeAsync(50)
    expect(notify).toHaveBeenCalledWith(expect.objectContaining({ message: 'errors.network' }))
  })

  it('自动刷过一次还是不行：不再刷，但要说出来', async () => {
    changed = true
    sessionStorage.setItem('nagaya.reloadedForChunk', '1')
    onError!(CHUNK, { fullPath: '/settings' })
    await vi.advanceTimersByTimeAsync(50)
    expect(replace).not.toHaveBeenCalled()
    expect(notify).toHaveBeenCalledWith(expect.objectContaining({ message: 'common.pageFailed' }))
  })
})

describe('趁有网先把各页取回来', () => {
  const page = (n: string) => `http://nagaya/assets/${n}`
  beforeEach(() => {
    vi.stubGlobal('document', { querySelector: () => ({ src: page('index-a1.js') }) })
    vi.stubGlobal('fetch', fetched)
    fetched.mockReset()
  })
  const asked = () => fetched.mock.calls.map(([u]) => String(u)).filter((u) => !u.includes('index-'))

  it('只 fetch：断在半路就停、不抛；下次从没取到的那个接着取，取过的不再取', async () => {
    const body = { ok: true, text: async () => '["assets/BillPage-w1.js","assets/SettingsPage-w2.js","assets/SettingsPage-w3.css"]' }
    fetched.mockImplementation(async (u: unknown) => {
      if (String(u).includes('SettingsPage')) throw new TypeError('Failed to fetch')
      return body
    })
    await warmPages()
    expect(asked()).toEqual([page('BillPage-w1.js'), page('SettingsPage-w2.js')])

    fetched.mockReset()
    fetched.mockResolvedValue(body)
    await warmPages()
    expect(asked()).toEqual([page('SettingsPage-w2.js'), page('SettingsPage-w3.css')])
    // 不许绕过缓存：绕过的话每次开 app 都重下一遍
    expect(fetched.mock.calls.every(([, o]) => o === undefined)).toBe(true)
  })

  it('外壳里不许拿 import() 预取：失败一次浏览器就记住了，那一页再也点不开', () => {
    const layout = readFileSync(new URL('../src/layouts/MainLayout.vue', import.meta.url), 'utf8')
    expect(layout).toContain('warmPages()')
    expect(layout).not.toMatch(/getRoutes\(|\bimport\(/)
  })
})

describe('切页之后', () => {
  it.each([
    ['entry-edit', '甘'],
    ['monthly', '甘'],
    ['entries', '甘'],
    ['bill', ''],
    ['settings', ''],
    ['login', ''],
  ])('去 %s 之后流水的搜索词是「%s」', (name, left) => {
    ledger.search = '甘'
    afterEachHook!({ name, fullPath: '/x' }, {})
    expect(ledger.search).toBe(left)
  })

  it('没走成（选了「继续改」）：搜索词不清，也不趁机换新版', () => {
    ledger.search = '甘'
    applyUpdate.mockClear()
    afterEachHook!({ name: 'bill', fullPath: '/bill' }, {}, new Error('aborted'))
    expect(ledger.search).toBe('甘')
    expect(applyUpdate).not.toHaveBeenCalled()
  })
})
