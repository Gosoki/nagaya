<!--
  **待核对**：草稿里看着可疑的几笔 —— 参与人和入住/搬走日对不上、两台手机各记了一遍、
  比这个分类平时大得离谱、别人改了分法让我多担了。**前三样是弱证据**（搬走的人真吃到了那天、
  同一天真买了两件、真买了台冰箱），所以只请人看一眼：不拦出账、不改钱、不替人删。
  一条都没有时整块不出现。.review 是 E2E 的锚点

  每条点进去是那笔账；「没问题」全屋共享地收走它（那笔账一改又会重新出现），点错了能撤销。
-->
<template>
  <div v-if="items.length" class="bill-section review">
    <q-item dense class="section-head">
      <q-item-section>{{ t('bill.reviewTitle', { n: items.length }) }}</q-item-section>
    </q-item>
    <div class="hint q-px-md">{{ t('bill.reviewHint') }}</div>
    <div v-for="r in items" :key="r.key" class="review-item">
      <!-- 记重了的那种一条里有两笔，各点各的 —— 要删也是人点进其中一笔去删 -->
      <button v-for="e in r.entries" :key="e.id" class="entry-line" type="button" @click="emit('edit', e.id, e.category_id)">
        <q-avatar size="30px" :style="{ background: look.colorOf(e) }" text-color="white">
          <q-icon :name="look.iconOf(e)" size="16px" />
        </q-avatar>
        <span class="what">
          <span class="name">{{ look.labelOf(e) }}</span>
          <span class="when num">{{ shortDate(e.date) }} · {{ look.byOf(e) }}</span>
        </span>
        <span class="amount num">{{ look.amountOf(e) }}</span>
        <q-icon name="chevron_right" size="18px" class="text-grey-5" />
      </button>
      <div class="why-row">
        <div class="why num">{{ r.why }}</div>
        <button class="ok-btn" type="button" @click="ack(r)">{{ t('bill.reviewOk') }}</button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { useQuasar } from 'quasar'
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { ApiError, api, errorText } from 'src/api/client'
import type { BillReview, Entry } from 'src/api/types'
import { useBillText } from 'src/composables/billText'
import { useEntryLook } from 'src/composables/entryLook'
import { shortDate } from 'src/date'
import { formatYen } from 'src/i18n'
import { useMeta } from 'src/stores/meta'

const props = defineProps<{ review: BillReview; entries: Entry[] }>()
const emit = defineEmits<{ edit: [entryId: number, categoryId: number | null]; changed: [] }>()

const { t } = useI18n()
const $q = useQuasar()
const meta = useMeta()
const look = useEntryLook()
const { nameOf } = useBillText()

type Item = { key: string; entries: Entry[]; why: string }

/** 刚点过「没问题」的：先从屏幕上收走，账单重取回来就没有它了 */
const acked = ref(new Set<string>())

const items = computed<Item[]>(() => {
  const r = props.review
  const byId = new Map(props.entries.map((e) => [e.id, e]))
  const out: Item[] = []
  // 账单和明细是并发取的两份：那笔账刚被删掉时明细里没有它，下一次重取就对上了
  // 数字和紧跟着的单位之间塞一个不许断行的零宽字符：不然折行时「円」会单独掉到下一行
  const add = (key: string, ids: number[], why: string) => {
    const entries = ids.map((id) => byId.get(id)).filter((e): e is Entry => Boolean(e))
    if (entries.length && !acked.value.has(key)) out.push({ key, entries, why: why.replace(/(\d)(?=\p{L})/gu, '$1\u2060') })
  }
  for (const s of r.share_edits ?? []) {
    add(s.key, [s.entry_id], t('bill.reviewSplit', { by: nameOf(s.by), before: formatYen(s.before), after: formatYen(s.after) }))
  }
  for (const g of r.membership_gaps) {
    const m = meta.byId[g.member_id]
    const name = nameOf(g.member_id)
    const day = (d: string | null | undefined) => (d ? shortDate(d) : '')
    add(
      g.key,
      [g.entry_id],
      g.type === 'left_but_charged'
        ? t('bill.reviewLeft', { name, date: day(m?.left_on), share: formatYen(g.share) })
        : t('bill.reviewJoined', { name, date: day(m?.joined_on) }),
    )
  }
  for (const d of r.possible_duplicates) add(d.key, [d.a, d.b], t('bill.reviewDuplicate'))
  // 只有偏大那一侧（后端 review.outliers）：偏小那侧在真实价位上全是 ¥98 的日用小件，吵到人不看这一块
  for (const o of r.outliers) {
    add(o.key, [o.entry_id], t('bill.reviewOutlierUp', { median: formatYen(o.median), n: o.ratio }))
  }
  return out
})

async function ack(r: Item) {
  acked.value = new Set(acked.value).add(r.key)
  try {
    await api.post('/api/review/ack', { key: r.key })
  } catch (e) {
    // 那笔账刚被改过、或者已经出账了：手里这条是旧的，重取就是，不用报错
    if (!(e instanceof ApiError && e.code === 'not_found')) {
      show(r.key)
      $q.notify({ type: 'negative', message: errorText(e) })
      return
    }
    emit('changed')
    return
  }
  emit('changed')
  const e = r.entries[0]!
  $q.notify({
    type: 'info',
    timeout: 6000,
    // 带上日期和金额：不写备注的账名字就是分类名，光说「伙食」像是整类都不提醒了
    message: t('bill.reviewAcked', { name: `${shortDate(e.date)} ${look.labelOf(e)} ${look.amountOf(e)}` }),
    actions: [{ label: t('common.undo'), color: 'white', handler: () => void unack(r.key) }],
  })
}

async function unack(key: string) {
  try {
    await api.del(`/api/review/ack?key=${encodeURIComponent(key)}`)
    show(key)
    emit('changed')
  } catch (e) {
    $q.notify({ type: 'negative', message: errorText(e) })
  }
}

function show(key: string) {
  const next = new Set(acked.value)
  next.delete(key)
  acked.value = next
}
</script>

<style scoped>
.hint { font-size: var(--nagaya-fs-meta); line-height: 18px; color: var(--nagaya-ink-3); }
.review-item { padding: 6px 16px 0; }
.review-item + .review-item { border-top: 1px solid var(--nagaya-line); }
.entry-line {
  display: flex;
  align-items: center;
  gap: 16px;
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
/* 名目独占一行、放不下折成两行：和日期挤一行的话，「9.24-10.09。161kWh 电费」只剩前几个数字，认不出是哪笔 */
.what { display: flex; flex: 1; flex-direction: column; min-width: 0; }
.name {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  font-size: var(--nagaya-fs-body);
  line-height: 20px;
  overflow-wrap: anywhere;
  text-wrap: balance;
}
.when { font-size: var(--nagaya-fs-meta); line-height: 16px; color: var(--nagaya-ink-3); }
.amount { font-size: var(--nagaya-fs-body); font-weight: 600; }
.entry-line > .q-icon { margin: 0 -4px 0 -12px; }
/* 原因占满整行，从名字那一列起头；右边一颗「没问题」 */
.why-row { display: flex; align-items: center; gap: 12px; margin: -4px 0 2px; padding-left: 46px; }
/* 琥珀色（要人注意），不用红 —— 不是错，是请人核对 */
.why { flex: 1; font-size: var(--nagaya-fs-label); line-height: 18px; color: var(--nagaya-warn); text-wrap: balance; }
.ok-btn {
  flex: none;
  min-width: 44px;
  min-height: 44px;
  margin-right: -8px;
  padding: 0 8px;
  border: none;
  background: none;
  font-family: inherit;
  font-size: var(--nagaya-fs-label);
  font-weight: 600;
  color: var(--nagaya-accent);
  cursor: pointer;
}
</style>
