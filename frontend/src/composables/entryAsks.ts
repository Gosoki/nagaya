/**
 * 记一笔保存之前「多问一句」的那几条。判据在 core/entryChecks，这里管怎么问。
 * 都只问、默认按钮是「照记」；取消就回表单，填的一个字不动。
 */
import { useQuasar } from 'quasar'
import { useI18n } from 'vue-i18n'

import { api } from 'src/api/client'
import type { Bill, BillTransfer, EntryPayload } from 'src/api/types'
import { payerAbsence, recentTwin, transferDoubt } from 'src/core/entryChecks'
import { shortDate } from 'src/date'
import { formatYen } from 'src/i18n'
import { useLedger } from 'src/stores/ledger'
import { useMeta } from 'src/stores/meta'

export function useEntryAsks() {
  const $q = useQuasar()
  const { t } = useI18n()
  const meta = useMeta()
  const ledger = useLedger()

  /**
   * 问一句、等人答：「照记」→ true，「回去改」（或点框外）→ false。
   * 默认按钮是「照记」—— 这几条都是弱证据（预付、拖了一轮再还、搬走的人回来还钱都正当），
   * 只是让人看一眼，不该把正常的账拦在门外
   */
  function ask(message: string): Promise<boolean> {
    return new Promise((resolve) => {
      $q.dialog({
        title: t('entry.checkTitle'),
        message,
        ok: { label: t('entry.recordAnyway'), unelevated: true, noCaps: true },
        cancel: { label: t('entry.goBackEdit'), flat: true, noCaps: true },
        focus: 'ok',
      })
        .onOk(() => resolve(true))
        .onCancel(() => resolve(false))
    })
  }

  /**
   * 付款人在这笔的日期当天住不住这儿。后端照收：搬走的人那天之后垫的钱，另外两个人要全担 ——
   * 多半是搬走的人自己的手机默认填了自己，或者日期点错了一年。
   * 只管支出 / 收入（帮买存下去也是支出）。**转账不问**：搬走的人回来把最后那笔还清是常事。
   * **固定费不问**：出账时日期统一盖成出账日（D30），月中搬走的人交的房租在结构上必然「不在籍」
   */
  async function payerHereOk(body: EntryPayload): Promise<boolean> {
    if (body.kind === 'settlement') return true
    if (body.category_id != null && meta.categoryById[body.category_id]?.monthly) return true
    const m = meta.byId[body.payer_id]
    const away = m ? payerAbsence(m, body.date) : null
    if (!m || away === null) return true
    const [name, date] = [m.display_name, shortDate(body.date)]
    return ask(
      away === 'left'
        ? t('entry.payerLeft', { name, left: shortDate(m.left_on!), date })
        : t('entry.payerNotYet', { name, joined: shortDate(m.joined_on), date }),
    )
  }

  /**
   * 记一笔转账前的两条核对（帮买不走这儿，账单上「确认已完成」那条路也不走 —— 那边后端在锁里核过）：
   *
   * 1. **刚才是不是有人记过一模一样的**（同一对人、同金额，duplicate_transfer_hours 小时内）。
   *    收款人在账单上点了「确认已完成」、付款人又在这儿记一次，两笔都进账，余额动两倍。
   *    看的是本机的流水（ledger.entries）；离线草稿补交不走这儿 —— 那时问了也没人答。
   * 2. **方向和量级**：照此刻的余额和此刻的方案（现取 /api/balances 和草稿账单 /api/bill；
   *    余额取不到就不问 —— 拿缓存的旧数提示，说的数字可能早就不对了；方案取不到就只看余额）。
   *    付款人是被欠钱的那个、收款人是欠钱的那个、方案里也没有这一对：方向多半记反了；
   *    比付款人此刻欠的、方案里这一对的额（取大的）多出 transfer_check_tolerance 以上：
   *    多打了一个 0，或者是预付。关掉「算最少转账」时照方案付的那几笔不该被问（见 transferDoubt）。
   * 都只问一句，措辞是「方向对吗」而不是「方向错了」：Go 借现金给 Kan 也长这样
   */
  async function transferOk(body: EntryPayload): Promise<boolean> {
    const name = (id: number | null | undefined) => (id == null ? '' : (meta.byId[id]?.display_name ?? String(id)))
    const twin = recentTwin(ledger.entries, {
      payer_id: body.payer_id,
      to_member_id: body.to_member_id ?? null,
      amount_jpy: body.amount_jpy,
    }, meta.setting<number>('duplicate_transfer_hours', 48))
    if (twin) {
      const by = twin.created_by === null ? '' : name(twin.created_by)
      const ok = await ask(
        t('entry.checkTwin', {
          by: by || t('entry.someone'),
          from: name(twin.payer_id),
          to: name(twin.to_member_id),
          amount: formatYen(twin.amount_jpy),
          date: shortDate(twin.date),
        }),
      )
      if (!ok) return false
    }
    // 明知断网就别去取（取不到也要等它报错）：这一笔马上要转成离线草稿，别挡着它
    if (typeof navigator !== 'undefined' && navigator.onLine === false) return true
    let balances: Record<string, number>
    let plan: BillTransfer[]
    try {
      const [bal, draft] = await Promise.all([
        api.get<{ balances: Record<string, number> }>('/api/balances'),
        // 草稿账单的 transfers 就是「此刻方案」（全部流水、按此刻的「算最少转账」设置算）
        api.get<Bill>('/api/bill').catch(() => null),
      ])
      balances = bal.balances
      plan = draft?.transfers ?? []
    } catch {
      return true
    }
    const toId = body.to_member_id ?? -1
    const doubt = transferDoubt(
      balances,
      body.payer_id,
      toId,
      body.amount_jpy,
      meta.setting<number>('transfer_check_tolerance', 1000),
      plan.find((x) => x.from_id === body.payer_id && x.to_id === toId)?.amount ?? 0,
    )
    if (!doubt) return true
    const from = name(body.payer_id)
    const to = name(body.to_member_id)
    return ask(
      doubt.kind === 'direction'
        ? t('entry.checkDirection', {
            from,
            to,
            owed: formatYen(doubt.payerOwed),
            owes: formatYen(doubt.toOwes),
            amount: formatYen(body.amount_jpy),
          })
        : t('entry.checkOver', { from, owe: formatYen(doubt.owe), over: formatYen(doubt.over) }),
    )
  }

  return { payerHereOk, transferOk }
}
