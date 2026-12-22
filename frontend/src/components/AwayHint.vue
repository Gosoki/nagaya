<!--
  「有人离家中，这一笔算没算他」。一人一行，说的永远是**分摊面板此刻的样子**：
  默认剔掉了就说怎么加回来，被点回来了就说怎么去掉。

  右边那颗「X 已回来」是给回来了却忘了关的：离家这件事一直没人关，每笔伙食就一直少算他一份。
  **只认人点**，不自动关（自动判断证据弱）。
-->
<template>
  <div v-for="row in rows" :key="row.m.id" class="away-hint row items-center no-wrap" :class="{ warn: row.warn }">
    <q-icon :name="row.warn ? 'error_outline' : 'luggage'" size="16px" />
    <span class="col">{{ row.text }}</span>
    <button type="button" :disabled="busy" @click="setAway(row.m, false)">{{ t('entry.awayBack', { name: row.m.display_name }) }}</button>
  </div>
</template>

<script setup lang="ts">
import { useQuasar } from 'quasar'
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { api, errorText } from 'src/api/client'
import type { Member } from 'src/api/types'
import { shortDate } from 'src/date'
import { useAuth } from 'src/stores/auth'
import { useMeta } from 'src/stores/meta'

const props = defineProps<{
  /** 这一笔的参与人里正离家的 */
  members: Member[]
  /** 分摊面板此刻的比例 */
  weights: Record<string, number>
  /** 和调整额。比例 0 但有调整额的，也是算了他的 */
  adjustments: Record<string, number>
  payerId: number | null
  date: string
  today: string
}>()
const emit = defineEmits<{
  /** 人点了「已回来」，而且存上了 */
  back: [id: number]
}>()

const { t } = useI18n()
const $q = useQuasar()
const auth = useAuth()
const meta = useMeta()

const rows = computed(() =>
  props.members.map((m) => {
    const name = m.display_name
    if (props.weights[String(m.id)] || props.adjustments[String(m.id)]) return { m, warn: false, text: t('entry.awayCounted', { name }) }
    // 剔掉他多半是错的两种时候：钱就是他付的；补记的是他还在家那天的
    if (m.id === props.payerId) return { m, warn: true, text: t('entry.awayPaid', { name }) }
    if (props.date < props.today) return { m, warn: true, text: t('entry.awayPast', { name, date: shortDate(props.date) }) }
    return { m, warn: false, text: t('entry.awayHint', { name }) }
  }),
)

const busy = ref(false)

async function setAway(m: Member, away: boolean) {
  if (busy.value) return
  busy.value = true
  try {
    // 自己那一行走 auth.updateMe，本机缓存的那份「我是谁」跟着换（和设置里那颗开关一样）
    const saved =
      auth.me?.id === m.id ? await auth.updateMe({ away }) : await api.patch<Member>(`/api/members/${m.id}`, { away })
    meta.patch('members', saved)
    void meta.load().catch(() => {})
    if (away) return
    emit('back', m.id)
    $q.notify({
      type: 'positive',
      message: t('entry.awayBackDone', { name: m.display_name }),
      timeout: 6000,
      actions: [{ label: t('common.undo'), color: 'white', handler: () => void setAway(m, true) }],
    })
  } catch (e) {
    $q.notify({ type: 'negative', message: errorText(e) })
  } finally {
    busy.value = false
  }
}
</script>

<style scoped>
.away-hint {
  gap: 6px;
  min-height: 44px;
  color: var(--nagaya-ink-3);
  font-size: 12px;
  line-height: 1.4;
}
.away-hint.warn { color: var(--nagaya-warn); }
button {
  height: 44px;
  margin-right: -8px;
  padding: 0 8px;
  border: none;
  background: none;
  color: var(--nagaya-accent);
  font: inherit;
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
}
</style>
