<!--
  消费税小算盘：税前单价 × 个数 × 税率 ＝ 税后多少。画在底栏里，「记入账」正上方。

  **只算给人看**：不进金额、不进账、哪儿也不存。所以长得安静 —— 比上面的表单轻一档，
  不拿类型色，也没有「填进去」按钮；要用那个数，点一下就复制走。
-->
<template>
  <div class="tax row items-center" :class="{ long: formatYen(result).length >= 8 }" role="group" :aria-label="t('tax.title')">
    <div class="box price row items-center no-wrap" :style="{ '--digits': shown.length }">
      <input
        ref="el"
        class="num"
        type="text"
        inputmode="numeric"
        enterkeyhint="done"
        :aria-label="t('tax.price')"
        :placeholder="t('tax.price')"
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
    <span class="op">×</span>
    <label class="box qty row items-center no-wrap">
      <input
        ref="qtyEl"
        class="num"
        type="text"
        inputmode="numeric"
        enterkeyhint="done"
        :aria-label="t('tax.qty')"
        placeholder="1"
        :value="qtyText"
        @input="onQty"
        @compositionend="onQty"
        @focus="qtyEl?.select()"
        @blur="qtyText = String(qty)"
        @keydown.enter="qtyEl?.blur()"
      />
      <span class="unit" aria-hidden="true">{{ t('tax.unit') }}</span>
    </label>
    <span class="op">×</span>
    <button v-if="alt" class="rate num" type="button" :aria-label="t('tax.switch', { n: 100 + rate })" @click="onAlt = !onAlt">
      <span>{{ 100 + rate }}%</span>
    </button>
    <span v-else class="rate num">{{ 100 + rate }}%</span>
    <span class="op">=</span>
    <button class="out num" type="button" :disabled="!price" :aria-label="t('tax.copy', { amount: formatYen(result) })" @click="copy">
      {{ price ? formatYen(result) : '—' }}
    </button>
  </div>
</template>

<script setup lang="ts">
import { copyToClipboard, useQuasar } from 'quasar'
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { withTax, type TaxRounding } from 'src/core/tax'
import { digitsOf, regroupInput, shownYen } from 'src/digits'
import { formatYen } from 'src/i18n'
import { useMeta } from 'src/stores/meta'

const { t } = useI18n()
const $q = useQuasar()
const meta = useMeta()

const el = ref<HTMLInputElement | null>(null)
const price = ref(0)
/** 正打着的原文（同 AmountInput）：删掉首位后后面的 0 先留着 */
const typed = ref('')
const shown = computed(() => shownYen(price.value, typed.value))

const qtyEl = ref<HTMLInputElement | null>(null)
/** 个数框里的字。删空了还没打新的时候先按 1 算，离开那一格补回 1 */
const qtyText = ref('1')
const qty = computed(() => Number(qtyText.value) || 1)

/** 第二档税率。0 ＝ 没有，那颗税率就只是字、点不动 */
const alt = computed(() => meta.setting<number>('tax_rate_alt', 10))
const onAlt = ref(false)
const rate = computed(() => (onAlt.value && alt.value ? alt.value : meta.setting<number>('tax_rate', 8)))
/** 先乘个数再加税，零头只舍一次：小票上的税是按这一档税率的总价算的，不是一件一件算 */
const result = computed(() => withTax(price.value * qty.value, rate.value, meta.setting<TaxRounding>('tax_rounding', 'floor')))

function onInput(e: Event) {
  if ((e as InputEvent).isComposing) return      // 输入法拼字中，等 compositionend
  const next = regroupInput(e, shown.value)
  typed.value = next.text
  price.value = next.value
}

function onQty(e: Event) {
  if ((e as InputEvent).isComposing) return
  const input = e.target as HTMLInputElement
  qtyText.value = digitsOf(input.value).slice(0, 3)
  input.value = qtyText.value
}

/** 清掉接着算下一样：个数也回到 1（不然下一样会悄悄按上一样的个数算），光标留在单价框里 */
function clear() {
  price.value = 0
  qtyText.value = '1'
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
  margin-bottom: 6px;
  color: var(--nagaya-ink-2);
}
.op { flex: 0 0 auto; width: 16px; text-align: center; }
.box {
  min-width: 0;
  height: 38px;
  border-radius: var(--nagaya-r-sm);
  background: var(--nagaya-fill);
}
/* 按位数要够宽度：一行摆不下时结果自己换到下一行。**谁都不截**，截掉一半的金额比没有更糟 */
.box.price { flex: 1 1 calc(var(--digits) * 9.5px + 38px); }
.box.qty { flex: 0 0 58px; padding-right: 8px; }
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
.box.qty input { padding: 0 3px 0 0; text-align: right; }
.unit { flex: 0 0 auto; font-size: 13px; }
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
  padding: 0;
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
.out {
  flex: 0 0 auto;
  min-width: 44px;
  margin-left: auto;
  height: 44px;
  padding: 0;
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
/* 最窄的那几种手机：清空让给数字（点进框里本来就是全选，直接打就行） */
@media (max-width: 359px) {
  .clear { display: none; }
  .box.price { flex-basis: calc(var(--digits) * 9.5px + 10px); }
  .op { width: 13px; }
}
.out:active { background: var(--nagaya-press); }
.out:disabled { color: var(--nagaya-ink-4); font-weight: 400; cursor: default; }
</style>
