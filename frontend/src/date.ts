/**
 * 业务日期一律按**日本时间**算 —— 和后端 models.today_jst 同一条规矩。
 *
 * 不能用 `new Date().toISOString().slice(0, 10)`：那是 UTC。
 * JST 比 UTC 早 9 小时，所以**日本时间 0 点到 9 点之间，UTC 还停在前一天** ——
 * 凌晨记的账会全部落到昨天。真踩过：0 点过几分跑 E2E，新记的那笔日期是昨天，
 * 排序排到了出账那批后面。半夜记账正是这个 App 的高频场景（聚餐散场）。
 *
 * 也不能靠浏览器本地时区：人在国外出差，记的还是这个家的账。
 */
const JST = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Asia/Tokyo',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
})

/** 今天（日本时间），YYYY-MM-DD */
export const todayJst = (): string => JST.format(new Date())

/**
 * 后端给的时间戳是 **naive UTC**（`cut_at` 之类，isoformat 出来不带时区后缀），
 * 取它在日本时间是**哪一天**。
 *
 * 直接 `slice(0, 10)` 截出来的是 UTC 那天：日本时间 0 点到 9 点之间出的账，
 * 截出来会退到前一天。「日期不许选回已出账范围」那条限制会因此松一天，
 * 账目时间线上「出了一次账单」那一行也会挂到错误的日子底下。
 */
export const jstDateOf = (utcTimestamp: string): string =>
  JST.format(new Date(utcTimestamp.endsWith('Z') ? utcTimestamp : `${utcTimestamp}Z`))

/**
 * 屏幕上的日期只有三种写法，都从这儿出：
 *   dayLabel   一天一组的那条头：「今天 / 昨天 / 12月20日 周日」
 *   shortDate  行里的小字：「12/20」
 *   monthLabel 跨月那一条：「2026年11月」
 * 不是今年的才写年份 —— 一屏里反复念「2026」没有用，跨了年不写又会认错
 */
type DateLang = 'zh' | 'ja'

const WEEKDAY: Record<DateLang, string> = { zh: '日一二三四五六', ja: '日月火水木金土' }

/** YYYY-MM-DD 当成一个日历日来算，不掺时区 */
const atUtc = (date: string): Date => new Date(`${date}T00:00:00Z`)

export function dayLabel(date: string, lang: DateLang, today: string = todayJst()): string {
  const away = Math.round((atUtc(today).getTime() - atUtc(date).getTime()) / 86_400_000)
  if (away === 0) return lang === 'ja' ? '今日' : '今天'
  if (away === 1) return lang === 'ja' ? '昨日' : '昨天'
  const [y, m, d] = date.split('-').map(Number) as [number, number, number]
  const year = date.slice(0, 4) === today.slice(0, 4) ? '' : `${y}年`
  const w = WEEKDAY[lang][atUtc(date).getUTCDay()]
  return lang === 'ja' ? `${year}${m}月${d}日(${w})` : `${year}${m}月${d}日 周${w}`
}

export function shortDate(date: string, today: string = todayJst()): string {
  const [y, m, d] = date.split('-') as [string, string, string]
  return y === today.slice(0, 4) ? `${m}/${d}` : `${y}/${m}/${d}`
}

/** `ym` 是 YYYY-MM（给整串日期也行，只看前七位） */
export const monthLabel = (ym: string): string => `${Number(ym.slice(0, 4))}年${Number(ym.slice(5, 7))}月`
