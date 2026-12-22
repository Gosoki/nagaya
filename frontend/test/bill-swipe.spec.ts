/**
 * 账单页左右滑的翻页逻辑（未出账 / 已出账）。
 *
 * 只测「从哪页滑到哪页」这件事 —— 手势本身不测：合成的鼠标事件跟真机触摸
 * 走的是 Quasar 里两条不同的代码路径（阈值 50px vs 6px），拿它当验收标准
 * 会得出跟真机不一样的结论。
 */
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'

import { fromLeftEdge, useBillSwipe } from '../src/composables/billSwipe'
import { useBills } from '../src/stores/bills'

type BillTab = 'draft' | 'current'

beforeEach(() => setActivePinia(createPinia()))

function swipeFrom(from: BillTab, direction: 'left' | 'right', detail: number | null = null) {
  const bills = useBills()
  bills.tab = from
  bills.detail = detail
  useBillSwipe()({ direction })
  return bills.tab
}

describe('账单两页左右滑', () => {
  it('往左划＝往后翻一页', () => {
    expect(swipeFrom('draft', 'left')).toBe('current')
  })

  it('往右划＝往前翻一页', () => {
    expect(swipeFrom('current', 'right')).toBe('draft')
  })

  it('首尾相接，一直划得下去', () => {
    expect(swipeFrom('current', 'left')).toBe('draft')
    expect(swipeFrom('draft', 'right')).toBe('current')
  })

  it('正翻着某一张旧账单，照样能划回未出账 —— 旧账单不是一页，是「已出账」里的一张', () => {
    expect(swipeFrom('current', 'right', 3)).toBe('draft')
  })
})

describe('左边缘起手的右滑留给系统的「返回」', () => {
  // clientX 是松手时的位置，distance 不带正负 —— 都按 Quasar 给的来
  const at = (direction: string, clientX: number, x: number) => ({
    direction, distance: { x }, evt: { changedTouches: [{ clientX }] } as unknown as Event,
  })
  it('从 10px 处右滑：不翻', () => {
    const bills = useBills()
    bills.tab = 'current'
    useBillSwipe()(at('right', 110, 100))
    expect(bills.tab).toBe('current')
  })
  it('从中间右滑、从边缘往左滑，都照常翻', () => {
    expect(fromLeftEdge(at('right', 200, 100))).toBe(false)
    expect(fromLeftEdge(at('left', 4, 16))).toBe(false)
  })
})
