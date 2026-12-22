<!--
  已出账那页的「本期固定费」。未出账那页是可编辑面板（MonthlyFixed），它只管当前草稿；
  可固定费往往是这张单子上最大的一笔钱，不摆出来的话点进一张旧账单只看得见日用品。

  整段只有一个入口，通向固定费那一屏 —— 不给每行挂一个箭头去单笔编辑页：
  固定费是一整屏一起看的东西，拆成一笔笔既多按钮又不好改。

  行的尺寸照着可编辑面板来：一样的行高、一样的金额字号、一样的右边距。
  两页看的是同一件事，来回切时这一块不该变样。
-->
<template>
  <div class="bill-section">
    <q-item clickable dense class="section-head" @click="openMonthly">
      <q-item-section>{{ t('monthly.title') }}</q-item-section>
      <q-item-section side class="amount text-grey-9">{{ formatYen(total) }}</q-item-section>
      <q-item-section side><q-icon name="chevron_right" color="grey-5" size="18px" /></q-item-section>
    </q-item>
    <!-- 出账时没填的那几项也列着，按 ¥0：出账前面板上是五行，出账后也得是五行 ——
         两页同一块不该高低不一，「那期没填」也不该看着像「那期没这一项」 -->
    <q-list v-if="rows.length" separator class="monthly-list">
      <q-item v-for="r in rows" :key="r.key" dense>
        <q-item-section avatar>
          <q-avatar size="30px" :style="{ background: r.color }" text-color="white">
            <q-icon :name="r.icon" size="16px" />
          </q-avatar>
        </q-item-section>
        <q-item-section>
          <q-item-label class="ellipsis">{{ r.name }}</q-item-label>
          <q-item-label v-if="r.note" class="note ellipsis">{{ r.note }}</q-item-label>
        </q-item-section>
        <q-item-section side class="amount" :class="r.amount ? 'text-grey-9' : 'text-grey-5'">
          {{ formatYen(r.amount) }}
        </q-item-section>
      </q-item>
    </q-list>
    <div v-else class="text-caption text-grey-6 q-px-md q-pb-md">{{ t('monthly.noneBilled') }}</div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'

import type { Bill, Entry } from 'src/api/types'
import { useEntryLook } from 'src/composables/entryLook'
import { noteOf } from 'src/core/monthlyRows'
import { formatYen } from 'src/i18n'
import { useMeta } from 'src/stores/meta'

/** entries：这张单子上挂在固定费分类里的那几笔 */
const props = defineProps<{ bill: Bill; entries: Entry[] }>()

const { t } = useI18n()
const router = useRouter()
const meta = useMeta()
const { categoryOf, colorOf, iconOf, labelOf } = useEntryLook()

/**
 * 每笔一行，出账时没填的那几项补一行 ¥0。列哪几项是出账那一刻定下的
 * （后端 billed_monthly_ids），这里只负责补齐和排序：跟可编辑面板同一个顺序
 */
const rows = computed(() => {
  const withMoney = new Set(props.entries.map((e) => e.category_id))
  const zero = (props.bill.monthly_ids ?? [])
    .filter((id) => !withMoney.has(id))
    .map((id) => meta.categoryById[id])
    .filter((c): c is NonNullable<typeof c> => Boolean(c))
  return [
    ...props.entries.map((e) => {
      const name = categoryOf(e)?.name ?? labelOf(e)
      return {
        key: `e${e.id}`,
        order: categoryOf(e)?.display_order ?? 0,
        color: colorOf(e),
        icon: iconOf(e),
        name,
        note: noteOf(e.title, name),
        amount: e.amount_jpy,
      }
    }),
    ...zero.map((c) => ({ key: `c${c.id}`, order: c.display_order, color: c.color, icon: c.icon, name: c.name, note: '', amount: 0 })),
  ].sort((a, b) => a.order - b.order)
})

const total = computed(() => props.entries.reduce((sum, e) => sum + e.amount_jpy, 0))

function openMonthly() {
  const id = props.bill.statement_id
  if (id === null) return
  void router.push({ name: 'monthly', params: { statementId: String(id) } })
}
</script>

<style scoped>
.monthly-list .q-item {
  min-height: var(--nagaya-fee-row-h);
  /* 多出来的 10px ＝ 未出账那页输入框的内边距：数字在框里离右边 10px */
  padding-right: calc(var(--nagaya-fee-amount-gap) + 10px);
}
/* 第二行起要把分隔线那 1px **加在行高之外**。
   未出账那页的行是 q-expansion-item，1px 落在外层；这边的行有 min-height 而且是
   border-box，1px 被吃进行高里 —— 于是五行下来两页差 4px。这一条就是补回那 1px */
.monthly-list .q-item + .q-item { min-height: calc(var(--nagaya-fee-row-h) + 1px); }
.amount { font-size: var(--nagaya-fee-amount-fs); font-variant-numeric: tabular-nums; }
.section-head .amount { padding-right: 10px; }
/* 备注写在名字底下：行高容得下两行小字，有没有备注这一行都是 48 */
.note { margin-top: 1px; font-size: var(--nagaya-fs-meta); line-height: 15px; color: var(--nagaya-ink-3); }
</style>
