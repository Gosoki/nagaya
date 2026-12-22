/**
 * 账单上「其他开销」按分类收拢时，一笔账归哪一类。和后端 bill.spending 的 key 是同一套：
 * 合计以后端为准，这里只决定点开那一类时列哪几笔。
 */
import type { Entry } from 'src/api/types'
import { helpBuyFor } from 'src/core/helpBuy'

export function spendingKey(e: Pick<Entry, 'kind' | 'payer_id' | 'shares' | 'category_id'>): string {
  if (e.kind === 'income') return 'income'
  if (helpBuyFor(e) !== null) return 'help'
  return e.category_id === null ? 'none' : `c${e.category_id}`
}

/**
 * 「其他开销」哪几类展开着：点进一笔看完返回，还得停在原来那一行、那一类还开着。
 * 按单子分开记（草稿记在 'draft'），只放内存；换了人登录就从头来
 */
let opened: { member: number | null; bills: Map<string, ReadonlySet<string>> } = { member: null, bills: new Map() }

const billKey = (statementId: number | null): string => (statementId === null ? 'draft' : `st:${statementId}`)

export function openedCats(member: number | null, statementId: number | null): ReadonlySet<string> {
  return (opened.member === member && opened.bills.get(billKey(statementId))) || new Set()
}

export function keepOpenedCats(member: number | null, statementId: number | null, keys: ReadonlySet<string>): void {
  if (opened.member !== member) opened = { member, bills: new Map() }
  opened.bills.set(billKey(statementId), keys)
}

/** 新的在前；同一天按记的先后倒着来 */
export const newestFirst = <T extends Pick<Entry, 'id' | 'date'>>(list: readonly T[]): T[] =>
  [...list].sort((a, b) => b.date.localeCompare(a.date) || b.id - a.id)

/** 按天分组。total 只算支出，和流水的日期头一个口径 */
export function byDay<T extends Pick<Entry, 'id' | 'date' | 'kind' | 'amount_jpy'>>(
  list: readonly T[],
): { date: string; total: number; entries: T[] }[] {
  const days: { date: string; total: number; entries: T[] }[] = []
  for (const e of newestFirst(list)) {
    let day = days[days.length - 1]
    if (day?.date !== e.date) days.push((day = { date: e.date, total: 0, entries: [] }))
    if (e.kind === 'expense') day.total += e.amount_jpy
    day.entries.push(e)
  }
  return days
}
