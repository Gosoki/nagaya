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

/** 分摊面板此刻从哪儿起步：起步规则的 JSON，和离家规则默认剔的人（null ＝ 离家规则不管这一笔） */
export interface SeedState {
  rule: string
  away: string[] | null
}

/**
 * 起步的东西变了，分摊面板要不要整体重来（重来时动过的也清掉）。
 *
 * - 起步规则换了内容（换到一个有自己分法的分类）：重来；
 * - 没动过：跟着重来，屏幕上永远是「现在存下去会是什么样」；
 * - **动过的**，只有「离家规则管不管这一笔」变了、而且切换前后真有人离家，才重来 ——
 *   没人离家时进出伙食什么都没变，先点头像剔掉一个人、再选「伙食」，调好的不许冲回均分
 *   （第九轮就错在这儿：把「管不管」当成换了规则，冲掉时一声不吭，存下去就是三个人平分）；
 * - 动过的，只是离家名单变了（meta 重取时室友刚切了离家、日期挪过谁的入住日）：不动。
 */
export function seedResets(prev: SeedState, next: SeedState, touched: boolean): boolean {
  if (prev.rule !== next.rule) return true
  if (!touched) return true
  const switched = (prev.away === null) !== (next.away === null)
  return switched && Boolean(prev.away?.length || next.away?.length)
}

/**
 * 新记一笔时发上去的分摊规则（D42「屏幕上的和存进去的一样」）。
 *
 * - 人调过：发调过的那份（`edited`）
 * - 没动过、但 `freeze`：把屏幕上正在显示的预览冻结下来发。两种时候要冻：
 *   离家规则管着这一笔 —— 发 null 的话后端按**请求到达那一刻**的离家状态重算，离线草稿隔几天
 *   补交、本机 meta 旧，存下去的就和屏幕上的两样；没选分类、保存时才挂上兜底分类，而那一类
 *   自己有分法（或者正是离家那一类）—— 人看着的是默认分法，后端会换成那一类的
 * - 其余发 null，交给后端按分类默认继承（定额分类的形状不变）
 */
export function newEntryRule(
  kind: string,
  freeze: boolean,
  edited: Record<string, unknown> | null,
  preview: Record<string, unknown> | null,
): Record<string, unknown> | null {
  if (kind === 'settlement') return null
  return edited ?? (freeze ? preview : null)
}
