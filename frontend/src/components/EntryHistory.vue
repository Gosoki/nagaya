<!--
  这笔账谁在什么时候改了什么（GET /api/entries/{id}/history）。
  没改过的只有一句「吴 12/04 21:41 记的」；改过的才值得占一张卡片。
  取不到就什么都不画：它是给人对账时翻的，不该挡着改账。
-->
<template>
  <div v-if="items.length === 1" class="born num">{{ t('history.born', { name: nameOf(items[0]!.member_id), at: stamp(items[0]!.at) }) }}</div>
  <div v-else-if="items.length" class="card history">
    <div class="title">{{ t('history.title') }}</div>
    <div v-for="(it, i) in items" :key="i" class="item">
      <div class="who num">{{ nameOf(it.member_id) }} · {{ stamp(it.at) }}</div>
      <div class="what num">{{ it.action === 'create' ? t('history.create') : it.changes.map((c) => say(c, it.changes)).join(t('history.sep')) }}</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { api } from 'src/api/client'
import type { EntryChange, EntryHistoryItem } from 'src/api/types'
import { jstDateOf, shortDate } from 'src/date'
import { formatYen } from 'src/i18n'
import { useMeta } from 'src/stores/meta'

const props = defineProps<{ entryId: number }>()

const { t } = useI18n()
const meta = useMeta()
const items = ref<EntryHistoryItem[]>([])

onMounted(async () => {
  try {
    items.value = await api.get<EntryHistoryItem[]>(`/api/entries/${props.entryId}/history`)
  } catch {
    /* 见文件头 */
  }
})

const nameOf = (id: unknown) => (id == null ? t('entry.someone') : (meta.byId[Number(id)]?.display_name ?? String(id)))
const categoryOf = (id: unknown) => (id == null ? '—' : (meta.categoryById[Number(id)]?.name ?? String(id)))
/** 收入在库里是负数，屏上一律按正数说 */
const yen = (n: unknown) => formatYen(Math.abs(Number(n)))

const CLOCK = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Tokyo', hour: '2-digit', minute: '2-digit' })
/** 后端给的是不带时区的 UTC（见 date.jstDateOf） */
const stamp = (at: string) => `${shortDate(jstDateOf(at))} ${CLOCK.format(new Date(at.endsWith('Z') ? at : `${at}Z`))}`

function say(c: EntryChange, all: EntryChange[]): string {
  if (c.field === 'deleted') return c.after ? t('history.deleted') : t('history.restored')
  if (c.field === 'shares') {
    const [was, now] = [c.before, c.after] as Record<string, number>[]
    const list = Object.keys(now!).map((id) => `${nameOf(id)}\u00a0${yen(was![id])}→${yen(now![id])}`)
    // 金额也变了的话，每人的数多半只是跟着变，别说成有人动了分法
    const lead = all.some((x) => x.field === 'amount_jpy') ? t('history.each') : t('history.shares')
    return `${lead}${list.join(t('history.comma'))}`
  }
  const show: Record<typeof c.field, (v: unknown) => string> = {
    amount_jpy: yen,
    payer_id: nameOf,
    to_member_id: (v) => (v == null ? '—' : nameOf(v)),
    category_id: categoryOf,
    date: (v) => shortDate(String(v)),
    title: (v) => String(v || '—'),
    note: (v) => String(v || '—'),
    kind: (v) => t(`kind.${String(v)}`),
  }
  return t('history.change', { what: t(`history.field.${c.field}`), before: show[c.field](c.before), after: show[c.field](c.after) })
}
</script>

<style scoped>
.born {
  padding: 14px 16px 2px;
  color: var(--nagaya-ink-3);
  font-size: 12px;
  text-align: center;
}
.history { padding: 14px 16px 6px; }
.title {
  margin-bottom: 4px;
  font-size: 15px;
  font-weight: 600;
}
.item { padding: 8px 0; }
.item + .item { border-top: 1px solid var(--nagaya-line); }
.who { color: var(--nagaya-ink-3); font-size: 12px; }
.what {
  margin-top: 2px;
  font-size: 14px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}
</style>
