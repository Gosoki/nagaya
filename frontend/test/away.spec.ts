/**
 * 离家模式的起步规则（src/core/away.ts）。和后端 core/rules.skip_members 是同一条规则：
 * 记一笔那屏的预览按它画，没碰过分摊就存时后端按它那份重算，两边必须一样。
 */
import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

import { awayDropped, awaySeed, newEntryRule, seedResets } from '../src/core/away'
import { seedToRatio } from '../src/core/seed'
import { split } from '../src/core/split'

const keys = ['1', '2', '3']

interface AwayCase {
  name: string
  keys: string[]
  away: string[]
  seed: Record<string, unknown> | null
  amount: number
  payer: string
  remainder_to: 'payer' | 'order' | 'rotate'
  expect: Record<string, number>
}

describe('共享 fixture away_cases.json（和后端 test_ledger 同一份）', () => {
  const here = dirname(fileURLToPath(import.meta.url))
  const cases: AwayCase[] = JSON.parse(
    readFileSync(resolve(here, '../../tests/fixtures/away_cases.json'), 'utf-8'),
  ).cases
  it('用例文件不是空的', () => expect(cases.length).toBeGreaterThan(5))

  for (const c of cases) {
    it(c.name, () => {
      // 和 SplitEditor 的预览同一条链：起步规则 → 剔离家 → 换算成比例 → 分摊；余数规则起步规则自带的优先
      const r = seedToRatio(awaySeed(c.seed, c.keys, c.away), c.keys)
      const remainderTo = ((c.seed?.remainder_to as string | undefined) || c.remainder_to) as AwayCase['remainder_to']
      const got = split(
        { mode: 'ratio', weights: r.weights, adjustments: r.adjustments, remainder_to: remainderTo },
        c.amount,
        { order: c.keys, payer: c.payer, rotateSeed: 0 },
      )
      expect(got).toEqual(c.expect)
    })
  }
})

it('没有规则（全员同权）：离家的人权重 0，别人照旧', () => {
  expect(awaySeed(null, keys, ['3'])).toEqual({ mode: 'ratio', weights: { '1': 1, '2': 1, '3': 0 } })
})

it('没人离家：原样返回', () => {
  const seed = { mode: 'ratio', weights: { '1': 2, '2': 1, '3': 1 } }
  expect(awaySeed(seed, keys, [])).toBe(seed)
})

it('全员都离家：不替人定谁担，原样返回', () => {
  expect(awaySeed(null, keys, ['1', '2', '3'])).toBeNull()
  // 剩下的人本来权重就是 0：剔完也没人担，同样原样返回
  const seed = { mode: 'ratio', weights: { '1': 0, '2': 0, '3': 1 } }
  expect(awaySeed(seed, keys, ['3'])).toBe(seed)
})

it('离家的人的调整额一起去掉，别人的留着；余数规则照带', () => {
  const seed = { mode: 'ratio', weights: { '1': 1, '2': 1, '3': 1 }, adjustments: { '1': 500, '3': -500 }, remainder_to: 'order' }
  expect(awaySeed(seed, keys, ['3'])).toEqual({
    mode: 'ratio', weights: { '1': 1, '2': 1, '3': 0 }, adjustments: { '1': 500 }, remainder_to: 'order',
  })
})

it('老数据里的定额规则不动（后端也不动）', () => {
  const seed = { mode: 'exact', exact: { '1': 100, '2': 100, '3': 100 } }
  expect(awaySeed(seed, keys, ['3'])).toBe(seed)
})

describe('提示里列谁：只列真被剔掉的（awayDropped）', () => {
  it('没有规则、3 离家 → 3', () => {
    expect(awayDropped(null, keys, ['3'])).toEqual(['3'])
  })
  it('剩下的人权重全 0（没剔人）→ 不提示', () => {
    expect(awayDropped({ mode: 'ratio', weights: { '1': 1, '2': 1, '3': 0 } }, keys, ['1', '2'])).toEqual([])
    expect(awayDropped({ mode: 'ratio', weights: { '1': 0, '2': 0, '3': 1 } }, keys, ['3'])).toEqual([])
  })
  it('规则里本来就是 0 的人不算「被剔」', () => {
    expect(awayDropped({ mode: 'ratio', weights: { '1': 2, '2': 1, '3': 0 } }, keys, ['2', '3'])).toEqual(['2'])
  })
  it('定额规则、没人离家 → 不提示', () => {
    expect(awayDropped({ mode: 'exact', exact: { '1': 100, '2': 100, '3': 100 } }, keys, ['3'])).toEqual([])
    expect(awayDropped(null, keys, [])).toEqual([])
  })
})

describe('分摊面板什么时候整体重来（seedResets）', () => {
  const none = 'null'
  const rule = JSON.stringify({ mode: 'ratio', weights: { '1': 1, '2': 1, '3': 2 } })
  it('没人离家：先剔掉一个人，再点「伙食」、从伙食切走、切到收入，调好的都留着', () => {
    expect(seedResets({ rule: none, away: null }, { rule: none, away: [] }, true)).toBe(false)
    expect(seedResets({ rule: none, away: [] }, { rule: none, away: null }, true)).toBe(false)
  })
  it('有人离家：进出伙食时动过的也重来（剔不剔他，两边起步不一样）', () => {
    expect(seedResets({ rule: none, away: null }, { rule: none, away: ['2'] }, true)).toBe(true)
    expect(seedResets({ rule: none, away: ['2'] }, { rule: none, away: null }, true)).toBe(true)
  })
  it('同一类里离家名单变了：动过的不动，没动过的跟着变', () => {
    expect(seedResets({ rule: none, away: ['2'] }, { rule: none, away: ['2', '3'] }, true)).toBe(false)
    expect(seedResets({ rule: none, away: [] }, { rule: none, away: ['2'] }, true)).toBe(false)
    expect(seedResets({ rule: none, away: [] }, { rule: none, away: ['2'] }, false)).toBe(true)
  })
  it('起步规则换了内容：动没动过都重来', () => {
    expect(seedResets({ rule: none, away: null }, { rule, away: null }, true)).toBe(true)
    expect(seedResets({ rule, away: [] }, { rule: none, away: [] }, false)).toBe(true)
  })
})

describe('新记一笔发什么规则（newEntryRule，D42 所见即所存）', () => {
  const preview = { mode: 'ratio', weights: { '1': 1, '2': 1, '3': 0 }, adjustments: {}, remainder_to: 'payer' }
  const edited = { mode: 'ratio', weights: { '1': 2, '2': 1, '3': 1 } }
  it('离家那一类、Zen 离家、没碰分摊：冻结屏幕上的预览（Zen 0）', () => {
    expect(newEntryRule('expense', true, null, null, preview)).toBe(preview)
  })
  it('不是离家那一类、没碰分摊：照旧发 null，交给后端按分类继承', () => {
    expect(newEntryRule('expense', false, null, null, preview)).toBeNull()
    expect(newEntryRule('income', false, null, null, preview)).toBeNull()
  })
  it('人改过分摊：发改过的那份，补兜底分类之后分摊面板重来了也一样', () => {
    expect(newEntryRule('expense', true, edited, null, preview)).toBe(edited)
    expect(newEntryRule('expense', false, edited, null, preview)).toBe(edited)
  })
  it('转账：null', () => {
    expect(newEntryRule('settlement', false, edited, edited, preview)).toBeNull()
  })
})
