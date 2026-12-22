/**
 * 流水页的纯计算：筛选条件 ⇄ 地址、搜索、按天分组、合计。
 * 五百行一起算，页面每次只跑一遍，行里不再各挂各的 computed
 */
import type { Entry, EntryKind } from 'src/api/types'

/** 「帮买」存下去是一笔支出（见 core/helpBuy），但人找它时当它是单独一种 */
type KindFilter = EntryKind | 'help'
const KINDS: readonly KindFilter[] = ['expense', 'income', 'settlement', 'help']

/** null ＝ 不限。几个条件取交集 */
export interface EntryFilter {
  kind: KindFilter | null
  category: number | null
  payer: number | null
  /** 'unbilled' ＝ 还没出账的，数字 ＝ 那一张账单上的。只从链接带进来 */
  scope: 'unbilled' | number | null
}

const idOf = (v: unknown): number | null => {
  const n = Number(v)
  return Number.isInteger(n) && n > 0 ? n : null
}

/** 地址里写的条件。手改坏了的当没写 */
export function filterOf(query: Record<string, unknown>): EntryFilter {
  return {
    kind: KINDS.find((k) => k === query.kind) ?? null,
    category: idOf(query.category),
    payer: idOf(query.payer),
    scope: query.unbilled === '1' ? 'unbilled' : idOf(query.statement),
  }
}

/** 反过来写回地址，不限的不写 */
export function queryOf(f: EntryFilter): Record<string, string> {
  const q: Record<string, string> = {}
  if (f.kind !== null) q.kind = f.kind
  if (f.category !== null) q.category = String(f.category)
  if (f.payer !== null) q.payer = String(f.payer)
  if (f.scope === 'unbilled') q.unbilled = '1'
  else if (f.scope !== null) q.statement = String(f.scope)
  return q
}

/** 筛「支出」时帮买也在里头：它就是支出，合计要和账单对得上 */
export function matchesFilter(e: Entry, f: EntryFilter, isHelp: (e: Entry) => boolean): boolean {
  return (
    (f.kind === null || (f.kind === 'help' ? isHelp(e) : e.kind === f.kind)) &&
    (f.category === null || e.category_id === f.category) &&
    (f.payer === null || e.payer_id === f.payer) &&
    (f.scope === null || (f.scope === 'unbilled' ? e.statement_id === null : e.statement_id === f.scope))
  )
}

// NFKC：日文输入法打出来的全角数字、半角片假名，都和库里的对得上
const fold = (s: string): string => s.normalize('NFKC').toLowerCase()

/** 一笔账能被搜到的字。一行一样，免得前一样的尾巴和后一样的头拼成一个词 */
export const searchText = (parts: (string | number | undefined)[]): string => fold(parts.filter(Boolean).join('\n'))

/** 空格隔开的几个词都要有。金额照屏幕上的写法打（¥1,833 / 1,833円）也认 */
export function searchMatcher(input: string): (text: string) => boolean {
  const words = fold(input).split(/\s+/).filter(Boolean)
    .map((w) => (/^[+-]?¥?\d[\d,]*円?$/.test(w) ? w.replace(/\D/g, '') : w))
  return (text) => words.every((w) => text.includes(w))
}

/** 按天分组，新的在前。emptyDays：当天没有账也要占一组的日子（出过账单的那天） */
export function byDay(entries: Entry[], emptyDays: Iterable<string> = []): { date: string; items: Entry[] }[] {
  const map = new Map<string, Entry[]>()
  for (const e of entries) {
    const list = map.get(e.date)
    if (list) list.push(e)
    else map.set(e.date, [e])
  }
  for (const d of emptyDays) if (!map.has(d)) map.set(d, [])
  return [...map].sort((a, b) => (a[0] < b[0] ? 1 : -1)).map(([date, items]) => ({ date, items }))
}

/**
 * 一批账的合计。支出、收入、转账各算各的：转账是钱在两个人之间挪，不是花出去的；
 * 收入抵掉一截的话，「这个月花了多少」就不是花掉的数了。收入给正数。
 * mine / myIncome ＝ 我在支出 / 收入里的那一份
 */
export function sumsOf(entries: Entry[], me: number | undefined) {
  const s = { expense: 0, income: 0, settlement: 0, mine: 0, myIncome: 0 }
  for (const e of entries) {
    const share = me === undefined ? 0 : (e.shares[me] ?? 0)
    if (e.kind === 'expense') {
      s.expense += e.amount_jpy
      s.mine += share
    } else if (e.kind === 'income') {
      s.income -= e.amount_jpy
      s.myIncome -= share
    } else s.settlement += e.amount_jpy
  }
  return s
}

/**
 * 怎么分的：'uneven' ＝ 几个人分得不一样；否则是「谁没算进来」（空的 ＝ 全员均分）。
 * household ＝ 那天在籍的人。除不尽时余数落在某个人头上，差 1 円仍然是均分
 */
export function splitLook(e: Pick<Entry, 'shares'>, household: number[]): 'uneven' | number[] {
  const values = Object.values(e.shares).filter((v) => v !== 0)
  if (values.length && Math.max(...values) - Math.min(...values) > 1) return 'uneven'
  return household.filter((id) => !e.shares[id])
}
