/** 流水页的纯计算：筛选 ⇄ 地址、搜索、按天分组、合计、怎么分的 */
import { describe, expect, it } from 'vitest'

import type { Entry } from '../src/api/types'
import { byDay, filterOf, matchesFilter, queryOf, searchMatcher, searchText, splitLook, sumsOf } from '../src/core/entryList'

const entry = (over: Partial<Entry>): Entry =>
  ({ id: 1, kind: 'expense', date: '2026-12-01', title: '', note: '', amount_jpy: 300, category_id: 7, payer_id: 1,
     to_member_id: null, statement_id: null, shares: { 1: 100, 2: 100, 3: 100 }, ...over }) as Entry

describe('筛选写在地址里', () => {
  it('写出去再读回来是同一份', () => {
    for (const f of [
      { kind: 'help', category: 7, payer: 2, scope: 'unbilled' },
      { kind: null, category: null, payer: null, scope: 12 },
      { kind: null, category: null, payer: null, scope: null },
    ] as const) expect(filterOf(queryOf(f))).toEqual(f)
  })

  it('固定费面板发出来的链接认得', () => {
    expect(filterOf({ category: '1', unbilled: '1' })).toEqual({ kind: null, category: 1, payer: null, scope: 'unbilled' })
    expect(filterOf({ category: '1', statement: '2' }).scope).toBe(2)
  })

  it('手改坏的地址当没筛，不是筛出一张空表', () => {
    expect(filterOf({ kind: 'foo', category: 'abc', payer: '-1', statement: '0', unbilled: '0' }))
      .toEqual({ kind: null, category: null, payer: null, scope: null })
  })
})

describe('matchesFilter', () => {
  const none = filterOf({})
  const isHelp = (e: Entry) => e.id === 9

  it('筛「支出」包括帮买，筛「帮买」只有帮买', () => {
    const list = [entry({ id: 8 }), entry({ id: 9 }), entry({ id: 10, kind: 'income' })]
    const pick = (kind: 'expense' | 'help') => list.filter((e) => matchesFilter(e, { ...none, kind }, isHelp)).map((e) => e.id)
    expect(pick('expense')).toEqual([8, 9])
    expect(pick('help')).toEqual([9])
  })

  it('本期未出账 / 某张账单，和别的条件取交集', () => {
    const billed = entry({ statement_id: 2, payer_id: 3 })
    expect(matchesFilter(billed, { ...none, scope: 'unbilled' }, isHelp)).toBe(false)
    expect(matchesFilter(billed, { ...none, scope: 2 }, isHelp)).toBe(true)
    expect(matchesFilter(billed, { ...none, scope: 2, payer: 1 }, isHelp)).toBe(false)
  })
})

describe('搜索', () => {
  const text = searchText(['12.11煤气', '', '其他', '単', undefined, 10577])
  const hit = (q: string) => searchMatcher(q)(text)

  it('标题、分类、付款人、金额都搜得到；几个词要都有', () => {
    for (const q of ['煤气', '其他', '単', '10577', '単 煤气', '  煤气 ']) expect(hit(q), q).toBe(true)
    expect(hit('単 房租')).toBe(false)
  })

  it('金额照屏幕上的样子打、全角打，都认', () => {
    for (const q of ['¥10,577', '10,577円', '￥10,577', '１０５７７', '10,5']) expect(hit(q), q).toBe(true)
  })

  it('标题里的日期不当金额拆', () => {
    expect(hit('12.11')).toBe(true)
    expect(hit('1211')).toBe(false)
  })

  it('半角片假名、大小写不挑', () => {
    expect(searchMatcher('ｶﾞｽ')(searchText(['ガス']))).toBe(true)
    expect(searchMatcher('KWH')(searchText(['523kwh']))).toBe(true)
  })

  it('前一样的尾巴和后一样的头不会拼成一个词', () => {
    expect(searchMatcher('他単')(text)).toBe(false)
  })
})

describe('byDay', () => {
  it('新的在前；补记的旧账归到它那天，不管它在列表哪儿', () => {
    const got = byDay([entry({ id: 5, date: '2026-11-30' }), entry({ id: 4, date: '2026-12-02' }), entry({ id: 3, date: '2026-11-30' })])
    expect(got.map((g) => [g.date, g.items.map((e) => e.id)])).toEqual([['2026-12-02', [4]], ['2026-11-30', [5, 3]]])
  })

  it('出过账单的那天没有账也占一组，有账的不重复', () => {
    const got = byDay([entry({ date: '2026-12-02' })], ['2026-12-01', '2026-12-02'])
    expect(got.map((g) => [g.date, g.items.length])).toEqual([['2026-12-02', 1], ['2026-12-01', 0]])
  })
})

describe('sumsOf', () => {
  it('收入不抵支出、转账不算花掉的；我那份各算各的', () => {
    const got = sumsOf([
      entry({ amount_jpy: 300 }),
      entry({ amount_jpy: 500, shares: { 2: 500 } }),
      entry({ kind: 'income', amount_jpy: -900, shares: { 1: -300, 2: -300, 3: -300 } }),
      entry({ kind: 'settlement', amount_jpy: 10_000, shares: { 2: 10_000 } }),
    ], 1)
    expect(got).toEqual({ expense: 800, income: 900, settlement: 10_000, mine: 100, myIncome: 300 })
  })
})

describe('splitLook', () => {
  const home = [1, 2, 3]
  it('除不尽差 1 円还是均分', () => expect(splitLook({ shares: { 1: 34, 2: 33, 3: 33 } }, home)).toEqual([]))
  it('收入（负数）一样认', () => expect(splitLook({ shares: { 1: -3333, 2: -3333, 3: -3333 } }, home)).toEqual([]))
  it('有人没算进来：没有他那一格、或者是 0', () => {
    expect(splitLook({ shares: { 2: 50, 3: 50 } }, home)).toEqual([1])
    expect(splitLook({ shares: { 1: 0, 2: 50, 3: 50 } }, home)).toEqual([1])
  })
  it('那天还没住进来的人不算「没算进来」', () => expect(splitLook({ shares: { 1: 50, 2: 50 } }, [1, 2])).toEqual([]))
  it('分得不一样', () => expect(splitLook({ shares: { 1: 30, 2: 40, 3: 30 } }, home)).toBe('uneven'))
})
