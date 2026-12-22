<!--
  固定费之外这期还花了什么。默认按分类收拢（二十几笔一条条列，看不出钱花在哪），
  点开一类看明细；要翻某一天的就切成按时间。
  .others 这个 class 是 E2E 用来指「其他那一块」的，别随手删
-->
<template>
  <div class="bill-section others">
    <q-item dense class="section-head">
      <q-item-section>{{ t('bill.others') }}</q-item-section>
      <q-item-section v-if="entries.length" side>
        <q-btn-toggle
          v-model="mode"
          class="mini-seg"
          no-caps
          unelevated
          toggle-color="primary"
          :options="[
            { label: t('bill.byCategory'), value: 'category' },
            { label: t('bill.byTime'), value: 'time' },
          ]"
        />
      </q-item-section>
    </q-item>

    <div v-if="!entries.length" class="empty">{{ t('bill.othersEmpty') }}</div>

    <template v-else-if="mode === 'category'">
      <div v-for="r in rows" :key="r.key" class="cat">
        <button class="cat-row" type="button" :aria-expanded="opened.has(r.key)" @click="toggle(r.key)">
          <q-avatar size="30px" :style="{ background: r.color }" text-color="white">
            <q-icon :name="r.icon" size="16px" />
          </q-avatar>
          <span class="cat-main">
            <span class="cat-top">
              <span class="cat-name ellipsis">{{ r.name }}</span>
              <span class="cat-total num" :class="{ income: r.income }">{{ r.income ? '+' : '' }}{{ formatYen(r.total) }}</span>
            </span>
            <span class="cat-sub num">{{ r.sub }}</span>
            <!-- 占这一块支出的多少。收入不是花掉的，没有这一条 -->
            <span v-if="!r.income" class="bar"><span :style="{ width: `${r.share}%`, background: r.color }" /></span>
          </span>
          <q-icon name="expand_more" size="20px" class="arrow" :class="{ up: opened.has(r.key) }" />
        </button>
        <div v-if="opened.has(r.key)" class="details">
          <button v-for="e in r.entries" :key="e.id" class="entry" type="button" @click="emit('edit', e.id)">
            <span class="entry-main">
              <span class="ellipsis">{{ look.labelOf(e) }}</span>
              <small class="num">{{ shortDate(e.date) }} · {{ look.byOf(e) }}</small>
            </span>
            <span class="entry-amount num" :class="{ income: e.kind === 'income' }">{{ look.amountOf(e) }}</span>
            <q-icon name="chevron_right" size="18px" class="text-grey-5" />
          </button>
        </div>
      </div>
    </template>

    <template v-else>
      <div v-for="d in days" :key="d.date" class="day">
        <div class="day-head num">
          <span>{{ dayLabel(d.date, locale as Lang) }}</span>
          <span v-if="d.total">{{ formatYen(d.total) }}</span>
        </div>
        <button v-for="e in d.entries" :key="e.id" class="entry with-icon" type="button" @click="emit('edit', e.id)">
          <q-avatar size="30px" :style="{ background: look.colorOf(e) }" text-color="white">
            <q-icon :name="look.iconOf(e)" size="16px" />
          </q-avatar>
          <span class="entry-main">
            <span class="ellipsis">{{ look.labelOf(e) }}</span>
            <small>{{ look.byOf(e) }}</small>
          </span>
          <span class="entry-amount num" :class="{ income: e.kind === 'income' }">{{ look.amountOf(e) }}</span>
          <q-icon name="chevron_right" size="18px" class="text-grey-5" />
        </button>
      </div>
    </template>

    <!-- 一期的明细超过一次拉的上限：头卡片上的笔数和合计是全量的，这儿却少列了最早那几笔 ——
         说出来，别让人以为就这些 -->
    <button v-if="missing" class="more-link" type="button" @click="emit('all')">
      {{ t('bill.othersMissing', { n: missing }) }}
    </button>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import type { Entry, SpendingRow } from 'src/api/types'
import { useEntryLook } from 'src/composables/entryLook'
import { byDay, keepOpenedCats, newestFirst, openedCats, spendingKey } from 'src/core/spending'
import { dayLabel, shortDate } from 'src/date'
import { formatYen, type Lang } from 'src/i18n'
import { useAuth } from 'src/stores/auth'
import { useMeta } from 'src/stores/meta'

/** statementId：这是哪张单子（草稿是 null）；entries：固定费和转账之外的明细；missing：没拉全时还差几笔 */
const props = defineProps<{ statementId: number | null; spending: SpendingRow[]; entries: Entry[]; missing: number }>()
const emit = defineEmits<{ edit: [entryId: number]; all: [] }>()

const { t, locale } = useI18n()
const auth = useAuth()
const meta = useMeta()
const look = useEntryLook()

const MODE_KEY = 'nagaya.billSpending'
function savedMode(): 'category' | 'time' {
  try {
    return localStorage.getItem(MODE_KEY) === 'time' ? 'time' : 'category'
  } catch {
    return 'category'
  }
}
const mode = ref(savedMode())
watch(mode, (v) => {
  try {
    localStorage.setItem(MODE_KEY, v)
  } catch {
    /* 存不了就算了 */
  }
})

// 挂上时就得是展开的：页面够高，路由才滚得回原来那一行（见 core/spending）
const opened = ref(openedCats(auth.me?.id ?? null, props.statementId))
function toggle(key: string) {
  const next = new Set(opened.value)
  if (!next.delete(key)) next.add(key)
  opened.value = next
  keepOpenedCats(auth.me?.id ?? null, props.statementId, next)
}

/** 一类一行，次序和合计都是后端给的（金额大的在前，收入最后） */
const rows = computed(() => {
  const groups = new Map<string, Entry[]>()
  for (const e of props.entries) {
    const key = spendingKey(e)
    groups.set(key, [...(groups.get(key) ?? []), e])
  }
  const spent = props.spending.filter((r) => r.key !== 'income').reduce((n, r) => n + r.total, 0)
  return props.spending.map((r) => {
    const entries = newestFirst(groups.get(r.key) ?? [])
    const income = r.key === 'income'
    const count = t('bill.entryCount', { n: r.count })
    const first = entries[0]
    return {
      key: r.key,
      entries,
      income,
      total: r.total,
      name:
        r.key === 'help' ? t('bill.helpBuy')
        : income ? t('kind.income')
        : (r.category_id !== null && meta.categoryById[r.category_id]?.name) || t('bill.noCategory'),
      // 帮买、收入、没分类的没有分类行可查，跟着里头随便一笔走 —— 同一类里图标颜色都一样
      color: first ? look.colorOf(first) : meta.categoryById[r.category_id ?? -1]?.color,
      icon: first ? look.iconOf(first) : (meta.categoryById[r.category_id ?? -1]?.icon ?? 'receipt_long'),
      share: spent ? Math.max(1, Math.round((r.total / spent) * 100)) : 0,
      sub: r.prev_total === null ? count : `${count} · ${t('bill.prevTotal', { amount: formatYen(r.prev_total) })}`,
    }
  })
})

const days = computed(() => byDay(props.entries))
</script>

<style scoped>
.section-head { padding-top: 10px; }
.mini-seg { font-weight: 500; }
.empty { padding: 4px 16px 16px; font-size: var(--nagaya-fs-meta); color: var(--nagaya-ink-3); }
.cat + .cat,
.day + .day { border-top: 1px solid var(--nagaya-line); }
.cat-row,
.entry {
  display: flex;
  align-items: center;
  gap: 16px;
  width: 100%;
  border: none;
  background: none;
  font-family: inherit;
  text-align: left;
  color: var(--nagaya-ink);
  cursor: pointer;
}
.cat-row { padding: 10px 12px 10px 16px; }
.cat-main { flex: 1; min-width: 0; }
.cat-top { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
.cat-name { font-size: var(--nagaya-fs-body); line-height: 20px; }
.cat-total { flex: none; font-size: var(--nagaya-fs-body); font-weight: 600; line-height: 20px; }
.cat-sub { display: block; font-size: var(--nagaya-fs-meta); line-height: 16px; color: var(--nagaya-ink-3); }
.bar { display: block; height: 3px; margin-top: 5px; border-radius: 2px; background: var(--nagaya-fill); overflow: hidden; }
.bar > span { display: block; height: 100%; border-radius: 2px; opacity: 0.75; }
.arrow { margin-left: -10px; color: var(--nagaya-ink-4); transition: transform 0.18s; }
.arrow.up { transform: rotate(180deg); }
.income { color: var(--nagaya-pos); }

/* 展开的明细从名字那一列起头，看得出是上面那一类的 */
.details { padding: 0 0 6px 62px; }
.entry { min-height: 48px; padding: 4px 12px 4px 0; }
.details .entry { border-top: 1px solid var(--nagaya-line); }
.entry.with-icon { padding-left: 16px; }
.entry-main { display: flex; flex: 1; flex-direction: column; min-width: 0; font-size: var(--nagaya-fs-body); line-height: 20px; }
.entry-main small { font-size: var(--nagaya-fs-meta); line-height: 16px; color: var(--nagaya-ink-3); }
.entry-amount { flex: none; font-size: var(--nagaya-fs-body); }
.entry > .q-icon { margin-left: -12px; }
.day { padding-bottom: 6px; }
.day-head {
  display: flex;
  justify-content: space-between;
  padding: 10px 16px 2px;
  font-size: var(--nagaya-fs-meta);
  font-weight: 500;
  color: var(--nagaya-ink-3);
}
.more-link {
  min-height: 44px;
  padding: 0 16px;
  border: none;
  background: none;
  font-family: inherit;
  font-size: var(--nagaya-fs-label);
  color: var(--nagaya-accent);
  cursor: pointer;
}
</style>
