/**
 * 记到一半切走（去账单看一眼、去流水翻一笔），回来接着记。
 *
 * **只放内存**：杀掉重开就是新的一天，不该还摆着昨天没记完的半笔 ——
 * 真要留住的那种（没网）走离线草稿。隔久了也不还：人早忘了那是什么，
 * 按下去就是一笔记错的账。
 */
import type { EntryKind } from 'src/api/types'

type Rule = Record<string, unknown>

export interface EntryForm {
  kind: EntryKind
  amount: number
  title: string
  categoryId: number | null
  /** 每种类型各自点过的付款人；没点过的不写，回来时重新按默认算 */
  payers: Partial<Record<EntryKind, number>>
  toMemberId: number | null
  helpBuy: boolean
  /** null ＝ 停在「今天」上。过了午夜再回来，今天就是新的那天 */
  date: string | null
  /** 支出、收入各自调过的分摊 */
  splits: Partial<Record<EntryKind, Rule | null>>
  /** 幂等键和它对着的内容：刚才那一下要是其实记上了，回来再点一次也不会变成两笔 */
  key: { value: string; body: string }
}

const KEEP_MS = 30 * 60_000

let kept: { form: EntryForm; member: number | null; at: number } | null = null

export function keepForm(form: EntryForm, member: number | null, now = Date.now()): void {
  kept = { form, member, at: now }
}

/** 拿回来，拿一次就没了。隔太久、或者换了人登录，就当没有 */
export function takeForm(member: number | null, now = Date.now()): EntryForm | null {
  const held = kept
  kept = null
  return held && held.member === member && now - held.at <= KEEP_MS ? held.form : null
}

export function dropForm(): void {
  kept = null
}

/** 正开着的那一屏记一笔（空着才肯接，接了返回 true） */
let screen: ((form: EntryForm) => boolean) | null = null

/** 记一笔挂上时登记。返回值是摘掉它的函数（卸载时调） */
export function takeBack(receive: (form: EntryForm) => boolean): () => void {
  screen = receive
  return () => {
    if (screen === receive) screen = null
  }
}

/**
 * 人走开之后才知道没记上（或者撤销了）的那笔，还给他。他已经又站在记一笔上了就直接摆到眼前 ——
 * 只留在这儿的话要等下次进来才看得见，中间再记一笔就被清掉了。
 * 返回 false ＝ 还不回去（那一屏正填着别的，或者另有半笔等着）：调用方得说一声
 */
export function giveBack(form: EntryForm, member: number | null): boolean {
  if (screen) return screen(form)
  if (hasForm()) return false
  keepForm(form, member)
  return true
}

/** 有没有等着还回去的半笔账：换新版要整页重载，有的话先别换（src/update.ts） */
export const hasForm = (now = Date.now()): boolean => kept !== null && now - kept.at <= KEEP_MS
