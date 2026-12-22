/** 记一笔填到一半切走再回来（src/core/keptForm.ts） */
import { beforeEach, expect, it } from 'vitest'

import { dropForm, giveBack, hasForm, keepForm, takeBack, takeForm, type EntryForm } from '../src/core/keptForm'

const form: EntryForm = {
  kind: 'expense', amount: 4476, title: '', categoryId: 7, payers: { expense: 2 }, toMemberId: null, helpBuy: false,
  date: null, splits: { expense: { mode: 'ratio', weights: { '1': 2 } } }, key: { value: 'k', body: '{}' },
}
const MIN = 60_000

beforeEach(dropForm)

it('切走再回来：原样还回去（幂等键也是），只还一次', () => {
  keepForm(form, 1, 0)
  expect(takeForm(1, 29 * MIN)).toEqual(form)
  expect(takeForm(1, 29 * MIN), '记完之后再进来不该又冒出来').toBeNull()
})

it('隔了半小时以上：不还，也不再拦着换新版', () => {
  keepForm(form, 1, 0)
  expect(hasForm(30 * MIN)).toBe(true)
  expect(hasForm(31 * MIN)).toBe(false)
  expect(takeForm(1, 31 * MIN)).toBeNull()
})

it('换了人登录：上一位的半笔不给他，也不留着', () => {
  keepForm(form, 1, 0)
  expect(takeForm(2, MIN)).toBeNull()
  expect(takeForm(1, MIN)).toBeNull()
})

it('走开之后才知道没记上：人又站在记一笔上了就直接摆给他，不再留一份', () => {
  const got: EntryForm[] = []
  const leave = takeBack((f) => got.push(f) === 1)
  expect(giveBack(form, 1)).toBe(true)
  expect(got).toEqual([form])
  expect(hasForm(), '摆出来了就不该再留着，不然下次进来又冒一遍').toBe(false)
  expect(giveBack({ ...form, amount: 5 }, 1), '那一屏正填着别的：还不回去，得让调用方说一声').toBe(false)
  leave()
  expect(giveBack(form, 1), '人在别处：留着等他回来').toBe(true)
  expect(giveBack({ ...form, amount: 5 }, 1), '已经有半笔等着的不顶掉').toBe(false)
  expect(takeForm(1)?.amount).toBe(4476)
})

it('后挂上的那一屏已经登记了，先走的那一屏再摘，不会把它摘掉', () => {
  const first = takeBack(() => false)
  const second = takeBack(() => true)
  first()
  expect(giveBack(form, 1)).toBe(true)
  second()
})
