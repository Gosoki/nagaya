<!--
  备忘 —— 「记一笔」那屏上，支出/收入/转账之后的第四格。

  装的是**不随某一笔账走**的事：水费隔月收、网费合同哪天到期、备用钥匙在哪。
  这些写进某一笔的备注里，下个月就找不着了。

  分两块：
    * 固定费那几项是一份现成的清单，直接摆出来，各带一条常驻备注（存在分类上）
    * 清单之外的自己加（存在 memo 表里）

  没有保存按钮 —— 和固定费面板一个规矩：离开输入框就存。
-->
<template>
  <div ref="root">
    <div class="bill-section">
      <q-item dense class="section-head">
        <q-item-section>{{ t('memo.fixed') }}</q-item-section>
        <q-item-section side class="text-caption" :class="failed ? 'text-negative' : 'text-grey-6'">
          <div class="row items-center">
            <q-spinner v-if="busy" size="14px" class="q-mr-xs" />
            {{ busy ? t('monthly.saving') : failed ? t('monthly.unsaved', { n: failed }) : t('monthly.autoSaved') }}
          </div>
        </q-item-section>
      </q-item>

      <q-list separator>
        <q-item v-for="c in meta.monthlyCategories" :key="c.id" class="memo-row">
          <q-item-section avatar class="fixed-icon">
            <q-avatar size="30px" :style="{ background: c.color }" text-color="white">
              <q-icon :name="c.icon" size="16px" />
            </q-avatar>
          </q-item-section>
          <q-item-section>
            <!-- 这一屏只管备注，不出现金额 —— 钱在账单那边，
                 同一个数在两处显示，迟早有一天对不上 -->
            <q-item-label class="fixed-name">{{ c.name }}</q-item-label>
            <textarea
              class="note"
              rows="1"
              :value="memos.text(`cat:${c.id}`)"
              :placeholder="t('memo.notePlaceholder')"
              @input="onType(`cat:${c.id}`, $event)"
              @blur="save(`cat:${c.id}`)"
            />
            <MemoClash :k="`cat:${c.id}`" @pick="(mine) => pick(`cat:${c.id}`, mine)" />
          </q-item-section>
        </q-item>
      </q-list>
    </div>

    <div class="bill-section">
      <q-item dense class="section-head">
        <q-item-section>{{ t('memo.others') }}</q-item-section>
      </q-item>

      <q-list v-if="memos.items.length" separator>
        <!-- data-title 是 E2E 的锚点：名字在输入框里，按文本内容找不到这一行 -->
        <q-item v-for="m in memos.items" :key="m.id" class="memo-row" :data-title="m.title">
          <q-item-section>
            <q-item-label class="row items-center no-wrap">
              <input
                class="memo-title col"
                :value="memos.text(`memo:${m.id}:title`)"
                :placeholder="t('memo.namePlaceholder')"
                @input="onType(`memo:${m.id}:title`, $event)"
                @blur="saveTitle(m)"
              />
              <q-btn
                dense flat round size="sm" icon="delete_outline" color="grey-6"
                :aria-label="t('memo.removeItem')"
                @click="removeMemo(m)"
              />
            </q-item-label>
            <MemoClash :k="`memo:${m.id}:title`" @pick="(mine) => pick(`memo:${m.id}:title`, mine)" />
            <textarea
              class="note"
              rows="1"
              :value="memos.text(`memo:${m.id}:body`)"
              :placeholder="t('memo.notePlaceholder')"
              @input="onType(`memo:${m.id}:body`, $event)"
              @blur="save(`memo:${m.id}:body`)"
            />
            <MemoClash :k="`memo:${m.id}:body`" @pick="(mine) => pick(`memo:${m.id}:body`, mine)" />
          </q-item-section>
        </q-item>
      </q-list>
      <div v-else-if="memos.loaded" class="text-caption text-grey-6 q-px-md q-pb-md">
        {{ t('memo.empty') }}
      </div>
      <!-- 没取到和没写过是两回事。放在列表后面、不和它二选一：没取到时照样能加，加的那条看得见 -->
      <template v-if="!memos.loaded">
        <div v-if="memos.pending" class="q-px-md q-pb-md">
          <q-skeleton v-for="w in ['40%', '65%']" :key="w" type="text" :width="w" />
        </div>
        <div v-else-if="memos.lastError" class="row items-center no-wrap q-pl-md q-pr-sm">
          <div class="col text-caption text-negative">{{ memos.lastError }}</div>
          <q-btn flat no-caps color="primary" class="retry" :label="t('common.retry')" @click="load" />
        </div>
      </template>

      <div class="row items-center q-px-md q-py-sm add-row">
        <q-icon name="add" size="18px" class="text-grey-6 q-mr-sm" />
        <input
          v-model="newTitle"
          class="new-name col"
          :data-typed="newTitle.trim() ? '' : undefined"
          type="text"
          maxlength="30"
          :placeholder="t('memo.namePlaceholder')"
          @keydown.enter="isSubmitEnter($event) && addMemo()"
        />
        <q-btn
          dense flat no-caps color="primary"
          :disable="!newTitle.trim()"
          :loading="adding"
          :label="t('memo.addItem')"
          @click="addMemo"
        />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { useQuasar } from 'quasar'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import { errorText } from 'src/api/client'
import type { Memo } from 'src/api/types'
import { blurActive } from 'src/blurActive'
import MemoClash from 'src/components/MemoClash.vue'
import { askToLose } from 'src/composables/askButtons'
import { isSubmitEnter } from 'src/html'
import { type MemoKey, useMemos } from 'src/stores/memos'
import { useMeta } from 'src/stores/meta'

const { t } = useI18n()
const $q = useQuasar()
const meta = useMeta()
const memos = useMemos()

const removing = ref(false)
const busy = computed(() => removing.value || memos.saving.size > 0)
/** 没存上的有几格。字和「没存上」都记在 store 里，切走再回来还在 */
const failed = computed(() => memos.failed)

function onType(key: MemoKey, e: Event) {
  const el = e.target as HTMLInputElement | HTMLTextAreaElement
  memos.type(key, el.value)
  if (el.tagName === 'TEXTAREA') size(el as HTMLTextAreaElement)
}

/** 没存上要说清是**备忘**没存上：多半是切走那一下存的，人已经站在别处了，这一屏的标题条看不见 */
async function run(key: MemoKey, saving: Promise<void>) {
  try {
    await saving
    if (memos.theirs(key) !== null) sayFailed(t('errors.text_changed'))
  } catch (e) {
    sayFailed(errorText(e))
  }
}
const sayFailed = (reason: string) =>
  $q.notify({ type: 'negative', message: t('memo.failed', { reason }), timeout: 5000 })

function save(key: MemoKey) {
  // 两份已经摆着等人选、也说过没存上了：再存还是同一个结果，别又弹一遍
  if (memos.theirs(key) !== null && memos.drafts.get(key)?.failed) return
  void run(key, memos.save(key))
}
/** 别人也改了同一格，选了用哪一份。框里的字可能换了，高度跟着重量 */
const pick = (key: MemoKey, mine: boolean) => void run(key, memos.settle(key, mine)).then(sizeAll)

const newTitle = ref('')
const adding = ref(false)

const load = () => void memos.load().then(() => memos.retry()).then(sizeAll).catch(() => {})

onMounted(() => {
  load()
  void sizeAll()
})
// 打完字直接点顶上的「支出」：框还没失焦这一面就卸载了，那句话就没了
onBeforeUnmount(blurActive)
// 写到一半直接切去别的 app、划掉：等不到失焦，先存一遍
const onHide = () => {
  if (document.visibilityState !== 'hidden') return
  for (const [key, d] of [...memos.drafts]) if (!key.endsWith(':title') || d.text.trim()) save(key)
}
onMounted(() => document.addEventListener('visibilitychange', onHide))
onBeforeUnmount(() => document.removeEventListener('visibilitychange', onHide))
// 分类的备注是随 meta 一起来的，可能比这个组件挂载还晚
watch([() => meta.categories, () => memos.items], sizeAll, { deep: true })

/** 一行文字就一行高，写多了自己长 —— 固定高度要么浪费半屏，要么看不全 */
const root = ref<HTMLElement | null>(null)

function size(el: HTMLTextAreaElement) {
  el.style.height = 'auto'
  el.style.height = `${el.scrollHeight}px`
}

/**
 * **进来时也要量一遍。**
 * 只在 input 时长高的话，页面一打开那些多行的备注全被 rows=1 截掉半截 ——
 * 而这一屏上本来就存着的内容比现打的多得多
 */
async function sizeAll() {
  await nextTick()
  const el = root.value
  if (!el) return
  // 量的时候每一框先缩回去再撑开，浏览器会跟着挪滚动位置（页面变短被夹回去、滚动锚定）：
  // 撑住原来的高度，量完把位置放回去
  const y = window.scrollY
  el.style.minHeight = `${el.offsetHeight}px`
  el.querySelectorAll('textarea').forEach((x) => size(x))
  el.style.minHeight = ''
  if (window.scrollY !== y) window.scrollTo(0, y)
}

/** 名字清空了就放掉、框里写回原来的 —— 空着的框看上去像这条备忘没了名字 */
function saveTitle(m: Memo) {
  const key: MemoKey = `memo:${m.id}:title`
  if (!memos.text(key).trim()) memos.drafts.delete(key)
  else save(key)
}

async function addMemo() {
  const title = newTitle.value.trim()
  // 回车是 keydown：按久一点会自动连发，在途的那一个没回来之前别再建
  if (!title || adding.value) return
  adding.value = true
  try {
    await memos.create(title)
    newTitle.value = ''
  } catch (e) {
    $q.notify({ type: 'negative', message: errorText(e) })
  } finally {
    adding.value = false
  }
}

function removeMemo(m: Memo) {
  // 「确定」连点两下 onOk 会跑两遍：第二遍的 DELETE 是 404，刚删成又弹一条「找不到了」
  let fired = false
  $q.dialog({ title: t('memo.removeItem'), message: t('memo.removeAsk', { name: m.title }), ...askToLose(t('common.delete')) })
    .onOk(async () => {
      if (fired) return
      fired = true
      removing.value = true
      try {
        await memos.remove(m.id)
        $q.notify({ type: 'positive', message: t('memo.removed', { name: m.title }), timeout: 1500 })
      } catch (e) {
        $q.notify({ type: 'negative', message: errorText(e), timeout: 5000 })
      } finally {
        removing.value = false
      }
    })
}
</script>

<style scoped>
.retry { min-height: 44px; }
.memo-row { padding-top: 6px; padding-bottom: 6px; }
/* 固定费那几项的名字和下面自己加的一样大；备注写了好几行时图标跟着名字，不掉到中间去 */
.fixed-name { font-size: 16px; }
.fixed-icon { justify-content: flex-start; }
/* 看着还是小图标、一个词，手指点得到的有 44 */
.memo-row .q-btn::after,
.add-row .q-btn::after { content: ''; position: absolute; inset: 50% auto auto 50%; width: max(100%, 44px); height: 44px; transform: translate(-50%, -50%); }
/* 删除那颗往上挪一点：底下紧挨着备注框，居中的话会盖住它的右上角 */
.memo-row .q-btn::after { transform: translate(-50%, calc(-50% - 5px)); }
/* 备注框长得像一行字，不像个表单控件 —— 这一屏是拿来读的，不是拿来填表的 */
.note {
  width: 100%;
  border: none;
  outline: none;
  background: transparent;
  resize: none;
  overflow: hidden;
  padding: 2px 0 0;
  font: inherit;
  font-size: 16px;           /* 16 是 iOS 的底线：再小一点，聚焦时整页会被放大 */
  line-height: 1.5;
  color: var(--nagaya-ink-2);
}
.note::placeholder { color: var(--nagaya-ink-4); }
.memo-title {
  border: none;
  outline: none;
  background: transparent;
  font: inherit;
  font-size: 16px;           /* 16 是 iOS 的底线：再小一点，聚焦时整页会被放大 */
  /* 手指点得到的有 44 高，排版还是一行字的高度 */
  padding: 13px 0;
  margin: -13px 0;
  color: inherit;
}
.memo-title::placeholder { color: var(--nagaya-ink-4); }
.add-row { border-top: 1px solid var(--nagaya-line); min-height: var(--nagaya-add-row-h); }
.new-name {
  border: none;
  outline: none;
  background: transparent;
  font-size: 16px;           /* 16 是 iOS 的底线：再小一点，聚焦时整页会被放大 */
  padding: 6px 0;
  color: inherit;
}
.new-name::placeholder { color: var(--nagaya-ink-4); }
</style>
