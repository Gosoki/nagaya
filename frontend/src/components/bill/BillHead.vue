<!--
  头一张卡片：这是哪张单子、**我**要做什么、这一期的三个数。

  **未出账和已出账两页，这一块必须一样高**：两页来回切的时候，下面「本期固定费」
  那块不该上下跳。所以每一行各自钉死行高、一律不折行：
    第一行  单子的名字 ………… 状态签（已结清 / 未结清 / 出账后改过 / 上期结转变了）
    第二行  覆盖的日期 · 笔数
    第三块  一行标签 + 一行 34px 的结论
    第四块  支出 / 收入 / 我这份，「含帮买」「已减收入」那行没有也占着位置
-->
<template>
  <div class="head bill-section">
    <div class="head-top row items-center no-wrap">
      <!-- 出过的单子：名字就是翻页入口。原来「以前」单独占一个页签，
           而「挑某个月」才是常态、「逐张翻」很少 —— 并进来之后
           这一屏永远是一张账单，形状不再变来变去 -->
      <button v-if="!bill.is_draft" class="pick head-title" type="button">
        <span class="ellipsis">{{ statementLabel(bill) }}</span>
        <q-icon name="expand_more" size="20px" class="text-grey-6" />
        <q-menu anchor="bottom left" self="top left" max-height="60vh">
          <q-list separator style="min-width: 260px">
            <q-item
              v-for="st in bills.statements ?? []"
              :key="st.id"
              v-close-popup
              clickable
              :active="st.id === bill.statement_id"
              active-class="picked"
              @click="emit('pick', st.id)"
            >
              <q-item-section>
                <q-item-label>{{ statementLabel(st) }}</q-item-label>
                <q-item-label v-if="st.covers_from" caption>{{ shortRange(st.covers_from, st.covers_to) }}</q-item-label>
              </q-item-section>
              <q-item-section side>
                <div class="text-weight-medium text-grey-9 num">{{ formatYen(st.total_expense) }}</div>
                <span v-if="st.settled" class="chip ok q-mt-xs">{{ t('bill.settledBadge') }}</span>
                <span v-else class="chip warn q-mt-xs">{{ t('bill.unsettled') }}</span>
              </q-item-section>
            </q-item>
          </q-list>
        </q-menu>
      </button>
      <div v-else class="head-title ellipsis">{{ t('bill.draft') }}</div>
      <q-space />
      <!-- 「上期结转」跟着一张已出的账单变了（那张出账后被改过）：草稿页上的数字变了，
           却一句不说、也不指路 —— 而这是打开 App 默认停的那一页。点过去看那张，那儿有完整的说明 -->
      <button
        v-if="bill.opening_drift"
        class="chip warn drift"
        type="button"
        @click="emit('drift', bill.opening_drift.statement_id)"
      >
        <q-icon name="error_outline" size="14px" />
        {{ t('bill.openingDrift') }}
      </button>
      <template v-if="!bill.is_draft">
        <!-- 不锁历史，但改动必须可见：否则下一张的「上期结转」没人解释得清。
             **这颗签是那条规矩在屏幕上的凭证**（复制出去的文本里是整句），点开看全文 -->
        <button v-if="bill.edited_after_cut" class="chip warn edited" type="button" @click="showEdited = true">
          <q-icon name="error_outline" size="14px" />
          {{ t('bill.editedChip') }}
        </button>
        <span v-if="bill.settled" class="chip ok">{{ t('bill.settledBadge') }}</span>
        <span v-else class="chip warn">{{ t('bill.unsettled') }}</span>
      </template>
    </div>
    <!-- 放不下时整项掉到第二行、被裁掉，不会把哪一项截成半截 -->
    <div class="head-meta num">
      <span v-if="bill.covers_from">{{ shortRange(bill.covers_from, bill.covers_to) }}</span>
      <span>{{ t('bill.entryCount', { n: bill.entry_count }) }}</span>
    </div>

    <!-- 自己那笔摆在最显眼处。读账单的人要的就是这一个数字，
         埋在半屏之下的话，他先看到的全是别人的录入框 -->
    <div class="mine" :class="[minePart.tone, { sentence: minePart.sentence }]">
      <div class="mine-label">{{ minePart.label }}</div>
      <!-- 要转给好几个人：一笔一行，两行加起来和一行大字一样高。
           并成一行加省略号的话，第二个人的金额在 375 宽就被截没了 ——
           人照着第一个名字转完钱，就以为这期结清了 -->
      <div v-if="minePart.lines" class="mine-figure lines num">
        <div v-for="(ln, i) in minePart.lines" :key="i" class="ellipsis">{{ ln }}</div>
      </div>
      <div v-else class="mine-figure num ellipsis">{{ minePart.figure }}</div>
    </div>

    <div class="stats num" :class="{ long: longStats }">
      <div>
        <div class="stat-label">{{ t('kind.expense') }}</div>
        <div class="stat-value total">{{ formatYen(bill.total_expense) }}</div>
        <!-- 合计里含着帮人买的钱（口径不变）：说一句，不然那个人的份额为什么多了解释不清 -->
        <div v-if="bill.help_total" class="stat-note help-total">{{ t('bill.helpIncluded', { amount: formatYen(bill.help_total) }) }}</div>
      </div>
      <div>
        <div class="stat-label">{{ t('kind.income') }}</div>
        <div class="stat-value" :class="{ none: !bill.total_income }">
          {{ bill.total_income ? formatYen(Math.abs(bill.total_income)) : '—' }}
        </div>
      </div>
      <div>
        <div class="stat-label">{{ t('bill.myShare') }}</div>
        <div class="stat-value" :class="{ none: !mine }">{{ mine ? formatYen(mine.owed) : '—' }}</div>
        <!-- 流水那页的「我」只算支出，这里分到的收入已经减掉了：说一句，不然两页的数对不上 -->
        <div v-if="mineHasIncome" class="stat-note">{{ t('bill.incomeDeducted') }}</div>
      </div>
    </div>

    <q-dialog v-model="showEdited">
      <q-card style="width: 92vw; max-width: 400px">
        <q-card-section class="row items-center no-wrap q-pb-none">
          <q-icon name="error_outline" size="22px" class="text-warning q-mr-sm" />
          <div class="text-subtitle1 text-weight-medium">{{ t('bill.editedChip') }}</div>
        </q-card-section>
        <q-card-section>{{ editedLine(bill) }}</q-card-section>
        <!-- 只给件数和合计说不清事：只改了分摊时合计一分不差，可每个人的结余都变了。
             **谁受影响、差多少**逐人写出来（一样的不列） -->
        <q-card-section v-if="moved.length" class="q-pt-none">
          <div class="text-caption text-grey-7">{{ t('bill.editedMembersTitle') }}</div>
          <div v-for="m in moved" :key="m.member_id" class="edited-member num">
            {{ t('bill.editedMember', { name: nameOf(m.member_id), before: closingText(m.frozen_closing), now: closingText(m.live_closing) }) }}
          </div>
        </q-card-section>
        <!-- 改了哪几笔、谁改的。点进去就是那一笔 -->
        <q-list v-if="editedEntries.length" separator class="edited-entries">
          <q-item v-for="x in editedEntries" :key="x.id" v-close-popup clickable @click="emit('edit', x.id, x.category_id)">
            <q-item-section>
              <q-item-label>{{ x.label }}</q-item-label>
              <q-item-label v-if="x.by" caption>{{ x.by }}</q-item-label>
            </q-item-section>
            <q-item-section side class="text-grey-9 num">{{ x.change }}</q-item-section>
            <q-item-section side><q-icon name="chevron_right" color="grey-5" size="18px" /></q-item-section>
          </q-item>
        </q-list>
        <!-- 更早那张被改了、这张跟着漂：说出是哪张，点过去看。查不出来就只留上面那句笼统的，不瞎指 -->
        <q-card-section v-if="editedSources.length">
          <div class="text-caption text-grey-7">{{ t('bill.editedSources') }}</div>
          <button
            v-for="s in editedSources"
            :key="s.id"
            v-close-popup
            class="more-link"
            type="button"
            @click="emit('pick', s.id)"
          >{{ s.label }}</button>
        </q-card-section>
        <q-card-actions align="right">
          <q-btn v-close-popup flat no-caps color="primary" :label="t('common.confirm')" />
        </q-card-actions>
      </q-card>
    </q-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import type { Bill, Entry } from 'src/api/types'
import { useBillText } from 'src/composables/billText'
import { useEntryLook } from 'src/composables/entryLook'
import { mineOf, stillOpen } from 'src/core/transfers'
import { todayJst } from 'src/date'
import { formatYen } from 'src/i18n'
import { statementLabel } from 'src/statement'
import { useAuth } from 'src/stores/auth'
import { useBills } from 'src/stores/bills'
import { useMeta } from 'src/stores/meta'

const props = defineProps<{ bill: Bill; entries: Entry[] }>()
const emit = defineEmits<{
  /** 翻到另一张出过的单子 */
  pick: [statementId: number]
  /** 「上期结转变了」：去「已出账」看那一张 */
  drift: [statementId: number]
  edit: [entryId: number, categoryId: number | null]
}>()

const { t } = useI18n()
const auth = useAuth()
const bills = useBills()
const meta = useMeta()
const { nameOf, closingText, editedLine } = useBillText()
const { labelOf } = useEntryLook()

const thisYear = todayJst().slice(0, 4)
const md = (d: string) => d.slice(5).replace('-', '/')
/** 今年的省掉年份（8/30）；两头同一年的旧账单年份只写一次（2025/8/30 〜 9/23）；跨年的照写全 */
function shortRange(from: string, to: string | null): string {
  const end = to ?? from
  const year = from.slice(0, 4)
  const same = year === end.slice(0, 4)
  const full = (d: string) => `${d.slice(0, 4)}/${md(d)}`
  return t('bill.coversRange', {
    from: same && year === thisYear ? md(from) : full(from),
    to: same ? md(end) : full(end),
  })
}

/** 自己在这张账单上的那一行 */
const mine = computed(() => props.bill.members.find((r) => r.member_id === auth.me?.id) ?? null)

/** 有八位数：三个数一起缩一号，375 宽才摆得下（只缩一格会一大一小） */
const longStats = computed(() =>
  [props.bill.total_expense, props.bill.total_income, mine.value?.owed ?? 0].some((n) => Math.abs(n) >= 10_000_000),
)

/** 我分到过收入：「我这份」是减掉它之后的数 */
const mineHasIncome = computed(() => {
  const me = String(auth.me?.id ?? '')
  return props.entries.some((e) => e.kind === 'income' && Boolean(e.shares[me]))
})

/**
 * 屏幕上最重要的那两行：一行标签，一行结论。
 *
 * **它是行动指示，所以按「此刻」说话，不按出账那一刻说话**（见 core/transfers 的 mineOf）：
 * 原来直接印冻结方案里的原额，已经还清的人照样被命令「你要给 Zen ¥9,999」，
 * 他真会再转一次。口径仍然限定在这张单子的方案里：翻七月那张时不该跳出今天的欠款。
 *
 * tone 也在这儿定：结清了是中性色，不能沿用「欠钱」那个红。
 */
type MinePart = {
  label: string
  figure: string
  tone: 'owe' | 'owed' | 'settled'
  /** 结论是一句话不是一个数：字小一号，同一行里放得下 */
  sentence?: boolean
  /** 要转给好几个人时一笔一行 */
  lines?: string[]
}
const minePart = computed<MinePart>((): MinePart => {
  // 判定（此刻欠谁、欠多少）在 core/transfers 的 mineOf，有单测；这里只把它说成人话
  const m = mineOf(props.bill, mine.value)
  // 出账后又改过这张单子，改出来的差额在这张上已经没法结了，它进了后面的账单。
  // 说的是历史：这笔差额后来在哪一期结掉的不一定，所以不写「当前账单」。
  // 不划线：划线读起来像「付过了」
  if ((m.kind === 'owe' || m.kind === 'receive') && mine.value && !stillOpen(props.bill, mine.value)) {
    return { label: t('bill.youSettledLabel'), figure: t('bill.diffMoved', { amount: formatYen(m.amount) }), tone: 'settled', sentence: true }
  }
  switch (m.kind) {
    case 'notIn':
      // 我不在这张单子上（后来才搬进来的人翻旧账单）：这一块照样占着位置，
      // 否则这一页比别的页矮一截，两页来回切时底下整块上下跳
      return { label: t('bill.youSettledLabel'), figure: t('bill.youNotIn'), tone: 'settled', sentence: true }
    case 'settled':
      return { label: t('bill.youSettledLabel'), figure: t('bill.youSettled'), tone: 'settled' }
    case 'pay':
      return { label: t('bill.youPayLabel', { to: nameOf(m.to) }), figure: formatYen(m.amount), tone: 'owe' }
    case 'receive':
      return { label: t('bill.youReceiveLabel'), figure: formatYen(m.amount), tone: 'owed' }
    case 'owe':
      return { label: t('bill.youOweLabel'), figure: formatYen(m.amount), tone: 'owe' }
    case 'payMany':
      // 三个人合租最多欠两个人；万一更多，头两行照印，剩下的看下面的转账方案
      return {
        label: t('bill.youPayListLabel'),
        figure: '',
        lines: m.items.slice(0, 2).map((x) => `${nameOf(x.to)} ${formatYen(x.amount)}`),
        tone: 'owe',
      }
  }
})

const showEdited = ref(false)
/** 签点开之后：谁的结余变了 */
const moved = computed(() => props.bill.edited_after_cut?.members ?? [])
/**
 * 签点开之后：改了哪几笔（金额前后、谁改的），每笔点得进去。
 * 名字和明细列表同一套（这张单子的明细在手就用它，删掉的那笔不在列表里就退回备注 / 分类名）
 */
const editedEntries = computed(() => {
  const list = props.bill.edited_after_cut?.entries ?? []
  const byId = new Map(props.entries.map((e) => [e.id, e]))
  return list.map((x) => {
    const e = byId.get(x.entry_id)
    const label =
      (e ? labelOf(e) : '') ||
      x.title ||
      (x.category_id !== null ? meta.categoryById[x.category_id]?.name : '') ||
      `#${x.entry_id}`
    const now = x.deleted ? t('bill.editedDeleted') : formatYen(x.after_amount ?? 0)
    const change =
      x.before_amount === null
        ? now
        : !x.deleted && x.before_amount === x.after_amount
          ? t('bill.editedSameAmount')
          : `${formatYen(x.before_amount)} → ${now}`
    const by = x.by.length ? t('bill.editedBy', { names: x.by.map(nameOf).join('、') }) : ''
    return { id: x.entry_id, category_id: x.category_id, label, change, by }
  })
})
/** 是哪几张更早的单子出账后被改了（这张因此跟着漂） */
const editedSources = computed(() =>
  (props.bill.edited_after_cut?.sources ?? []).map((id) => ({
    id,
    label: statementLabel(bills.statements?.find((s) => s.id === id)) || `#${id}`,
  })),
)
</script>

<style scoped>
/* 每一行各自钉死行高，两页才一样高（见模板上那段）。骨架屏照着这几个数摆（BillView） */
.head { padding: 14px 16px 12px; }
.head-top { height: 28px; gap: 6px; }
.head-title {
  min-width: 0;
  font-size: var(--nagaya-fs-title);
  font-weight: 600;
  line-height: 28px;
}
/* 标题当按钮用，但看着还得是标题。
   **只中和浏览器给 button 的默认字体族**，别写 `font: inherit` */
.pick {
  position: relative;
  display: inline-flex;
  align-items: center;
  border: none;
  background: none;
  padding: 0;
  font-family: inherit;
  color: inherit;
  cursor: pointer;
}
/* 看着 28 高，手指点得到的是 44 */
.pick::after { content: ''; position: absolute; inset: -8px -8px; }
.head-meta {
  display: flex;
  flex-wrap: wrap;
  height: 20px;
  overflow: hidden;
  font-size: var(--nagaya-fs-label);
  line-height: 20px;
  color: var(--nagaya-ink-3);
}
.head-meta > span { white-space: nowrap; }
.head-meta > span + span::before { content: '·'; margin: 0 6px; }

/* 状态签：绿＝结清，琥珀＝要人注意（未结清、出账后改过） */
.chip {
  position: relative;
  display: inline-flex;
  flex: none;
  align-items: center;
  gap: 3px;
  height: 22px;
  padding: 0 8px;
  border: none;
  border-radius: var(--nagaya-r-pill);
  font-family: inherit;
  font-size: var(--nagaya-fs-meta);
  font-weight: 600;
  white-space: nowrap;
}
.chip.ok { background: color-mix(in srgb, var(--nagaya-pos) 14%, transparent); color: var(--nagaya-pos); }
.chip.warn { background: var(--nagaya-warn-bg); color: var(--nagaya-warn); }
button.chip { cursor: pointer; }
button.chip::after { content: ''; position: absolute; inset: -11px -4px; }

/* 自己那笔：这一屏最该一眼看到的东西 */
.mine { margin-top: 14px; font-weight: 600; }
.mine-label {
  height: 20px;
  font-size: var(--nagaya-fs-body);
  font-weight: 500;
  line-height: 20px;
  color: var(--nagaya-ink-2);
}
.mine-figure {
  height: 44px;
  font-size: var(--nagaya-fs-figure);
  font-weight: 700;
  line-height: 44px;
  letter-spacing: -0.02em;
}
.mine.sentence .mine-figure { font-size: var(--nagaya-fs-title); font-weight: 600; letter-spacing: 0; }
.mine .mine-figure.lines { font-size: var(--nagaya-fs-title); line-height: 22px; letter-spacing: 0; }
.mine.owe .mine-figure { color: var(--nagaya-neg); }
.mine.owed .mine-figure { color: var(--nagaya-pos); }
/* 结清了是中性色：红＝还欠着，绿＝还有人欠你，而这一档两样都不是 */
.mine.settled .mine-figure { color: var(--nagaya-ink-2); }

.stats {
  display: grid;
  /* 至少容得下自己那个数：八位数时固定三等分会让两格的数贴在一起 */
  grid-template-columns: repeat(3, minmax(max-content, 1fr));
  column-gap: 8px;
  height: 66px;
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid var(--nagaya-line);
  white-space: nowrap;
}
.stats > div { min-width: 0; }
.stat-label { font-size: var(--nagaya-fs-meta); line-height: 16px; color: var(--nagaya-ink-3); }
.stat-value { font-size: var(--nagaya-fs-title); font-weight: 600; line-height: 24px; letter-spacing: -0.01em; }
.stats.long .stat-value { font-size: var(--nagaya-fs-body); }
.stat-value.none { color: var(--nagaya-ink-4); }
/* 比一格宽就往右伸：旁边两格的这一行永远是空的。宽度记 0，不许小字把这一列撑宽 */
.stat-note { width: 0; font-size: var(--nagaya-fs-meta); line-height: 16px; color: var(--nagaya-ink-3); }

/* 翻单子那个菜单里，正在看的那一张 */
.picked { background: var(--nagaya-accent-bg); }
.edited-member { font-size: var(--nagaya-fs-label); line-height: 1.6; }
/* 「是这几张单子」：能点的小字，看着是链接不是按钮 */
.more-link {
  display: inline-block;
  min-height: 44px;
  margin-right: 12px;
  padding: 0;
  border: none;
  background: none;
  font-family: inherit;
  font-size: var(--nagaya-fs-body);
  color: var(--nagaya-accent);
  text-align: left;
  cursor: pointer;
}
</style>
