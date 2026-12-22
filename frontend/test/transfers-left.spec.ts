/**
 * 「此刻还该转多少」。审计 flow-1（critical）：实时方案里找不到这一对时，
 * 原来退回成「方案剩余额」—— 已经换了条路结清的那一对，按钮照样亮、大字照样叫人转钱。
 */
import { expect, it } from 'vitest'

import { leftOf, stillOpen, supersededIn } from '../src/core/transfers'

const plan = [
  { from_id: 2, to_id: 1, amount: 10_000 },
  { from_id: 3, to_id: 1, amount: 10_000 },
]

it('实时方案里没有这一对 ＝ 此刻不欠', () => {
  const bill = { settled_paid: [0, 0], live_transfers: [] }
  expect(leftOf(bill, plan[0]!, 0)).toBe(0)
  expect(leftOf(bill, plan[1]!, 1)).toBe(0)
})

it('两头取小：部分还了之后是剩下的，实时欠得更少时按实时', () => {
  const bill = {
    settled_paid: [4_000, 0],
    live_transfers: [
      { from_id: 2, to_id: 1, amount: 9_000 },
      { from_id: 3, to_id: 1, amount: 3_000 },
    ],
  }
  expect(leftOf(bill, plan[0]!, 0)).toBe(6_000)
  expect(leftOf(bill, plan[1]!, 1)).toBe(3_000)
})

it('后端没给实时方案（老缓存）才退回方案剩余额', () => {
  const bill = { settled_paid: [4_000, 0] } as Parameters<typeof leftOf>[0]
  expect(leftOf(bill, plan[0]!, 0)).toBe(6_000)
})

/** 出账后把数改小、照改后的数还清：冻结方案逐行看还差 300，整张其实两清 */
const editedThenPaid = {
  is_draft: false,
  settled: true,
  transfers: plan,
  settled_transfers: [false, true],
  settled_paid: [9_700, 10_000],
  live_transfers: [{ from_id: 2, to_id: 1, amount: 5_000 }],   // 后来的账又欠了，和这张无关
  live_closing: { '1': 5_000, '2': -5_000, '3': 0 },
}

it('整张结清了：一行都不该再叫人转钱，也不用说「在别处结掉了」', () => {
  expect(leftOf(editedThenPaid, plan[0]!, 0)).toBe(0)
  expect(supersededIn(editedThenPaid)).toBe(false)
  expect(stillOpen(editedThenPaid, { member_id: 2, closing: -10_000 })).toBe(false)
})

it('没结清、但有一对的钱绕别的路结掉了：要说一句', () => {
  const b = { ...editedThenPaid, settled: false, settled_paid: [0, 0], live_transfers: [plan[1]!] }
  expect(supersededIn(b)).toBe(true)
})

it('每人那一行还作不作数是逐人看的：乙转完了是「当时应付」，丙没转的还亮着', () => {
  const b = {
    ...editedThenPaid,
    settled: false,
    settled_transfers: [true, false],
    settled_paid: [10_000, 0],
    live_transfers: [plan[1]!],
    live_closing: { '1': 10_000, '2': 0, '3': -10_000, '4': 0 },
  }
  expect(stillOpen(b, { member_id: 2, closing: -10_000 })).toBe(false)
  expect(stillOpen(b, { member_id: 3, closing: -10_000 })).toBe(true)
  expect(stillOpen(b, { member_id: 1, closing: 20_000 }), '还有一笔没收到').toBe(true)
  expect(stillOpen(b, { member_id: 4, closing: -50 }), '方案里没有他，实时也不欠').toBe(false)
  expect(stillOpen({ ...b, is_draft: true }, { member_id: 2, closing: -10_000 }), '草稿的数就是此刻的').toBe(true)
})
