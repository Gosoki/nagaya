import { describe, expect, it } from 'vitest'

import { MAX_YEN, digitsOf, parseTypedYen, regroup, shownYen, toHalfWidth, yenOf } from '../src/digits'

it('全角数字不再被吞成空（固定费那格清空＝删账）', () => {
  expect(digitsOf('１２，０００')).toBe('12000')
  expect(digitsOf('¥8,700')).toBe('8700')
})

it('全角减号也认', () => {
  expect(toHalfWidth('－５００')).toBe('-500')
})

it('金额框超过上限就按上限，空的是 0', () => {
  expect(yenOf('1234567890')).toBe(MAX_YEN)
  expect(yenOf('８，７００')).toBe(8700)
  expect(yenOf('')).toBe(0)
})

it('手打金额：千分位擦掉，小数点不当千分位', () => {
  expect(parseTypedYen('1,234,567')).toBe(1234567)
  expect(parseTypedYen('1.234.567')).toBe(1234567)
  expect(parseTypedYen('１２００')).toBe(1200)
  expect(parseTypedYen(' 1 500 ')).toBe(1500)
  expect(parseTypedYen('10000')).toBe(10000)
  expect(parseTypedYen('¥10,000')).toBe(10000)
  expect(parseTypedYen('￥3200')).toBe(3200)
  expect(parseTypedYen('10,000円')).toBe(10000)
  // 日元没有小数：原来「5000.00」会被擦成 500,000
  expect(parseTypedYen('5000.00')).toBeNaN()
  expect(parseTypedYen('abc')).toBeNaN()
})

describe('边打边补千分位，光标留在原位（regroup）', () => {
  /** 「|」是光标。返回重排之后的样子 */
  const type = (before: string, after: string) => {
    const r = regroup(after.replace('|', ''), after.indexOf('|'), before.replace('|', ''))
    return `${r.text.slice(0, r.caret)}|${r.text.slice(r.caret)}`
  }
  /** 退格（forward：往后删的 Delete）：和 type 一样，只是说明这一下是「删」 */
  const del = (before: string, after: string, forward = false) => {
    const r = regroup(after.replace('|', ''), after.indexOf('|'), before.replace('|', ''), forward, true)
    return [`${r.text.slice(0, r.caret)}|${r.text.slice(r.caret)}`, r.value]
  }
  it('中间插一位、删一位', () => {
    expect(type('1|,234', '15|,234')).toBe('15|,234')
    expect(type('12|3', '129|3')).toBe('1,29|3')
    expect(type('1,29|3', '1,2|3')).toBe('12|3')
    expect(type('4,4|76', '4,45|76')).toBe('44,5|76')
  })
  it('停在逗号后面按退格：删掉逗号前那一位，不是没反应', () => {
    expect(del('1,|234', '1|234')).toEqual(['|234', 234])
    expect(del('12,345,|678', '12,345|678')).toEqual(['1,234|,678', 1_234_678])
  })
  it('停在逗号前面按 Delete：删掉逗号后那一位', () => {
    expect(del('1|,234', '1|234', true)).toEqual(['1|34', 134])
  })
  it('全选再粘贴同一个数（小算盘复制出来的不带逗号）：还是那个数，不当成退格', () => {
    expect(type('1,000|', '1000|')).toBe('1,000|')
    expect(type('12,345|', '１２３４５|')).toBe('12,345|')
  })
  it('接着往后打、整串重填、清空', () => {
    expect(type('123|', '1234|')).toBe('1,234|')
    expect(type('1,234', '９８７６５|')).toBe('98,765|')
    expect(type('1|', '|')).toBe('|')
  })
  it('把首位删掉，后面的 0 先留着，再打一位就是改好的数', () => {
    expect(del('1|,000', '|,000')).toEqual(['|000', 0])
    expect(type('|000', '2|000')).toBe('2|,000')
    expect(del('1|0,500', '|0,500')).toEqual(['|0,500', 500])
    expect(type('|0,500', '2|0,500')).toBe('2|0,500')
    expect(del('1,|000', '1|000'), '停在逗号后面退格也是删首位').toEqual(['|000', 0])
    expect(del('1|', '|')).toEqual(['|', 0])
  })
  it('不是删出来的前导 0 照旧整理', () => {
    expect(type('|', '0|')).toBe('|')
    expect(type('|000', '0|000')).toBe('|')
    expect(type('0,|500', '0,1|500')).toBe('1|,500')
  })
  it('框里显示的：原文和数值对得上才用原文', () => {
    expect(shownYen(500, '0,500')).toBe('0,500')
    expect(shownYen(0, '000')).toBe('000')
    expect(shownYen(0, '2,000'), '记完清空了，别还留着上一笔').toBe('')
    expect(shownYen(1234, '')).toBe('1,234')
  })
  it('超过上限按上限', () => {
    expect(regroup('999999999', 9, '99,999,999').value).toBe(MAX_YEN)
  })
})
