import { expect, it } from 'vitest'

import { withTax } from '../src/core/tax'

it('小票上常见的几个：舍去尾数', () => {
  expect(withTax(398, 8, 'floor')).toBe(429)      // 429.84
  expect(withTax(100, 8, 'floor')).toBe(108)
  expect(withTax(198, 10, 'floor')).toBe(217)     // 217.8
})

it('三种尾数：正好整除时谁都不进位，半円四舍五入算进', () => {
  expect(['floor', 'round', 'ceil'].map((r) => withTax(398, 8, r as 'floor'))).toEqual([429, 430, 430])
  expect(['floor', 'round', 'ceil'].map((r) => withTax(105, 10, r as 'floor'))).toEqual([115, 116, 116])  // 115.5
  expect(['floor', 'round', 'ceil'].map((r) => withTax(103, 8, r as 'floor'))).toEqual([111, 111, 112])   // 111.24
  expect(['floor', 'round', 'ceil'].map((r) => withTax(50, 8, r as 'floor'))).toEqual([54, 54, 54])
})

it('浮点会少 1 円的那些：整除的价位一円不差', () => {
  // 1100 × 1.1 在浮点里是 1210.0000000000002，进位那档会变成 1,211
  expect(withTax(1100, 10, 'ceil')).toBe(1210)
  // 175 × 1.16 ＝ 202.99999999999997，舍去那档会变成 202
  expect(withTax(175, 16, 'floor')).toBe(203)
})

it('没有税、空着、金额框的上限', () => {
  expect(withTax(500, 0, 'ceil')).toBe(500)
  expect(withTax(0, 8, 'ceil')).toBe(0)
  expect(withTax(99_999_999, 8, 'floor')).toBe(107_999_998)
})

it('几个一起算：先乘个数再加税，零头只舍一次', () => {
  expect(withTax(398 * 3, 8, 'floor')).toBe(1289)          // 1,289.52；一个一个算是 429 × 3 ＝ 1,287
  expect(withTax(99_999_999 * 999, 10, 'floor')).toBe(109_889_998_901)   // 两格都填满也还在安全整数里
})
