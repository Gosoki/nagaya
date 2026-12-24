/**
 * 左右滑在底栏四格之间切：从哪格划到哪格、什么样的划法才算。
 * 手指真划上去那一段（筛选条让位、起手在输入框里）在 e2e 里验。
 */
import { describe, expect, it } from 'vitest'

import { sectionAfter } from '../src/composables/pageSwipe'

const swipe = (from: string, dx: number, more: { startX?: number; dy?: number; ms?: number } = {}) =>
  sectionAfter(from, { startX: 200, dy: 0, ms: 200, ...more, dx })

describe('左右滑切底栏四格', () => {
  it('往左划去右边那格，往右划回左边那格', () => {
    expect(['add', 'bill', 'entries'].map((n) => swipe(n, -120))).toEqual(['bill', 'entries', 'settings'])
    expect(['settings', 'entries', 'bill'].map((n) => swipe(n, 120))).toEqual(['entries', 'bill', 'add'])
  })

  it('首尾相接，一直划得下去', () => {
    expect(swipe('settings', -120)).toBe('add')
    expect(swipe('add', 120)).toBe('settings')
  })

  it('改一笔账、固定费那屏划不走', () => {
    expect(swipe('entry-edit', -120)).toBeNull()
    expect(swipe('monthly', 120)).toBeNull()
  })

  it('蹭一下、斜着翻页、按住半天才挪开，都不算', () => {
    expect(swipe('bill', -59)).toBeNull()
    expect(swipe('bill', -100, { dy: 51 })).toBeNull()
    expect(swipe('bill', -100, { dy: -49 })).toBe('entries')
    expect(swipe('bill', -100, { ms: 801 })).toBeNull()
  })

  it('左边缘起手的右滑留给系统的「返回」，左滑照常', () => {
    expect(swipe('bill', 120, { startX: 24 })).toBeNull()
    expect(swipe('bill', 120, { startX: 25 })).toBe('add')
    expect(swipe('bill', -80, { startX: 10 })).toBe('entries')
  })
})
