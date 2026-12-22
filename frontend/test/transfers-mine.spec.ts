/**
 * 账单头卡「我这期」—— 屏幕上最显眼、也是人照着去转钱的那一行。
 *
 * 历次审计里出事最多的地方：已经还清的人被继续命令转钱（第三轮）、
 * 要转给两个人时第二个人被截掉（第四轮）。每一档都钉一条。
 */
import { describe, expect, it } from 'vitest'

import { effClosing, mineOf, movedIn, supersededIn } from '../src/core/transfers'

// 1 垫了钱，2 和 3 各欠 1 一万
const plan = [
  { from_id: 2, to_id: 1, amount: 10_000 },
  { from_id: 3, to_id: 1, amount: 10_000 },
]
const bill = (over: Record<string, unknown> = {}) =>
  ({
    is_draft: false,
    transfers: plan,
    settled_transfers: [false, false],
    settled_paid: [0, 0],
    live_transfers: plan,
    live_closing: {},
    ...over,
  }) as unknown as Parameters<typeof mineOf>[0] & Parameters<typeof supersededIn>[0]

describe('我这期', () => {
  it('不在这张单子上（后来才搬进来的人翻旧账单）', () => {
    expect(mineOf(bill(), null)).toEqual({ kind: 'notIn' })
  })

  it('只欠一个人：照此刻还剩的说', () => {
    expect(mineOf(bill(), { member_id: 2, closing: -10_000 })).toEqual({ kind: 'pay', to: 1, amount: 10_000 })
  })

  it('还了一半：说剩下的，不说原额', () => {
    const b = bill({ settled_paid: [4_000, 0], live_transfers: [{ from_id: 2, to_id: 1, amount: 6_000 }, plan[1]] })
    expect(mineOf(b, { member_id: 2, closing: -10_000 })).toEqual({ kind: 'pay', to: 1, amount: 6_000 })
  })

  it('已经还清：不许再叫人转一次', () => {
    const b = bill({ settled_paid: [10_000, 0], live_transfers: [plan[1]] })
    expect(mineOf(b, { member_id: 2, closing: -10_000 })).toEqual({ kind: 'settled' })
  })

  it('要收钱：两笔加起来', () => {
    expect(mineOf(bill(), { member_id: 1, closing: 20_000 })).toEqual({ kind: 'receive', amount: 20_000 })
  })

  it('欠两个人：两个都得列出来', () => {
    const two = [
      { from_id: 3, to_id: 1, amount: 5_000 },
      { from_id: 3, to_id: 2, amount: 4_000 },
    ]
    const b = bill({ transfers: two, settled_transfers: [false, false], live_transfers: two })
    expect(mineOf(b, { member_id: 3, closing: -9_000 })).toEqual({
      kind: 'payMany',
      items: [{ to: 1, amount: 5_000 }, { to: 2, amount: 4_000 }],
    })
  })

  it('只欠一个人、同时有人欠我：照单笔那一档', () => {
    const mixed = [
      { from_id: 2, to_id: 1, amount: 5_000 },
      { from_id: 3, to_id: 2, amount: 2_000 },
    ]
    const b = bill({ transfers: mixed, live_transfers: mixed })
    expect(mineOf(b, { member_id: 2, closing: -3_000 })).toEqual({ kind: 'pay', to: 1, amount: 5_000 })
  })

  it('不在方案里、此刻还欠：说此刻的数，但不超过这张单子自己的数', () => {
    const b = bill({ live_closing: { '4': -800 } })
    expect(mineOf(b, { member_id: 4, closing: -500 })).toEqual({ kind: 'owe', amount: 500 })
    const less = bill({ live_closing: { '4': -300 } })
    expect(mineOf(less, { member_id: 4, closing: -500 })).toEqual({ kind: 'owe', amount: 300 })
  })

  it('不在方案里、此刻方向反了：已经两清，不许印「你应付」', () => {
    const b = bill({ live_closing: { '4': 200 } })
    expect(effClosing(b as never, { member_id: 4, closing: -500 })).toBe(0)
    expect(mineOf(b, { member_id: 4, closing: -500 })).toEqual({ kind: 'settled' })
  })
})

describe('方案被后来的账单接手', () => {
  it('有一行永远点不亮了（钱绕别的路结清）', () => {
    expect(supersededIn(bill({ live_transfers: [plan[1]] }))).toBe(true)
  })

  it('还在按方案走的不算；草稿不算', () => {
    expect(supersededIn(bill())).toBe(false)
    expect(supersededIn(bill({ is_draft: true, live_transfers: [] }))).toBe(false)
  })
})

describe('方案里的都转完了，但这张出账后又改过', () => {
  const one = [{ from_id: 2, to_id: 1, amount: 59_918 }]
  /** moved：谁的数从多少变成多少（后端 edited_after_cut.members） */
  const edited = (paid: number, moved: Record<number, [number, number]>, over: Record<string, unknown> = {}) =>
    bill({
      transfers: one,
      settled_paid: [paid],
      live_transfers: [],
      edited_after_cut: {
        count: 1,
        members: Object.entries(moved).map(([id, [was, now]]) => ({ member_id: Number(id), frozen_closing: was, live_closing: now })),
      },
      ...over,
    })

  it('付清之后账被改大：说新增的那一截', () => {
    expect(mineOf(edited(59_918, { 2: [-59_918, -60_918] }), { member_id: 2, closing: -60_918 })).toEqual({ kind: 'owe', amount: 1_000 })
  })

  it('先付一部分、改了账、照按钮点完，剩下的转给了别的人：说剩下的', () => {
    const b = edited(66_209, { 2: [-70_209, -68_209] }, { transfers: [{ from_id: 2, to_id: 1, amount: 70_209 }] })
    expect(mineOf(b, { member_id: 2, closing: -68_209 })).toEqual({ kind: 'owe', amount: 2_000 })
  })

  it('改小了、照改后的数付清：没有差额，还是已结清', () => {
    expect(mineOf(edited(58_209, { 2: [-59_918, -58_209] }), { member_id: 2, closing: -58_209 })).toEqual({ kind: 'settled' })
  })

  it('照原数付清之后账被改小：多付的那一截是我应收的；收钱那边反过来', () => {
    const b = edited(59_918, { 1: [59_918, 58_209], 2: [-59_918, -58_209] })
    expect(mineOf(b, { member_id: 2, closing: -58_209 })).toEqual({ kind: 'receive', amount: 1_709 })
    expect(mineOf(b, { member_id: 1, closing: 58_209 })).toEqual({ kind: 'owe', amount: 1_709 })
  })

  it('往后几期转的钱不算进这张的差额', () => {
    expect(mineOf(edited(109_918, { 2: [-59_918, -60_918] }), { member_id: 2, closing: -60_918 })).toEqual({ kind: 'owe', amount: 1_000 })
    expect(mineOf(edited(109_918, { 2: [-59_918, -58_209] }), { member_id: 2, closing: -58_209 })).toEqual({ kind: 'receive', amount: 1_709 })
  })

  describe('往后的新账不许把它带着跑（BILL-2）', () => {
    // 1 単收两笔：2 吴 59,918、3 甘 10,320
    const two = [
      { from_id: 2, to_id: 1, amount: 59_918 },
      { from_id: 3, to_id: 1, amount: 10_320 },
    ]
    const live = (n: number[]) => ({ transfers: two, settled_transfers: [true, false], live_closing: { '1': n[0], '2': n[1], '3': n[2] } })
    // 什么新账都没有 / 又花了三千 / 又花了三万 / 全还清
    const later = [[600, -300, -300], [1_400, -700, -700], [-20_000, 10_000, 10_000], [20_000, -10_000, -10_000], [0, 0, 0]]

    it('① 钱经第三个人转、改的是别人：没被改到的甘一直是已结清，被改到的只说改动那 100', () => {
      for (const n of later) {
        const b = edited(70_238, { 1: [70_238, 70_338], 2: [-59_918, -60_018] }, { ...live(n), settled: true, settled_paid: [70_238, 0] })
        expect(mineOf(b, { member_id: 3, closing: -10_320 }), `${n}`).toEqual({ kind: 'settled' })
        expect(mineOf(b, { member_id: 2, closing: -60_018 }), `${n}`).toEqual({ kind: 'owe', amount: 100 })
        expect(mineOf(b, { member_id: 1, closing: 70_338 }), `${n}`).toEqual({ kind: 'receive', amount: 100 })
      }
    })

    it('② 按方案付清后改小 900：三个人一直是 300 / 300 / 600', () => {
      for (const n of later) {
        const b = edited(0, { 1: [70_238, 69_638], 2: [-59_918, -59_618], 3: [-10_320, -10_020] }, { ...live(n), settled: true, settled_paid: [59_918, 10_320] })
        expect(mineOf(b, { member_id: 2, closing: -59_618 }), `${n}`).toEqual({ kind: 'receive', amount: 300 })
        expect(mineOf(b, { member_id: 3, closing: -10_020 }), `${n}`).toEqual({ kind: 'receive', amount: 300 })
        expect(mineOf(b, { member_id: 1, closing: 69_638 }), `${n}`).toEqual({ kind: 'owe', amount: 600 })
      }
    })

    it('③ 改大 900、差额也转清了：照样是那 300，不随新账忽有忽无', () => {
      for (const n of later) {
        const b = edited(0, { 1: [70_238, 70_838], 2: [-59_918, -60_218], 3: [-10_320, -10_620] }, { ...live(n), settled: true, settled_paid: [60_218, 10_620] })
        expect(mineOf(b, { member_id: 3, closing: -10_620 }), `${n}`).toEqual({ kind: 'owe', amount: 300 })
        expect(mineOf(b, { member_id: 1, closing: 70_838 }), `${n}`).toEqual({ kind: 'receive', amount: 600 })
      }
    })

    it('方案里没有我、改完才欠上的：此刻还欠照此刻说，被新账冲掉了也还说那 300', () => {
      const row = { member_id: 4, closing: -300 }
      expect(mineOf(edited(0, { 4: [0, -300] }, { live_closing: { '4': -200 } }), row)).toEqual({ kind: 'owe', amount: 200 })
      expect(mineOf(edited(0, { 4: [0, -300] }, { live_closing: { '4': 5_000 } }), row)).toEqual({ kind: 'owe', amount: 300 })
    })
  })

  it('没改过的单子照旧，不拿往后的转账算差额', () => {
    const b = bill({ transfers: one, settled_paid: [109_918], live_transfers: [], live_closing: { '2': 9_000 } })
    expect(mineOf(b, { member_id: 2, closing: -59_918 })).toEqual({ kind: 'settled' })
  })

  it('谁的数变了只认名单上的人', () => {
    const b = { edited_after_cut: { count: 1, members: [{ member_id: 2, frozen_closing: -1, live_closing: -2 }] } } as never
    expect(movedIn(b, { member_id: 2, closing: -2 })).toBe(true)
    expect(movedIn(b, { member_id: 3, closing: -2 })).toBe(false)
    expect(movedIn({ edited_after_cut: null } as never, { member_id: 2, closing: -2 })).toBe(false)
  })
})
