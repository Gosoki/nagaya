<!--
  谁给谁：转账方案。自己参与的那几行排在前面 —— 进来就是找自己那一行的。
  .plan / .transfer 是 E2E 的锚点
-->
<template>
  <div class="bill-section plan">
    <q-item dense class="section-head">
      <q-item-section>
        {{
          bill.transfers.length
            ? t('bill.plan', { n: bill.transfers.length })
            : bill.edited_after_cut?.members?.length ? t('bill.planEmptyThen') : t('bill.planEmpty')
        }}
      </q-item-section>
    </q-item>
    <div v-for="r in rows" :key="r.i" class="transfer">
      <div class="pair" aria-hidden="true">
        <MemberAvatar :member-id="r.tr.from_id" size="30px" />
        <q-icon name="arrow_forward" size="14px" class="text-grey-6" />
        <MemberAvatar :member-id="r.tr.to_id" size="30px" />
      </div>
      <div class="who">
        <div class="names ellipsis">{{ nameOf(r.tr.from_id) }} → {{ nameOf(r.tr.to_id) }}</div>
        <div class="tr-amount num" :class="{ over: r.left === 0 }">{{ formatYen(r.tr.amount) }}</div>
        <!-- **进度必须上屏。** 后端一直算着「这一笔已经转过多少」，可它以前
             只送进了对话框的预填值 —— 屏幕上只有一个全额，于是已经还了一半的人
             照着这个数再转一次全额 -->
        <div v-if="noteOf(r.tr, r.i)" class="tr-note num" :class="{ open: r.left > 0 }">{{ noteOf(r.tr, r.i) }}</div>
      </div>
      <!-- 转出方和转入方看到的是同一个「已完成」，记的也是同一笔。
           **跟这笔没关系的人不显示按钮**（D28）：原来对所有人显示，
           Kan 一点就替 Go 确认了收款，而 Go 那边钱还没到。

           **按钮的开关是「此刻还欠不欠」，不是「这是不是最新那张」。**
           出账之后只要有人没照方案走（现金、并单转、经第三人），冻结方案里那一对就再也
           不会走钱，按下去凭空造一笔债。看 leftOf() 之后这种情况按钮自己就不在了，
           而「钱确实还欠着」的旧单子反倒能结账了 -->
      <q-icon
        v-if="!bill.is_draft && (bill.settled_transfers[r.i] || r.left === 0)"
        name="check_circle"
        :class="bill.settled_transfers[r.i] ? 'text-positive' : 'text-grey-5'"
        size="24px"
      />
      <q-btn
        v-else-if="r.mine"
        color="primary"
        no-caps
        unelevated
        padding="10px 14px"
        :loading="busy === r.i"
        :label="t('bill.done')"
        @click="confirmReceived(r.tr, r.i)"
      />
    </div>
    <div v-if="supersededIn(bill)" class="superseded">{{ supersededText }}</div>
  </div>
</template>

<script setup lang="ts">
import { useQuasar } from 'quasar'
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { ApiError, errorText } from 'src/api/client'
import type { Bill, BillTransfer } from 'src/api/types'
import MemberAvatar from 'src/components/MemberAvatar.vue'
import { askTo } from 'src/composables/askButtons'
import { useBillText } from 'src/composables/billText'
import { leftOf as leftOfPlan, supersededIn } from 'src/core/transfers'
import { todayJst } from 'src/date'
import { parseTypedYen } from 'src/digits'
import { formatYen } from 'src/i18n'
import { useAuth } from 'src/stores/auth'
import { useLedger } from 'src/stores/ledger'

/** reload：重取屏幕上这张。要等它回来才放开按钮，所以是个 prop 不是 emit */
const props = defineProps<{ bill: Bill; reload: () => Promise<void> }>()

const { t } = useI18n()
const $q = useQuasar()
const auth = useAuth()
const ledger = useLedger()
const { nameOf } = useBillText()

const busy = ref<number | null>(null)

/** 这一笔**此刻**还该转多少。口径见 src/core/transfers.ts */
const leftOf = (tr: BillTransfer, i: number) => leftOfPlan(props.bill, tr, i)

/** i 是这一行在方案里的下标：settled_transfers / settled_paid 按它对位，排序不能把它弄丢 */
const rows = computed(() => {
  const me = auth.me?.id
  return props.bill.transfers
    .map((tr, i) => ({ tr, i, left: leftOf(tr, i), mine: tr.from_id === me || tr.to_id === me }))
    .sort((a, b) => Number(b.mine) - Number(a.mine))
})

/** 金额底下那行小字：转了多少、还差多少、或者「已经不用转了」 */
function noteOf(tr: BillTransfer, i: number): string {
  const b = props.bill
  if (b.settled_transfers[i]) return ''
  const paid = b.settled_paid?.[i] ?? 0
  const left = leftOf(tr, i)
  if (left === 0) return t('bill.planPairDone')
  if (paid > 0) return t('bill.planProgress', { paid: formatYen(paid), left: formatYen(left) })
  if (left !== tr.amount) return t('bill.planLeft', { left: formatYen(left) })
  return ''
}

/**
 * 方案被接手时那句话。**得带上「那我现在到底欠多少」** ——
 * 只说「去未出账那页」等于把人赶去另一页自己找数字，而那个数这儿就有。
 */
const supersededText = computed(() => {
  const owe = Number(props.bill.live_closing?.[String(auth.me?.id ?? '')] ?? 0)
  return owe < 0
    ? t('bill.planSupersededMine', { amount: formatYen(-owe) })
    : t('bill.planSuperseded')
})

/**
 * 点「已完成」＝记一笔转账。金额可改小，差额自动结转 —— 这就是赊账。
 *
 * 预填的是**还差多少**，不是方案上的全额。原来永远预填全额，而部分还款之后
 * 这一屏一个字都不会变（转账进的是下一张草稿，这张的每人行、方案、结清标记
 * 全由它自己的明细算），于是「我刚才是不是没点上」→ 再按一次确定 → 重复记了
 * 一整笔。屏幕上没有任何地方提示过。
 */
function confirmReceived(tr: BillTransfer, index: number) {
  if (busy.value !== null) return
  const left = leftOf(tr, index)
  const statementId = props.bill.is_draft ? null : props.bill.statement_id
  // 「确定」连点两下，onOk 会跑两遍 —— 第二遍直接丢掉
  let fired = false
  $q.dialog({
    title: t('bill.done'),
    message: t('bill.doneHint', { from: nameOf(tr.from_id), to: nameOf(tr.to_id) }),
    // **不用 type=number**：那样「10,000」会被当成没填，「10.000」会记成 ¥10。
    // 文本框 + 数字键盘，千分位和空格下面自己擦
    prompt: { model: left.toLocaleString('en-US'), type: 'text', inputmode: 'numeric' },
    ...askTo(t('bill.doneOk')),
  }).onOk((value: string) => {
    if (fired) return
    fired = true
    // 千分位、全角、空格怎么认，见 parseTypedYen（「5000.00」那个坑也在那儿）
    const amount = parseTypedYen(String(value))
    if (!Number.isFinite(amount) || amount <= 0) {
      // **不许静默 return。** 对话框已经关了、页面一个字不变，和「刚才没点上」
      // 长得一模一样 —— 而这个函数上面那段注释说的正是那个状态会让人再按一次、
      // 重复记一整笔
      $q.notify({ type: 'warning', message: t('bill.doneNeedAmount'), timeout: 4000 })
      return
    }
    // **比还差的多：再问一次。** 预填的就是还差多少，照方案走的人填的只会 ≤ 它；
    // 多出来的多半是误触多了一位 ——「53,047」后面多按一个 0 成了「53,0470」，
    // parseTypedYen 照样认成 530,470。照记的话余额当场翻向，卡片上只剩一个绿勾，事后看不出来。
    // 不设阈值、不拦：判据就是 amount > left，正常流程一次都碰不到；真要多转（顺手预付）点确定就记
    if (amount > left) {
      busy.value = index          // 第二个框开着时，卡片上那颗按钮别再开出第一个框
      let sure = false            // 第二个框的「确定」连点两下，同样只认第一下
      $q.dialog({
        title: t('bill.done'),
        // 只陈述「比还差的多多少」，不说多出来的变成谁欠谁：left 会被冻结额卡住，同方向又欠了新钱时
        // 多填的只是提前付了下一期；三个人时真超付了，倒过来欠的也常常是第三个人
        message: t('bill.doneOver', {
          amount: formatYen(amount),
          left: formatYen(left),
          over: formatYen(amount - left),
        }),
        ...askTo(t('entry.recordAnyway')),
      })
        .onOk(() => {
          if (sure) return
          sure = true
          void record(tr, amount, left, statementId, index)
        })
        .onCancel(() => {
          busy.value = null
          // 同一个坑：框关了、页面一个字不变，和「刚才没点上」一模一样 —— 说一句这次没记
          $q.notify({ type: 'warning', message: t('bill.doneNotRecorded'), timeout: 4000 })
        })
      return
    }
    void record(tr, amount, left, statementId, index)
  })
}

/** 记下这一笔「已完成」。left 是**打开对话框时**看到的还差多少，后端拿它核（expect_left） */
async function record(tr: BillTransfer, amount: number, left: number, statementId: number | null, index: number) {
  busy.value = index
  try {
    // 转账发生在出账之后，所以它进的是**下一张**草稿 —— 这是对的：
    // 账单是对「出账那一刻」的陈述，之后收到的钱属于下一轮。
    // 但记账的入口留在这张单子上，因为方案就在这儿。
    await ledger.confirmTransfer({
      statement_id: statementId,
      from_id: tr.from_id,
      to_id: tr.to_id,
      amount,
      expect_left: left,
      date: todayJst(),
    })
  } catch (e) {
    // 有人刚记过这一笔（另一方也点了、或者另一台设备）：不重复记，
    // 重取之后把「现在还差多少」说出来
    if (e instanceof ApiError && e.code === 'transfer_changed') {
      await props.reload().catch(() => {})
      const now = Number((e.detail as { left?: number } | undefined)?.left ?? 0)
      $q.notify({
        type: 'warning',
        timeout: 5000,
        message: now > 0 ? t('bill.transferChanged', { left: formatYen(now) }) : t('bill.transferDoneElsewhere'),
      })
    } else {
      $q.notify({ type: 'negative', message: errorText(e) })
    }
    busy.value = null
    return
  }
  // **记上了就是记上了。** 后面那次重取失败（断网）不许报成「没记上」——
  // 那样人会再按一次，又是一笔
  $q.notify({
    type: 'positive',
    timeout: 3000,
    message: t('bill.doneRecorded', {
      from: nameOf(tr.from_id),
      to: nameOf(tr.to_id),
      amount: formatYen(amount),
    }),
  })
  await props.reload().catch(() => {})
  busy.value = null
}
</script>

<style scoped>
.transfer { display: flex; align-items: center; gap: 12px; min-height: 68px; padding: 8px 16px; }
.transfer + .transfer { border-top: 1px solid var(--nagaya-line); }
.pair { display: flex; flex: none; align-items: center; gap: 4px; }
.who { flex: 1; min-width: 0; }
.names { font-size: var(--nagaya-fs-label); line-height: 18px; color: var(--nagaya-ink-2); }
.tr-amount { font-size: var(--nagaya-fs-figure-s); font-weight: 600; line-height: 26px; white-space: nowrap; }
/* 这一行已经没有钱要转了：数字退成中性色，别再像一条待办 */
.tr-amount.over { color: var(--nagaya-ink-2); }
.tr-note { font-size: var(--nagaya-fs-meta); line-height: 16px; color: var(--nagaya-ink-3); }
.tr-note.open { color: var(--nagaya-accent); }
.superseded { padding: 4px 16px 14px; font-size: var(--nagaya-fs-meta); line-height: 1.5; color: var(--nagaya-ink-3); }
</style>
