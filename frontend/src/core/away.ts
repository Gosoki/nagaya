/**
 * 离家模式：新记「离家时不算的那一类」（设置 away_category_id，默认伙食）、分摊面板没动过时，
 * 离家的人默认不参与（权重 0、调整额去掉），点头像能加回来。
 *
 * **后端 core/rules.skip_members + services/ledger._away_here 是同一条规则** —— 这里算的是
 * 记一笔那屏的预览，没碰过分摊就存时后端按它那份重算一遍，两边必须一样，改一边要改另一边：
 *   * 只动比例规则（老数据里的定额规则原样不动）；
 *   * 剔完一个参与的人都不剩（全员都离家了）就原样返回，不替人定谁担。
 */
import { seedToRatio } from 'src/core/seed'

export function awaySeed(
  seed: Record<string, unknown> | null,
  keys: string[],
  away: string[],
): Record<string, unknown> | null {
  if (!away.length || ((seed?.mode as string | undefined) ?? 'ratio') === 'exact') return seed
  const r = seedToRatio(seed, keys)
  const weights = Object.fromEntries(keys.map((k) => [k, away.includes(k) ? 0 : (r.weights[k] ?? 0)]))
  if (!Object.values(weights).some((w) => w !== 0)) return seed
  const adjustments = Object.fromEntries(Object.entries(r.adjustments).filter(([k]) => !away.includes(k)))
  return {
    mode: 'ratio',
    weights,
    ...(Object.keys(adjustments).length ? { adjustments } : {}),
    ...(seed?.remainder_to ? { remainder_to: seed.remainder_to } : {}),
  }
}

/**
 * 「XX 离家中，这一类默认不算 TA」该列谁：**真被 awaySeed 从非 0 剔成 0 的那几个**。
 * 按人数判「是不是全员离家」不够 —— 定额规则、剔完剩下的人权重全 0 时 awaySeed 原样返回（没剔人），
 * 规则里本来就是 0 的人也谈不上「被剔」。提示和预览说的必须是同一件事
 */
export function awayDropped(
  seed: Record<string, unknown> | null,
  keys: string[],
  away: string[],
): string[] {
  if (awaySeed(seed, keys, away) === seed) return []
  const before = seedToRatio(seed, keys).weights
  return away.filter((k) => (before[k] ?? 0) !== 0)
}

/**
 * 分摊面板什么时候「整体重来、动过的也清掉」：起步规则换了内容，或者离家规则管不管这一笔变了
 * （null ＝ 不管：改旧账、不是支出、不是离家那一类）。**具体谁离家、谁在籍不进这把钥匙** ——
 * meta 重取时室友刚切了离家、日期挪过谁的入住日，人调好的比例不该被冲回默认
 */
export function seedResetKey(base: Record<string, unknown> | null, away: string[] | null): string {
  return `${JSON.stringify(base ?? null)}|${away !== null}`
}

/**
 * 新记一笔时发上去的分摊规则（D42「屏幕上的和存进去的一样」）。
 *
 * - shown：点保存那一刻、补兜底分类之前，人亲手改过的规则（没动过是 null）。补兜底分类会让
 *   分摊面板按新分类重来，人改过的那份不能被它吞掉
 * - 没动过、离家规则管着这一笔：把屏幕上正在显示的预览（已按本机看到的离家状态剔过人）冻结下来发。
 *   发 null 的话后端按**请求到达那一刻**的离家状态重算 —— 离线草稿隔几天补交、本机 meta 旧，
 *   存下去的就和屏幕上的两样，还一声不吭
 * - 其余照旧发 null，交给后端按分类默认继承（定额分类的形状不变）
 */
export function newEntryRule(
  kind: string,
  awayApplies: boolean,
  shown: Record<string, unknown> | null,
  current: Record<string, unknown> | null,
  preview: Record<string, unknown> | null,
): Record<string, unknown> | null {
  if (kind === 'settlement') return null
  return shown ?? current ?? (awayApplies ? preview : null)
}
