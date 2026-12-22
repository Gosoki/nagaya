<!--
  消费税小算盘：小票上那一样是税前价，算出税后价，再去填某人的「调整」。

  **只算给人看**：不进金额、不进账、哪儿也不存。所以长得安静 —— 比上面的表单轻一档，
  不拿类型色，也没有「填进去」按钮；要用那个数，点一下就复制走。
-->
<template>
  <div class="card tax row items-center no-wrap" :class="{ long: formatYen(result).length >= 8 }">
    <label class="tag" :for="inputId">{{ t('tax.title') }}</label>
    <div class="box row items-center no-wrap">
      <input
        :id="inputId"
        ref="el"
        class="num"
        type="text"
        inputmode="numeric"
        enterkeyhint="done"
        :placeholder="t('tax.placeholder')"
        :value="shown"
        @input="onInput"
        @compositionend="onInput"
        @focus="el?.select()"
        @blur="typed = ''"
        @keydown.enter="el?.blur()"
      />
      <button v-if="price" class="clear" type="button" :aria-label="t('tax.clear')" @click="clear">
        <q-icon name="cancel" size="18px" />
      </button>
    </div>
    <button v-if="alt" class="rate num" type="button" :aria-label="t('tax.switch', { n: 100 + rate })" @click="onAlt = !onAlt">
      <span>× {{ 100 + rate }}%</span>
    </button>
    <span v-else class="rate num">× {{ 100 + rate }}%</span>
    <span class="eq">=</span>
    <button class="out num" type="button" :disabled="!price" :aria-label="t('tax.copy', { amount: formatYen(result) })" @click="copy">
      {{ price ? formatYen(result) : '—' }}
    </button>
  </div>
</template>

<script setup lang="ts">
import { copyToClipboard, useQuasar } from 'quasar'
import { computed, ref, useId } from 'vue'
import { useI18n } from 'vue-i18n'

import { withTax, type TaxRounding } from 'src/core/tax'
import { regroupInput, shownYen } from 'src/digits'
import { formatYen } from 'src/i18n'
import { useMeta } from 'src/stores/meta'

const { t } = useI18n()
const $q = useQuasar()
const meta = useMeta()

const inputId = useId()
const el = ref<HTMLInputElement | null>(null)
const price = ref(0)
/** 正打着的原文（同 AmountInput）：删掉首位后后面的 0 先留着 */
const typed = ref('')
const shown = computed(() => shownYen(price.value, typed.value))

/** 第二档税率。0 ＝ 没有，那颗税率就只是字、点不动 */
const alt = computed(() => meta.setting<number>('tax_rate_alt', 10))
const onAlt = ref(false)
const rate = computed(() => (onAlt.value && alt.value ? alt.value : meta.setting<number>('tax_rate', 8)))
const result = computed(() => withTax(price.value, rate.value, meta.setting<TaxRounding>('tax_rounding', 'floor')))

function onInput(e: Event) {
  if ((e as InputEvent).isComposing) return      // 输入法拼字中，等 compositionend
  const next = regroupInput(e, shown.value)
  typed.value = next.text
  price.value = next.value
}

/** 清掉接着算下一样：光标留在框里 */
function clear() {
  price.value = 0
  typed.value = ''
  el.value?.focus()
}

/** 复制的是光数字，粘进「调整」那格就能用。Quasar 这个在局域网 http 下也复制得了 */
async function copy() {
  const n = result.value
  try {
    await copyToClipboard(String(n))
    $q.notify({ type: 'positive', message: t('tax.copied', { n: n.toLocaleString('en-US') }), timeout: 1500 })
  } catch {
    $q.notify({ type: 'negative', message: t('tax.copyFailed') })
  }
}
</script>

<style scoped>
.tax {
  padding: 4px 6px 4px 16px;
  color: var(--nagaya-ink-2);
}
.tag {
  flex: 0 0 auto;
  margin-right: 8px;
  font-size: 14px;
}
.box {
  flex: 1 1 0;
  min-width: 0;
  height: 38px;
  border-radius: var(--nagaya-r-sm);
  background: var(--nagaya-fill);
}
.box:focus-within { box-shadow: inset 0 0 0 1.5px var(--nagaya-accent); }
.box input {
  flex: 1 1 0;
  width: 0;
  height: 44px;                 /* 看着 38，点得到的是 44 */
  padding: 0 0 0 10px;
  border: none;
  outline: none;
  background: transparent;
  color: var(--nagaya-ink);
  font: inherit;
  font-size: 18px;
  font-weight: 500;
}
.box input::placeholder { color: var(--nagaya-ink-4); font-size: 16px; font-weight: 400; }
button {
  border: none;
  background: none;
  color: inherit;
  font: inherit;
  cursor: pointer;
}
.clear {
  flex: 0 0 auto;
  width: 28px;
  height: 44px;
  padding: 0;
  color: var(--nagaya-ink-4);
}
.rate {
  flex: 0 0 auto;
  height: 44px;
  padding: 0 0 0 6px;
  line-height: 44px;
  font-size: 15px;
  white-space: nowrap;
}
/* 点得动的那种垫一层底，不然看不出能换档 */
button.rate span {
  padding: 5px 9px;
  border-radius: var(--nagaya-r-pill);
  background: var(--nagaya-fill);
}
button.rate:active span { background: var(--nagaya-fill-2); }
.eq { flex: 0 0 auto; padding: 0 0 0 4px; }
.out {
  flex: 0 0 auto;
  min-width: 44px;
  height: 44px;
  padding: 0 6px 0 4px;
  border-radius: var(--nagaya-r-sm);
  color: var(--nagaya-accent);
  font-size: var(--nagaya-fs-figure-s);
  font-weight: 600;
  text-align: right;
  white-space: nowrap;
}
/* 两头都缩一号，六位数的价在窄屏上也看得全 */
.long .out { font-size: var(--nagaya-fs-title); }
.long .box input { font-size: 16px; }
.out:active { background: var(--nagaya-press); }
.out:disabled { color: var(--nagaya-ink-4); font-weight: 400; cursor: default; }
</style>
