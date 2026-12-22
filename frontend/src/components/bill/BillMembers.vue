<!--
  每人：他该收还是该付多少，点一行展开「怎么算的」。
  .per-member / .member-row 是 E2E 用来指「每人那一块」的锚点，别随手删
-->
<template>
  <div class="bill-section per-member">
    <q-item dense class="section-head">
      <q-item-section>{{ t('bill.perMember') }}</q-item-section>
    </q-item>
    <div v-for="row in bill.members" :key="row.member_id" class="member-row">
      <button class="line" type="button" :aria-expanded="opened === row.member_id" @click="toggle(row.member_id)">
        <MemberAvatar :member-id="row.member_id" />
        <span class="name ellipsis">{{ nameOf(row.member_id) }}<small v-if="row.member_id === auth.me?.id" class="me">{{ t('settings.group.me') }}</small></span>
        <span v-if="row.closing === 0" class="flat">{{ t('bill.settled') }}</span>
        <span v-else class="result" :class="toneOf(row)">
          <small>{{ closingLabel(row.closing, stillOpen(bill, row), movedIn(bill, row)) }}</small>
          <span class="closing num">{{ formatYen(Math.abs(row.closing)) }}</span>
        </span>
        <q-icon name="expand_more" size="20px" class="arrow" :class="{ up: opened === row.member_id }" />
      </button>

      <!-- 平时：几个小数，**每个字段钉死自己那一格**，0 的不显示。自动流的话，
           三个人横着比「谁上期结转了多少」，眼睛得在几列之间来回跳 -->
      <div v-if="opened !== row.member_id" class="breakdown num">
        <template v-for="c in cells(row)" :key="c.key">
          <span v-if="c.value" :class="`b-${c.key}`"><i>{{ c.label }}</i><b>{{ formatYen(c.value) }}</b></span>
        </template>
      </div>
      <!-- 展开：同一批数写成竖式，带正负号，加到底就是上面那个应收 / 应付。
           群里问「怎么是这个数」的时候，照着它心算一遍就行 -->
      <div v-else class="sum num">
        <div v-for="p in partsOf(row)" :key="p.key" class="sum-line">
          <span>{{ p.label }}</span>
          <span>{{ p.value > 0 ? '+' : '' }}{{ formatYen(p.value) }}</span>
        </div>
        <div class="sum-line last">
          <span>{{ row.closing === 0 ? t('bill.settled') : closingLabel(row.closing, stillOpen(bill, row), movedIn(bill, row)) }}</span>
          <span>{{ formatYen(Math.abs(row.closing)) }}</span>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'

import type { Bill, BillRow } from 'src/api/types'
import MemberAvatar from 'src/components/MemberAvatar.vue'
import { useBillText } from 'src/composables/billText'
import { movedIn, stillOpen } from 'src/core/transfers'
import { formatYen } from 'src/i18n'
import { useAuth } from 'src/stores/auth'

const props = defineProps<{ bill: Bill }>()

const { t } = useI18n()
const auth = useAuth()
const { nameOf, closingLabel, partsOf } = useBillText()

/** 展开着的是谁。一次只开一个 */
const opened = ref<number | null>(null)
const toggle = (id: number) => { opened.value = opened.value === id ? null : id }

/** 红绿只留给此刻还欠着的；已经结过的那张上，数字是历史 */
const toneOf = (row: BillRow) =>
  !stillOpen(props.bill, row) ? 'was' : row.closing < 0 ? 'owe' : 'owed'

const cells = (row: BillRow) => [
  { key: 'owed', label: t('bill.owed'), value: row.owed },
  { key: 'paid', label: t('bill.paid'), value: row.paid },
  { key: 'collected', label: t('bill.collected'), value: row.collected },
  { key: 'out', label: t('bill.prepaid'), value: row.transferred_out },
  { key: 'in', label: t('bill.received'), value: row.transferred_in },
  { key: 'carry', label: t('bill.carried'), value: row.opening },
]
</script>

<style scoped>
/* 从头像右边那一列起头：名字、小数、竖式都对着同一条竖线 */
.member-row { --indent: 46px; padding: 4px 16px 10px; }
.member-row + .member-row { border-top: 1px solid var(--nagaya-line); }
.line {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-height: 44px;
  padding: 0;
  border: none;
  background: none;
  font-family: inherit;
  text-align: left;
  color: var(--nagaya-ink);
  cursor: pointer;
}
.name { flex: 1; min-width: 0; margin-left: calc(var(--indent) - 40px); font-size: var(--nagaya-fs-body); font-weight: 500; }
.name .me { margin-left: 6px; font-size: var(--nagaya-fs-meta); font-weight: 400; color: var(--nagaya-ink-3); }
.flat { font-size: var(--nagaya-fs-body); font-weight: 600; color: var(--nagaya-ink-2); }
.result { display: inline-flex; flex: none; align-items: baseline; gap: 6px; }
.result small { font-size: var(--nagaya-fs-meta); color: var(--nagaya-ink-3); }
/* 这一行的结论。它是整块里唯一要人**照着做事**的数字，别和明细一个字号 */
.closing { font-size: var(--nagaya-fs-figure-s); font-weight: 600; letter-spacing: -0.01em; }
.owe .closing { color: var(--nagaya-neg); }
.owed .closing { color: var(--nagaya-pos); }
.was .closing { color: var(--nagaya-ink-2); }
.arrow { margin: 0 -4px 0 -4px; color: var(--nagaya-ink-4); transition: transform 0.18s; }
.arrow.up { transform: rotate(180deg); }

/* 三列两行，标签在上数字在下：三个人的同一个字段竖着正好对齐。整行都是 0 时那行自己收掉 */
.breakdown {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  column-gap: 8px;
  padding-left: var(--indent);
}
.breakdown > span { min-width: 0; padding-bottom: 4px; white-space: nowrap; }
.breakdown i { display: block; font-size: var(--nagaya-fs-meta); font-style: normal; line-height: 16px; color: var(--nagaya-ink-3); }
.breakdown b { font-size: var(--nagaya-fs-label); font-weight: 500; line-height: 18px; color: var(--nagaya-ink-2); }
.b-owed { grid-area: 1 / 1; }
.b-paid { grid-area: 1 / 2; }
.b-collected { grid-area: 1 / 3; }
.b-out { grid-area: 2 / 1; }
.b-in { grid-area: 2 / 2; }
.b-carry { grid-area: 2 / 3; }

.sum { padding: 0 0 2px var(--indent); font-size: var(--nagaya-fs-body); }
.sum-line { display: flex; justify-content: space-between; line-height: 26px; }
.sum-line > span:first-child { color: var(--nagaya-ink-2); }
.sum-line.last { margin-top: 4px; padding-top: 4px; border-top: 1px solid var(--nagaya-line-2); font-weight: 600; }
.sum-line.last > span:first-child { color: inherit; }
</style>
