<!-- 流水的搜索框，由布局画在固定顶栏里（和另外几条页签同高 52px）。
     搜索词放在 ledger store：框在顶栏、列表在页面，两边看同一份 -->
<template>
  <label class="entries-search">
    <q-icon name="search" size="20px" />
    <!-- 键盘上的「搜索」＝ 收起键盘：结果边打边出，没有别的可提交 -->
    <input
      ref="input"
      v-model="ledger.search"
      type="text"
      enterkeyhint="search"
      autocapitalize="off"
      autocomplete="off"
      autocorrect="off"
      spellcheck="false"
      :placeholder="t('filter.search')"
      :aria-label="t('filter.search')"
      @keydown.enter="isSubmitEnter($event) && input?.blur()"
    />
    <button v-if="ledger.search" type="button" :aria-label="t('filter.clearSearch')" @click.prevent="clear">
      <q-icon name="cancel" size="18px" />
    </button>
  </label>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { isSubmitEnter } from 'src/html'
import { useLedger } from 'src/stores/ledger'

const { t } = useI18n()
const ledger = useLedger()
const input = ref<HTMLInputElement | null>(null)

/** 清空是为了换个词重打，光标留在框里 */
function clear() {
  ledger.search = ''
  input.value?.focus()
}
</script>

<style scoped>
/* 位置和宽度跟着旁边几条分段控件（skin.css 的 .bill-tabs） */
.entries-search {
  display: flex;
  align-items: center;
  width: calc(100% - 24px);
  max-width: calc(var(--nagaya-max-w) - 24px);
  height: 38px;
  margin: 7px auto;
  padding-left: 10px;
  border-radius: 11px;
  background: var(--nagaya-fill-2);
  color: var(--nagaya-ink-3);
  cursor: text;
}
input {
  flex: 1;
  min-width: 0;
  height: 100%;
  padding: 0 8px 0 6px;
  border: none;
  outline: none;
  background: transparent;
  color: var(--nagaya-ink);
  font: inherit;
  font-size: 16px;           /* 16 是 iOS 的底线：再小一点，聚焦时整页会被放大 */
}
input::placeholder { color: var(--nagaya-ink-3); opacity: 1; }
/* 框高 38，按得着的地方往上下各伸 3px */
button {
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  padding: 0;
  border: none;
  background: transparent;
  color: inherit;
  cursor: pointer;
}
</style>
