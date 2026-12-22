<!--
  备忘的一格没存上的这会儿，别人把它改了：把人家那份摆在框底下，由人来选。
  直接存就把别人的盖掉了，直接换成别人的，自己写的又没了
-->
<template>
  <!-- 按下去不夺焦点：框一失焦就去存，存着的这会儿这一块会收起来，那一下就点空了 -->
  <div v-if="theirs !== null" class="clash" @mousedown.prevent>
    <div class="theirs">{{ t('memo.theirs', { text: theirs || t('memo.blank') }) }}</div>
    <button class="set-link" type="button" @click="emit('pick', true)">{{ t('memo.keepMine') }}</button>
    <button class="set-link" type="button" @click="emit('pick', false)">{{ t('memo.useTheirs') }}</button>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

import { type MemoKey, useMemos } from 'src/stores/memos'

const props = defineProps<{ k: MemoKey }>()
const emit = defineEmits<{ pick: [mine: boolean] }>()
const { t } = useI18n()
const memos = useMemos()
const theirs = computed(() => memos.theirs(props.k))
</script>

<style scoped>
.clash { margin: 4px 0; padding: 8px 12px 0; border-radius: var(--nagaya-r-sm); background: var(--nagaya-warn-bg); }
/* 两个意思相反的字并排：隔开点，别点错 */
.clash .set-link { min-height: 40px; margin: 0 24px 0 -4px; }
.clash .set-link::after { inset: -2px -6px; }
.theirs { font-size: var(--nagaya-fs-label); color: var(--nagaya-warn); white-space: pre-wrap; overflow-wrap: anywhere; }
</style>
