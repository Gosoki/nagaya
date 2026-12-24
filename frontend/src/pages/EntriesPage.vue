<!-- 流水：按天分组，点一条进去改。搜索框在顶栏（EntriesSearch）。
     **没有左滑删除**：整屏都是可拨的行，拨一下就删掉一笔钱太容易误触；
     而且左右滑是在底栏四格之间切（composables/pageSwipe），两处含义不一致更糟。
     要删就点进那一笔，编辑页上有删除按钮（带确认）。 -->
<template>
  <q-page>
    <!-- 筛选条吸顶：列表很长，翻到一半想换个筛法不该先滚回去 -->
    <div class="filter-bar">
      <div class="chips">
        <!-- 范围：从账单 / 固定费面板点进来时带着的「本期未出账」「某张账单」。
             **必须摆在筛选条上、清得掉**：不摆出来的话人会以为这就是全部账目。
             放第一个：窄屏上排在后面会被挤到屏幕外 -->
        <button v-if="filter.scope !== null" class="chip on scope" type="button" @click="setFilter({ scope: null })">
          {{ scopeLabel }}
          <q-icon name="close" size="16px" />
        </button>
        <button v-for="c in chips" :key="c.key" class="chip" :class="{ on: c.value !== null }" type="button">
          {{ c.label }}
          <q-icon name="arrow_drop_down" size="18px" />
          <q-menu auto-close>
            <q-list class="options">
              <q-item v-for="o in c.options" :key="String(o.value)" clickable @click="c.set(o.value)">
                <q-item-section>{{ o.label }}</q-item-section>
                <q-item-section v-if="o.value === c.value" side><q-icon name="check" size="18px" color="primary" /></q-item-section>
              </q-item>
            </q-list>
          </q-menu>
        </button>
      </div>
      <!-- 筛完不给合计等于只筛了一半：「伙食这三个月花了多少」才是要问的。
           但一次只拉得到最近 500 笔，更早的没在手里 —— 那就把话说明白，
           绝不能让人以为这个合计是全部 -->
      <div v-if="narrowed && visible.length" class="sum-line">
        <div class="num">
          <span v-if="partial" class="text-warning">{{ t('filter.partial') }}&ensp;</span>{{ sumLine }}
        </div>
        <button v-if="filtered" class="clear" type="button" @click="setFilter(NO_FILTER)">{{ t('filter.clear') }}</button>
      </div>
    </div>

    <q-pull-to-refresh @refresh="onRefresh">
      <template v-if="!groups.length">
        <!-- 取数中：照着真列表的样子摆两天 -->
        <div v-if="loading" class="waiting">
          <template v-for="n in [2, 3]" :key="n">
            <div class="day-head"><q-skeleton type="text" width="72px" /></div>
            <div class="card">
              <div v-for="i in n" :key="i" class="line">
                <q-skeleton type="circle" size="32px" />
                <span class="main"><q-skeleton type="text" width="45%" /><q-skeleton type="text" width="30%" /></span>
                <q-skeleton type="text" width="64px" />
              </div>
            </div>
          </template>
        </div>
        <div v-else-if="failure" class="empty">
          <q-icon name="cloud_off" size="36px" color="grey-5" />
          <div>{{ failure }}</div>
          <q-btn outline no-caps color="primary" class="retry" :label="t('common.retry')" @click="reload" />
        </div>
        <div v-else class="empty">
          {{ !narrowed ? t('balance.empty') : partial ? t('filter.emptyPartial') : t('filter.empty') }}
          <button v-if="filtered" class="clear" type="button" @click="setFilter(NO_FILTER)">{{ t('filter.clear') }}</button>
        </div>
      </template>

      <template v-for="g in groups" :key="g.date">
        <div v-if="g.month" class="month-bar num">
          <span>{{ g.month.label }}</span>
          <span>{{ g.month.sums }}</span>
        </div>
        <div class="day-head">
          <span>{{ g.label }}</span>
          <span class="num">{{ g.expense }}</span>
        </div>
        <!-- 一天一张卡片：那天出过的账单（如果有）在上，流水在下。
             行是普通元素，不用 q-item：几百行时每行省下六七个组件，进页面和滚动都轻 -->
        <div class="card">
          <button v-for="st in g.statements" :key="`st${st.id}`" type="button" class="line statement-row" @click="openStatement(st.id)">
            <span class="dot bg-primary"><q-icon name="task_alt" size="17px" /></span>
            <span class="main">
              <span class="title">{{ t('bill.statementItem') }}</span>
              <span class="caption">{{ st.caption }}</span>
            </span>
            <q-icon name="chevron_right" size="20px" class="chevron" />
          </button>
          <!-- .entry-row 是 E2E 的锚点：数账目行时不能把「出了一次账单」那种行算进来 -->
          <button v-for="r in g.rows" :key="r.entry.id" type="button" class="line entry-row" @click="openEntry(r.entry)">
            <span class="dot" :style="{ background: r.color }"><q-icon :name="r.icon" size="17px" /></span>
            <span class="main">
              <span class="title">{{ r.title }}</span>
              <span class="caption">{{ r.caption }}</span>
            </span>
            <span class="money num">
              <span class="amount" :class="{ 'text-positive': r.entry.kind === 'income' }">{{ r.amount }}</span>
              <span class="caption">{{ r.mine }}</span>
            </span>
          </button>
        </div>
      </template>
      <div v-if="partial && groups.length" class="more">{{ t('filter.more') }}</div>
    </q-pull-to-refresh>
  </q-page>
</template>

<script setup lang="ts">
import { useQuasar } from 'quasar'
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'

import { errorText } from 'src/api/client'
import type { Entry, Statement } from 'src/api/types'
import { useEntryLook } from 'src/composables/entryLook'
import { byDay, filterOf, matchesFilter, queryOf, searchMatcher, searchText, sumsOf, type EntryFilter } from 'src/core/entryList'
import { dayLabel, jstDateOf, monthLabel, shortDate, todayJst } from 'src/date'
import { formatYen, type Lang } from 'src/i18n'
import { statementLabel } from 'src/statement'
import { useAuth } from 'src/stores/auth'
import { useBills } from 'src/stores/bills'
import { useLedger } from 'src/stores/ledger'
import { useMeta } from 'src/stores/meta'

const { t, locale } = useI18n()
const $q = useQuasar()
const auth = useAuth()
const meta = useMeta()
const ledger = useLedger()
const bills = useBills()
const router = useRouter()
const route = useRoute()
const { categoryOf, helpedOf, colorOf, iconOf, labelOf, captionOf, amountOf } = useEntryLook()

/* ---------------------------------------------------------------- 筛选 */
const NO_FILTER: EntryFilter = { kind: null, category: null, payer: null, scope: null }
/**
 * **筛选只写在地址里**，页面不另存一份：点进一笔再返回，筛选还在；从固定费面板带着
 * ?category=&unbilled=1 进来，也走同一条路。
 * 离开这一页时 route 先变、页面后卸载 —— 那一拍别照着别人的地址把整张列表重算一遍
 */
const filter = computed<EntryFilter>((old) => (route.name === 'entries' ? filterOf(route.query) : (old ?? NO_FILTER)))
const setFilter = (patch: Partial<EntryFilter>) =>
  void router.replace({ name: 'entries', query: queryOf({ ...filter.value, ...patch }) })

const filtered = computed(() => Object.values(filter.value).some((v) => v !== null))
const searching = computed(() => ledger.search.trim() !== '')
const narrowed = computed(() => filtered.value || searching.value)

// 换了筛法或搜索词，列表是另一张了，从头看起
watch([filter, () => ledger.search], () => window.scrollTo(0, 0))

/** 出过的账单跟着 store 走：室友刚出的那张，切回前台就看得见 */
const statements = computed(() => bills.statements ?? [])
const scopeLabel = computed(() => {
  const s = filter.value.scope
  if (s === 'unbilled') return t('filter.scopeUnbilled')
  return t('filter.scopeStatement', { label: statementLabel(statements.value.find((x) => x.id === s)) || `#${s}` })
})

const chips = computed(() => {
  const f = filter.value
  const chip = <K extends 'kind' | 'category' | 'payer'>(
    key: K,
    name: string,
    options: { value: EntryFilter[K]; label: string }[],
    // 归档掉的分类、搬走的人不在选项里，但链接能带进来：名字照样要叫得出
    label = options.find((o) => o.value === f[key])?.label,
  ) => ({
    key,
    value: f[key],
    label: f[key] === null ? name : (label ?? name),
    options: [{ value: null, label: t('filter.all') }, ...options],
    set: (v: unknown) => setFilter({ [key]: v }),
  })
  return [
    chip('kind', t('filter.kind'), [
      ...(['expense', 'income', 'settlement'] as const).map((k) => ({ value: k, label: t(`kind.${k}`) })),
      { value: 'help', label: t('entry.helpBuy') },
    ]),
    chip(
      'category',
      t('filter.category'),
      meta.categories.filter((c) => !c.archived).map((c) => ({ value: c.id, label: c.name })),
      meta.categoryById[f.category ?? 0]?.name,
    ),
    chip(
      'payer',
      t('filter.payer'),
      meta.activeMembersSelfFirst.map((m) => ({ value: m.id, label: m.display_name })),
      meta.byId[f.payer ?? 0]?.display_name,
    ),
  ]
})

/* ---------------------------------------------------------------- 取数 */
/** 只看某一张账单、而手里只有最近 500 笔：那一张单独取，不然老单子一笔都看不到 */
const alone = computed(() => (ledger.truncated && typeof filter.value.scope === 'number' ? filter.value.scope : null))
const aloneError = ref<string | null>(null)
const source = computed(() => {
  if (alone.value === null) return ledger.entries
  return ledger.ofStatement?.id === alone.value ? ledger.ofStatement.entries : []
})
/** 眼前这份不是全部 */
const partial = computed(() => ledger.truncated && alone.value === null)
const loading = computed(() =>
  alone.value === null ? !ledger.entries.length && ledger.pending > 0 : ledger.ofStatement?.id !== alone.value && !aloneError.value,
)
const failure = computed(() =>
  alone.value !== null ? aloneError.value : ledger.entries.length ? null : ledger.lastError,
)

async function loadAlone() {
  if (alone.value === null) return
  aloneError.value = null
  try {
    await ledger.loadStatement(alone.value)
  } catch (e) {
    aloneError.value = errorText(e)
  }
}
watch(alone, loadAlone, { immediate: true })

/** 失败写在页面上或离线细带上，这儿不用再报 */
const reload = () => {
  ledger.refresh().catch(() => {})
  void loadAlone()
}
// 每次进来都对一遍：室友刚记的那笔要看得见。开 App 那一发还在路上就不重复取
onMounted(() => {
  if (!ledger.pending) ledger.refresh().catch(() => {})
})

async function onRefresh(done: () => void) {
  // done() 必须在 finally 里：断网时 refresh 抛异常，原来那个圈就一直转下去，
  // 而下拉刷新最常用的场合恰恰是「好像没更新，我拉一下」—— 也就是网不好的时候
  try {
    await Promise.all([ledger.refresh(), loadAlone()])
  } catch (e) {
    $q.notify({ type: 'negative', message: errorText(e) })
  } finally {
    done()
  }
}

/* ---------------------------------------------------------------- 列表 */
/** 每笔账能被搜到的字。账没变就不重算，一个字一个字打的时候只剩比对 */
const haystack = computed(() => {
  const name = (id: number | null) => meta.byId[id ?? 0]?.display_name
  return new Map(
    source.value.map((e) => [
      e.id,
      searchText([labelOf(e), e.note, categoryOf(e)?.name, name(e.payer_id), name(e.to_member_id), Math.abs(e.amount_jpy)]),
    ]),
  )
})
const visible = computed(() => {
  const list = filtered.value
    ? source.value.filter((e) => matchesFilter(e, filter.value, (x) => helpedOf(x) !== null))
    : source.value
  if (!searching.value) return list
  const hit = searchMatcher(ledger.search)
  return list.filter((e) => hit(haystack.value.get(e.id)!))
})

const mineLine = (amount: number) => t('entry.mine', { amount: formatYen(amount) })

/** 「17 笔 · 支出 ¥57,322 · 我 ¥19,107」。一笔支出都没有（筛的是收入或转账）时，合计的就是那一种 */
const sumLine = computed(() => {
  const s = sumsOf(visible.value, auth.me?.id)
  const has = (kind: Entry['kind']) => visible.value.some((e) => e.kind === kind)
  const sums = has('expense')
    ? [`${t('kind.expense')} ${formatYen(s.expense)}`, mineLine(s.mine)]
    : has('income')
      ? [`${t('kind.income')} ${formatYen(s.income)}`, mineLine(s.myIncome)]
      : [`${t('kind.settlement')} ${formatYen(s.settlement)}`]
  return [t('filter.count', { n: visible.value.length }), ...sums].join(' · ')
})

/** 金额下面那行：这笔算到我头上多少。转账没有份额，只说我是哪一头 */
function mineOf(e: Entry): string {
  const me = auth.me?.id
  if (e.kind === 'settlement') {
    return e.payer_id === me ? t('entry.iSent') : e.to_member_id === me ? t('entry.iGot') : ''
  }
  const share = me === undefined ? 0 : (e.shares[me] ?? 0)
  if (!share) return t('entry.notMine')
  return t('entry.mine', { amount: e.kind === 'income' ? `+${formatYen(-share)}` : formatYen(share) })
}

/**
 * 出过的账单按日本时间的那一天归好（cut_at 是 UTC 时间戳，见 src/date.ts）。
 * 只看一部分账时不插：那条线是给完整的时间线用的。
 * 账还没取到时也不插 —— 单子列表是另一个请求，先到了的话就是几行单子配「支出 ¥0」；
 * 拉不全时比最早那笔还早的单子同理
 */
const statementsByDay = computed(() => {
  const out = new Map<string, (Statement & { caption: string })[]>()
  if (narrowed.value || !ledger.entries.length) return out
  const from = partial.value ? ledger.entries.reduce((d, e) => (e.date < d ? e.date : d), '9999') : ''
  for (const st of statements.value) {
    const day = jstDateOf(st.cut_at)
    if (day < from) continue
    const range = st.covers_from && st.covers_to ? ` · ${shortDate(st.covers_from)} 〜 ${shortDate(st.covers_to)}` : ''
    out.set(day, [...(out.get(day) ?? []), { ...st, caption: statementLabel(st) + range }])
  }
  return out
})

/** 画面上的一天。五百行的字全在这儿一次拼好，模板里不再逐行调函数 */
const groups = computed(() => {
  const today = todayJst()
  const lang = locale.value as Lang
  const me = auth.me?.id
  const days = byDay(visible.value, statementsByDay.value.keys())
  const oldest = days.at(-1)?.date.slice(0, 7)
  // 完整的时间线才有月份条，合计也按整月算
  const months = new Map(
    narrowed.value ? [] : byDay(visible.value.map((e) => ({ ...e, date: e.date.slice(0, 7) }))).map((m) => [m.date, m.items]),
  )
  /** 跨到另一个月才插一条。拉不全时最早那个月只有半截，不给合计 */
  function monthOf(ym: string) {
    const s = sumsOf(months.get(ym) ?? [], me)
    return {
      label: monthLabel(ym),
      sums: partial.value && ym === oldest ? '' : `${t('kind.expense')} ${formatYen(s.expense)}　${mineLine(s.mine)}`,
    }
  }
  let ym = today.slice(0, 7)
  return days.map(({ date, items }) => {
    const crossed = !narrowed.value && date.slice(0, 7) !== ym
    ym = date.slice(0, 7)
    const { expense } = sumsOf(items, me)
    return {
      date,
      label: dayLabel(date, lang, today),
      expense: expense ? formatYen(expense) : '',
      month: crossed ? monthOf(ym) : null,
      statements: statementsByDay.value.get(date) ?? [],
      rows: items.map((e) => ({
        entry: e,
        title: labelOf(e),
        caption: captionOf(e),
        amount: amountOf(e),
        mine: mineOf(e),
        color: colorOf(e),
        icon: iconOf(e),
      })),
    }
  })
})

/**
 * 点一条就去改它。已出账的也能改，差额进下一张账单的「上期结转」。
 *
 * **固定费走固定费那一屏**，不进单笔编辑页：家賃/水电煤网是一整屏一起看、
 * 一起改的东西，从账目里单独点开一笔跟从账单点开的是两套界面，没有道理。
 */
function openEntry(e: Entry) {
  if (categoryOf(e)?.monthly) {
    void router.push({ name: 'monthly', params: e.statement_id ? { statementId: String(e.statement_id) } : {} })
    return
  }
  void router.push({ name: 'entry-edit', params: { id: String(e.id) } })
}

function openStatement(id: number) {
  void router.push({ name: 'bill', params: { statementId: String(id) } })
}
</script>

<style scoped>
/* 筛选条吸顶。列表很长，翻到一半想换个筛法不该先滚回顶上 */
.filter-bar {
  position: sticky;
  /* 吸在顶栏的**下沿**，用量出来的高度（含安全区、离线细带、草稿横幅），不用常数：
     顶栏里多出一条带子时，常数会让筛选条钻到它底下去 */
  top: var(--nagaya-header-h);
  z-index: 2;
  padding: 4px 0;
  background: var(--nagaya-bg);
}
/* 带着范围那颗时一排放不下，横着滑。上下的 6px 是给 chip 伸出去的触控区留的 */
.chips {
  display: flex;
  gap: 8px;
  padding: 6px 12px;
  overflow-x: auto;
  scrollbar-width: none;
}
.chips::-webkit-scrollbar { display: none; }
.chip {
  position: relative;
  display: inline-flex;
  flex: none;
  align-items: center;
  height: 34px;
  padding: 0 8px 0 14px;
  border: none;
  border-radius: var(--nagaya-r-pill);
  background: var(--nagaya-surface);
  box-shadow: var(--nagaya-shadow);
  color: var(--nagaya-ink-2);
  font: inherit;
  font-size: var(--nagaya-fs-label);
  font-weight: 500;
  white-space: nowrap;
  cursor: pointer;
}
/* 看着 34 高，按得着的是 44：三颗挨着，点错的代价是合计变了人没察觉 */
.chip::after { content: ''; position: absolute; inset: -5px -2px; }
.chip.on { background: var(--q-primary); color: var(--nagaya-on-fill); }
.chip.scope { padding-right: 10px; gap: 4px; }
.options { min-width: 150px; }

.sum-line {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 0 16px 0 28px;
  color: var(--nagaya-ink-2);
  font-size: var(--nagaya-fs-meta);
}
.clear {
  flex: none;
  min-height: 44px;
  margin: -8px 0;
  padding: 0 12px;
  border: none;
  background: transparent;
  color: var(--nagaya-accent);
  font: inherit;
  font-size: var(--nagaya-fs-label);
  font-weight: 500;
  cursor: pointer;
}

/* 日期和当天合计：左右边缘都和卡片里的字对齐（12 外边距 + 16 内边距） */
.day-head,
.month-bar {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  padding: 16px 28px 7px;
}
.day-head {
  font-size: var(--nagaya-fs-label);
  font-weight: 600;
  color: var(--nagaya-ink-2);
}
.day-head .num { font-weight: 500; color: var(--nagaya-ink-3); }
.filter-bar + * .day-head:first-child { padding-top: 8px; }
/* 月份条比日期头轻：它是路过时瞥一眼的，不是一天的标题 */
.month-bar {
  margin-top: 20px;
  padding: 0 28px;
  font-size: var(--nagaya-fs-meta);
  color: var(--nagaya-ink-3);
}
.month-bar + .day-head { padding-top: 10px; }
.card { margin-top: 0; }

.line {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  min-height: 60px;
  padding: 9px 16px;
  border: none;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
}
button.line { cursor: pointer; }
button.line:active { background: var(--nagaya-press); }
.line + .line { border-top: 1px solid var(--nagaya-line); }
.dot {
  display: grid;
  flex: none;
  place-items: center;
  width: 32px;
  height: 32px;
  border-radius: 50%;
  color: var(--nagaya-on-fill);
}
.main { flex: 1; min-width: 0; }
.main > *,
.money > * { display: block; }
.title,
.main .caption { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.title { font-size: var(--nagaya-fs-body); font-weight: 500; line-height: 22px; }
.caption { font-size: var(--nagaya-fs-meta); line-height: 18px; color: var(--nagaya-ink-3); }
.money { flex: none; text-align: right; }
.amount { font-size: var(--nagaya-fs-body); font-weight: 600; line-height: 22px; }
.chevron { color: var(--nagaya-ink-4); }

.empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 14px;
  padding: 72px 28px;
  text-align: center;
  color: var(--nagaya-ink-3);
}
.empty .clear { margin: 0; }
.retry { min-height: 44px; }
.more {
  padding: 20px 28px 8px;
  text-align: center;
  font-size: var(--nagaya-fs-meta);
  color: var(--nagaya-ink-3);
}
</style>
