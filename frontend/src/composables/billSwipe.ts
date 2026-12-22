/**
 * 账单两页左右滑。**翻的是状态，不是地址** —— 两页共用 /bill 一个地址。
 *
 * 首尾相接：到头了再划就绕回去。两页之间来回看是常态，
 * 划不动会让人以为卡住了。
 */
import { useBills, type BillTab } from 'src/stores/bills'

/**
 * 从屏幕左边缘起手的右滑是 iPhone 的「返回」，系统自己会接。这边再翻一次页签的话，
 * 人是返回了，页签也被翻走了 —— 下次进来停在另一页上。
 * Quasar 给的是手指此刻的位置和走了多远（不带正负），起手的地方得减回去
 */
const EDGE_PX = 24
export function fromLeftEdge(g: { direction?: string; distance?: { x?: number }; evt?: Event }): boolean {
  const touch = (g.evt as TouchEvent | undefined)?.changedTouches?.[0]
  return g.direction === 'right' && touch !== undefined && touch.clientX - (g.distance?.x ?? 0) <= EDGE_PX
}

const TABS: BillTab[] = ['draft', 'current']

export function useBillSwipe() {
  const bills = useBills()
  return (g: Parameters<typeof fromLeftEdge>[0]) => {
    if (fromLeftEdge(g)) return
    const i = TABS.indexOf(bills.tab)
    if (i < 0) return
    const step = g.direction === 'left' ? 1 : -1
    bills.tab = TABS[(i + step + TABS.length) % TABS.length]!
  }
}
