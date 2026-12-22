/**
 * 金额框里打进来的字 → 数字。
 *
 * **全角要先转成半角。** 日文输入法开着时，数字键打出来的是「１２００」，
 * 原来一律 `replace(/\D/g, '')` —— 全角数字不算 \d，整串被吞成空，当 0 处理。
 * 固定费那一格「清空＝删掉这一笔」，于是在已录的行里用输入法改个金额，
 * 一失焦就把那笔账删了。
 */
export function toHalfWidth(text: string): string {
  return text
    .replace(/[０-９]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0xfee0))
    .replace(/[－−ー]/g, '-')
    .replace(/[，、]/g, ',')
}

/** 只留数字（先转半角） */
export function digitsOf(text: string): string {
  return toHalfWidth(text).replace(/\D/g, '')
}

/**
 * 金额框的上限。最长的「99,999,999」正好把那一格占满（见 AmountInput），
 * 一千万円以上基本是多打了一个 0。这是**输入框的防手滑**，不是业务阈值 ——
 * 真正的闸在后端（ledger.MAX_AMOUNT），所以它不进设置表，留成代码常量
 */
export const MAX_YEN = 99_999_999

/** 一串数字补千分位。**前导 0 留着**（「0500」→「0,500」），要不要留由调用方定 */
export const group = (digits: string): string => digits.replace(/\B(?=(\d{3})+$)/g, ',')

/** 金额框里打的字 → 日元整数。超过上限就按上限（框里当场就看得见，不是悄悄截断） */
export function yenOf(text: string): number {
  return Math.min(Number(digitsOf(text) || 0), MAX_YEN)
}

/**
 * 边打边补千分位，**光标留在原来那一位**。
 *
 * 逗号是我们自己插进去的：每敲一下整串重排，浏览器就把光标甩到末尾，想改中间一位的人
 * 第二个字就打错了地方。所以按「光标左边有几个数字」来记，重排之后还落在同一个数字后面。
 * 光标停在逗号后面按退格，删掉的只是那个逗号、马上又被补回来，看着就是没反应 ——
 * 认出「少的只是一个逗号」，替人把逗号前面那一位删掉（`forward`：往后删的那颗 Delete，删后面那位）。
 *
 * **删掉首位，后面的 0 先留着**（`deleting`）：1,000 改 2,000 是先删 1 再打 2，当场整理的话整个框就空了。
 * 接着再打一位、或者离开这一格，才整理成标准写法。
 */
export function regroup(
  raw: string,
  caret: number,
  prev: string,
  forward = false,
  deleting = false,
): { value: number; text: string; caret: number } {
  let digits = digitsOf(raw)
  let left = digitsOf(raw.slice(0, caret)).length
  // 要真是「删」才算：全选 1,000 再粘一个 1000，长度也正好少 1、数字也没变，那不是退格
  if (deleting && digits && raw.length === prev.length - 1 && digits === digitsOf(prev)) {
    const gone = forward ? left : left - 1
    digits = digits.slice(0, gone) + digits.slice(gone + 1)
    left = Math.min(left, gone)
  }
  const value = yenOf(digits)
  const zeros = deleting ? 0 : /^0*/.exec(digits)![0].length
  const text = deleting ? group(digits) : value ? value.toLocaleString('en-US') : ''
  let at = 0
  for (let n = left - zeros; n > 0 && at < text.length; at++) if (text[at] !== ',') n--
  return { value, text, caret: at }
}

/** 金额框的 input 事件：把 `regroup` 的结果写回框里。`prev` 是这一下之前框里的字 */
export function regroupInput(e: Event, prev: string): { value: number; text: string } {
  const el = e.target as HTMLInputElement
  const type = (e as InputEvent).inputType ?? ''
  const next = regroup(el.value, el.selectionStart ?? el.value.length, prev, type === 'deleteContentForward', type.startsWith('delete'))
  el.value = next.text
  // 失焦时输入法也会补一发 compositionend：那时再设光标，Safari 会把焦点拽回来
  if (document.activeElement === el) el.setSelectionRange(next.caret, next.caret)
  return next
}

/** 框里该显示什么：正打着的原文和数值对得上就用原文（可能带前导 0），否则按数值写 */
export const shownYen = (value: number, typed: string): string =>
  typed && yenOf(typed) === value ? typed : value ? value.toLocaleString('en-US') : ''

/**
 * 对话框里手打的金额 → 日元整数，认不出就是 NaN（调用方负责说出来，别静默不记）。
 *
 * 整屏的金额都写成 ¥10,000，照着屏幕打回去是最自然的动作，所以千分位的逗号（和点）
 * 要擦掉；但**别的小数点不当千分位** —— 日元没有小数，「5000.00」原来会被擦成
 * 500,000。整串是「1,234,567 / 1.234.567」这种分组时才擦点。
 * 货币符号（¥ ￥ 円）也擦掉：照抄屏幕上的「¥10,000」原来被说成「没填金额」
 */
export function parseTypedYen(text: string): number {
  const raw = toHalfWidth(text).replace(/[\s．¥￥円]/g, (c) => (c === '．' ? '.' : ''))
  const grouped = /^\d{1,3}([.,]\d{3})+$/.test(raw)
  const plain = /^\d+$/.test(raw.replace(/,/g, ''))
  return grouped || plain ? Number(raw.replace(/[.,]/g, '')) : NaN
}
