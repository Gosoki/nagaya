/**
 * 账单说成人话的那几句：「每人」的应收应付、出账后改过的说明、贴进 LINE 的整份文本。
 * 头卡、每人那块、复制出去的文字用的是同一套词，所以放一处 —— 屏幕上写「当时应付」、
 * 群里那份写「应付」，两边对不上，大家又要问一遍。
 */
import { useI18n } from 'vue-i18n'

import type { Bill, BillRow } from 'src/api/types'
import { movedIn, stillOpen } from 'src/core/transfers'
import { formatYen } from 'src/i18n'
import { isLoopback } from 'src/installGuide'
import { statementLabel } from 'src/statement'
import { useMeta } from 'src/stores/meta'

export function useBillText() {
  const { t } = useI18n()
  const meta = useMeta()

  const nameOf = (id: number) => meta.byId[id]?.display_name ?? String(id)

  /**
   * 「应收 / 应付」那个词。钱已经不欠了的写「当时…」，见 core/transfers 的 stillOpen。
   * edited：这张出账后改过、这个人的数跟着变了 —— 屏上是重算后的数，不是出账那一刻的，写「改后…」
   */
  function closingLabel(n: number, open = true, edited = false): string {
    if (!open && edited) return n > 0 ? t('bill.nowToReceive') : t('bill.nowToPay')
    if (open) return n > 0 ? t('bill.toReceive') : t('bill.toPay')
    return n > 0 ? t('bill.wasToReceive') : t('bill.wasToPay')
  }

  /** 一个人的结余：应收 ¥X / 应付 ¥X / 已结清 */
  const closingText = (n: number, open = true, edited = false): string =>
    n === 0 ? t('bill.settled') : `${closingLabel(n, open, edited)} ${formatYen(Math.abs(n))}`

  /**
   * 「每人」一行由哪几项拼成，带正负号，加起来正好是 closing。0 的不列。
   * 先是带过来的，再是这期的账，最后是转过的钱 —— 展开的竖式照这个次序往下念
   */
  function partsOf(row: BillRow): { key: string; label: string; value: number }[] {
    return [
      { key: 'opening', label: t('bill.carried'), value: row.opening },
      { key: 'paid', label: t('bill.paid'), value: row.paid },
      { key: 'collected', label: t('bill.collected'), value: -row.collected },
      { key: 'owed', label: t('bill.owed'), value: -row.owed },
      { key: 'out', label: t('bill.prepaid'), value: row.transferred_out },
      { key: 'in', label: t('bill.received'), value: -row.transferred_in },
    ].filter((p) => p.value !== 0)
  }

  /**
   * 「出账后改过」那一句。签点开之后的头一句和复制出去的文本是同一句。
   * **合计没变（只改了分摊）时不写「当初 ¥30,000，现在 ¥30,000」** —— 那句话等于什么都没说，
   * 还像是没改；那种时候每个人差了多少另起一行逐人写（见 movedText）
   */
  function editedLine(b: Bill): string {
    const e = b.edited_after_cut
    if (!e) return ''
    if (e.from_earlier) return t('bill.driftedFromEarlier')
    if (e.frozen_total !== null && e.frozen_total === e.live_total) return t('bill.editedAfterCutSame', { n: e.count })
    return t('bill.editedAfterCut', {
      n: e.count,
      frozen: formatYen(e.frozen_total ?? 0),
      live: formatYen(e.live_total),
    })
  }

  /** 逐人「当初 → 现在」一行（复制出去的文本用）。没人变就是空串 */
  function movedText(b: Bill): string {
    const list = (b.edited_after_cut?.members ?? []).map((m) =>
      t('bill.editedMember', { name: nameOf(m.member_id), before: closingText(m.frozen_closing), now: closingText(m.live_closing) }),
    )
    return list.length ? t('bill.editedMembers', { list: list.join('、') }) : ''
  }

  /**
   * 贴进 LINE 的纯文本。在前端拼，所以自动跟随界面语言（SPEC §7.5）。
   * **指名是哪一张**：出账完成那个弹窗里要的是刚出的那张，而屏幕上这时正在重取 ——
   * 原来拿的是屏幕上的视图，取数那几百毫秒里是空串，还照样提示「已复制」
   */
  function textOf(b: Bill): string {
    const lines: string[] = []
    const head = b.is_draft ? t('bill.draft') : statementLabel(b)
    const helped = b.help_total ? `（${t('bill.helpIncluded', { amount: formatYen(b.help_total) })}）` : ''
    lines.push(`【${head}】 ${t('bill.total')} ${formatYen(b.total_expense)}${helped}`)
    if (b.covers_from) lines.push(t('bill.coversRange', { from: b.covers_from, to: b.covers_to }))
    if (!b.is_draft) lines.push(b.settled ? t('bill.settledBadge') : t('bill.unsettled'))
    // 每人明细是**实时**重算的，而发进群里的是出账那一刻的数 —— 这张单子
    // 被改过之后两者必然对不上。屏幕上有那颗「出账后改过」的签，
    // 而复制文本才是「大家手里那份」，不能只有屏幕上有
    if (b.edited_after_cut) {
      const e = b.edited_after_cut
      lines.push(editedLine(b))
      // 合计没变（只改了分摊）：「当初 ¥X，现在 ¥X」那句不写了，改成逐人写结余变成了多少 ——
      // 发进群里的就是这份，而大家要照着转钱的正是每个人那一个数
      const same = !e.from_earlier && e.frozen_total !== null && e.frozen_total === e.live_total
      const moved = same ? movedText(b) : ''
      if (moved) lines.push(moved)
    }
    lines.push('')
    for (const r of b.members) {
      const bits = r.owed ? [`${t('bill.owed')} ${formatYen(r.owed)}`] : []
      if (r.paid) bits.push(`${t('bill.paid')} ${formatYen(r.paid)}`)
      if (r.collected) bits.push(`${t('bill.collected')} ${formatYen(r.collected)}`)
      if (r.transferred_out) bits.push(`${t('bill.prepaid')} ${formatYen(r.transferred_out)}`)
      if (r.transferred_in) bits.push(`${t('bill.received')} ${formatYen(r.transferred_in)}`)
      if (r.opening) bits.push(`${t('bill.carried')} ${formatYen(r.opening)}`)
      lines.push(`${nameOf(r.member_id)}  ${bits.join(' / ')} → ${closingText(r.closing, stillOpen(b, r), movedIn(b, r))}`)
    }
    // 帮买一笔一行：某人的应担为什么多了一块，看这几行就明白
    for (const h of b.help_items ?? []) {
      const what = h.title ? ` ${h.title}` : ''
      lines.push(t('bill.helpLine', { payer: nameOf(h.payer_id), name: nameOf(h.for_id), amount: formatYen(h.amount) }) + what)
    }
    // **不带转账方案**（D39）：发出去的是「大家都要看的那份」—— 这一期花了多少、
    // 每人应担/垫付/该收该付多少。谁给谁转、转了没有，点链接进来看（方案会随后来的
    // 转账和新账变，贴出去的文字不会跟着变，贴旧了反而误导人）
    // 在跑服务的那台电脑上用 localhost 打开时不带链接：贴进群里谁都点不开
    if (!isLoopback(window.location.hostname)) {
      lines.push('')
      lines.push(t('bill.linkLine', { url: linkOf(b) }))
    }
    return lines.join('\n')
  }

  /**
   * 这张账单的地址。出过的单子是 /bill/编号（进来会落在「已出账」那一张上）；
   * 草稿是 /bill?tab=draft（落在「未出账」）。用这台设备现在打开的地址拼 ——
   * 局域网里就是 http://10.0.0.x:8000，和大家装在主屏上的是同一个
   */
  function linkOf(b: Bill): string {
    const base = window.location.origin
    return b.is_draft || b.statement_id === null ? `${base}/bill?tab=draft` : `${base}/bill/${b.statement_id}`
  }

  return { nameOf, closingLabel, closingText, partsOf, editedLine, textOf }
}
