/**
 * 「其他开销」点开一类列哪几笔。类的合计是后端给的（bill.spending），key 对不上的话
 * 合计写着三千、点开一笔都没有；代买归错类也一样。
 */
import { expect, it } from 'vitest'

import { byDay, keepOpenedCats, openedCats, spendingKey } from '../src/core/spending'

const e = (id: number, date: string, amount_jpy = 100, kind = 'expense') =>
  ({ id, date, amount_jpy, kind }) as Parameters<typeof byDay>[0][number]
const of = (over: object) =>
  spendingKey({ kind: 'expense', payer_id: 1, category_id: 3, shares: { '1': 50, '2': 50 }, ...over } as Parameters<typeof spendingKey>[0])

it('按后端那套 key 归类：收入、代买优先于分类', () => {
  expect(of({})).toBe('c3')
  expect(of({ category_id: null })).toBe('none')
  expect(of({ kind: 'income' })).toBe('income')
  expect(of({ shares: { '1': 0, '2': 100 } }), '全算在别人头上的是代买').toBe('help')
})

it('按天分组：新的在前，同一天后记的在前，收入不进当天合计', () => {
  const days = byDay([e(1, '2026-12-01'), e(4, '2026-12-03', 900, 'income'), e(2, '2026-12-03'), e(3, '2026-12-03', 50)])
  expect(days.map((d) => [d.date, d.total, d.entries.map((x) => x.id)])).toEqual([
    ['2026-12-03', 150, [4, 3, 2]],
    ['2026-12-01', 100, [1]],
  ])
})

it('展开着哪几类：每张单子各记各的，换了人登录就从头来', () => {
  keepOpenedCats(1, null, new Set(['c3']))
  keepOpenedCats(1, 5, new Set(['help']))
  expect([...openedCats(1, null)]).toEqual(['c3'])
  expect([...openedCats(1, 5)]).toEqual(['help'])
  expect([...openedCats(1, 6)]).toEqual([])
  expect([...openedCats(2, null)], '别人的不认').toEqual([])
  keepOpenedCats(2, 6, new Set(['c1']))
  expect([...openedCats(1, null)], '换回来也不还').toEqual([])
})
