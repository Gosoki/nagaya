/**
 * 流水和备忘的三态：取数中 / 没取到 / 真的没有。
 * 断网时说「还没有账目」是句假话，页面靠 pending 和 lastError 分得清
 */
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useLedger } from '../src/stores/ledger'
import { useMemos } from '../src/stores/memos'

type Reply = { ok: (v: unknown) => void; fail: (e: unknown) => void }
let calls: (Reply & { url: string })[] = []
vi.mock('src/api/client', () => ({
  errorText: (e: Error) => e.message,
  api: { get: (url: string) => new Promise((ok, fail) => calls.push({ url, ok, fail })) },
}))
const replyAll = (how: (r: Reply) => void) => calls.splice(0).forEach(how)

beforeEach(() => {
  setActivePinia(createPinia())
  calls = []
})

for (const [name, open] of [
  ['流水', () => { const s = useLedger(); return { s, load: s.refresh } }],
  ['备忘', () => { const s = useMemos(); return { s, load: s.load } }],
] as const) {
  describe(name, () => {
    it('取数中 → 没取到 → 重试成功，报错跟着消失', async () => {
      const { s, load } = open()
      const first = load()
      expect(s.pending).toBe(1)
      replyAll((r) => r.fail(new Error('连不上')))
      await expect(first).rejects.toThrow('连不上')
      expect([s.pending, s.lastError]).toEqual([0, '连不上'])

      const again = load()
      replyAll((r) => r.ok([]))
      await again
      expect([s.pending, s.lastError]).toEqual([0, null])
    })

    it('旧的那一发晚失败，不盖掉新的那发的成功', async () => {
      const { s, load } = open()
      const old = load().catch(() => {})
      const stale = calls.splice(0)
      const fresh = load()
      replyAll((r) => r.ok([]))
      // 单子列表是两发共用的一份请求：流水要等它也回来
      stale.filter((r) => r.url === '/api/statements').forEach((r) => r.ok([]))
      await fresh
      stale.forEach((r) => r.fail(new Error('超时')))
      await old
      expect([s.pending, s.lastError]).toEqual([0, null])
    })
  })
}

it('单独取某张账单：后点的那张算数，先点的晚回来不盖它', async () => {
  const ledger = useLedger()
  const a = ledger.loadStatement(1)
  const b = ledger.loadStatement(2)
  calls[1]!.ok([{ id: 20 }])
  calls[0]!.ok([{ id: 10 }])
  await Promise.all([a, b])
  expect(ledger.ofStatement).toEqual({ id: 2, entries: [{ id: 20 }] })
})
