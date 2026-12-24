<!--
  固定费的设置 —— 管的是**这份清单本身**，不是这一期填多少钱。

  每期填多少在账单那页的固定费面板；这里定的是：有哪几项、各自谁垫、
  哪几项每期金额都一样。
-->
<template>
  <q-list separator>
    <q-item v-for="c in items" :key="c.id" class="fixed-row" :data-name="c.name">
      <q-item-section avatar>
        <!-- 点图标就能换。图标和颜色摆在一个弹层里：这一格显示的就是它俩合起来的样子，
             分两处改的话要来回试 -->
        <button class="icon-btn" :aria-label="t('monthly.icon')">
          <q-avatar size="30px" :style="{ background: c.color }" text-color="white">
            <q-icon :name="c.icon" size="16px" />
          </q-avatar>
          <q-menu>
            <div class="picker q-pa-sm">
              <div class="text-caption text-grey-6 q-mb-xs">{{ t('monthly.icon') }}</div>
              <div class="icons">
                <button
                  v-for="(name, i) in ICONS"
                  :key="name"
                  class="icon-cell"
                  :class="{ on: c.icon === name }"
                  :aria-label="`${t('monthly.icon')} ${i + 1}`"
                  @click="save(c, { icon: name })"
                >
                  <q-icon :name="name" size="20px" />
                </button>
              </div>
              <div class="text-caption text-grey-6 q-mt-sm q-mb-xs">{{ t('monthly.color') }}</div>
              <div class="colors">
                <button
                  v-for="(hex, i) in CATEGORY_COLORS"
                  :key="hex"
                  class="color-cell"
                  :class="{ on: c.color.toLowerCase() === hex }"
                  :style="{ background: hex }"
                  :aria-label="`${t('monthly.color')} ${i + 1}`"
                  @click="save(c, { color: hex })"
                />
              </div>
            </div>
          </q-menu>
        </button>
      </q-item-section>
      <q-item-section>
        <q-item-label class="row items-center no-wrap">
          <input
            class="name col"
            type="text"
            maxlength="20"
            :aria-label="c.name"
            :value="c.name"
            @blur="rename(c, $event.target as HTMLInputElement)"
          />
          <q-btn
            dense flat round size="sm" icon="delete_outline" color="grey-6"
            :aria-label="t('monthly.removeItem')"
            @click="remove(c)"
          />
        </q-item-label>
        <q-item-label class="row items-center no-wrap q-mt-xs">
          <div class="text-caption text-grey-6">{{ t('entry.payer') }}</div>
          <PickMenu
            :name="`${c.name} ${t('entry.payer')}`"
            :model-value="c.default_payer_id"
            :options="payers"
            :fallback="payerLabel(c)"
            :danger="payerGone(c)"
            @pick="(id) => save(c, { default_payer_id: id })"
          />
          <q-space />
          <div class="text-caption text-grey-6 q-mr-xs">{{ t('monthly.sameAsLast') }}</div>
          <q-toggle
            dense
            :aria-label="`${c.name} ${t('monthly.sameAsLast')}`"
            :model-value="c.same_as_last"
            @update:model-value="(v: boolean) => save(c, { same_as_last: v })"
          />
        </q-item-label>
      </q-item-section>
    </q-item>
  </q-list>

  <div class="row items-center q-px-md add-row">
    <q-icon name="add" size="18px" class="text-grey-6 q-mr-sm" />
    <input
      v-model="newName"
      class="new-name col"
      :data-typed="newName.trim() ? '' : undefined"
      type="text"
      maxlength="20"
      :placeholder="t('monthly.addPlaceholder')"
      :aria-label="t('monthly.addPlaceholder')"
      @keydown.enter.stop="isSubmitEnter($event) && add()"
    />
    <q-btn
      dense flat no-caps color="primary"
      :disable="!newName.trim()"
      :loading="adding"
      :label="t('monthly.addItem')"
      @click="add"
    />
  </div>

  <!-- 删掉只是归档（历史账目还要显示它的名字），所以随时捡得回来 -->
  <template v-if="removed.length">
    <button class="set-row removed-head" type="button" :aria-expanded="showRemoved" @click="showRemoved = !showRemoved">
      <span class="col text-grey-7">{{ t('monthly.removedItems', { n: removed.length }) }}</span>
      <q-icon :name="showRemoved ? 'expand_less' : 'expand_more'" size="20px" class="text-grey-5" />
    </button>
    <template v-if="showRemoved">
      <div v-for="c in removed" :key="c.id" class="set-row removed-row" :data-name="c.name">
        <q-avatar size="30px" class="dim" :style="{ background: c.color }" text-color="white">
          <q-icon :name="c.icon" size="16px" />
        </q-avatar>
        <span class="col set-label">{{ c.name }}</span>
        <button class="set-link" type="button" @click="restore(c)">{{ t('monthly.restoreItem') }}</button>
      </div>
    </template>
  </template>
</template>

<script setup lang="ts">
import { useQuasar } from 'quasar'
import { computed, onBeforeUnmount, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { api, errorText } from 'src/api/client'
import type { Category } from 'src/api/types'
import { blurActive } from 'src/blurActive'
import PickMenu from 'src/components/settings/PickMenu.vue'
import { askToLose } from 'src/composables/askButtons'
import { isSubmitEnter } from 'src/html'
import { useMeta } from 'src/stores/meta'
import { CATEGORY_COLORS } from 'src/palette'
import { holdReload } from 'src/unsaved'

/** 图标候选：合租里真会出现的那些项。够用就行，不做成一个图标库浏览器 */
const ICONS = [
  'home', 'bolt', 'local_fire_department', 'water_drop', 'wifi',
  'router', 'propane_tank', 'ac_unit', 'local_parking', 'directions_car',
  'tv', 'subscriptions', 'phone_iphone', 'local_laundry_service', 'cleaning_services',
  'key', 'shopping_basket', 'receipt_long',
]
const { t } = useI18n()
const $q = useQuasar()
const meta = useMeta()

const newName = ref('')
const adding = ref(false)
onBeforeUnmount(holdReload(() => Boolean(newName.value.trim())))

const items = computed(() => meta.monthlyCategories)
/** 删掉的（归档的）固定费。日常分类的归档不归这儿管 */
const removed = computed(() => meta.categories.filter((c) => c.monthly && c.archived))
const showRemoved = ref(false)
const payers = computed(() => [
  { value: null as number | null, label: t('settings.none') },
  ...meta.activeMembers.map((m) => ({ value: m.id as number | null, label: m.display_name })),
])
/** 这一项的垫付人已经搬走：标红、写明（「和上期一样」这一项会因此停下，见 carry） */
const payerGone = (c: Category) =>
  c.default_payer_id !== null && meta.byId[c.default_payer_id]?.is_active === false
const payerLabel = (c: Category) =>
  c.default_payer_id === null
    ? ''
    : `${meta.byId[c.default_payer_id]?.display_name ?? String(c.default_payer_id)}${payerGone(c) ? t('settings.memberLeft') : ''}`

/** 存一个字段。**成功与否要说得出来** —— 调用方靠返回值决定后面还做不做 */
async function save(c: Category, patch: Record<string, unknown>): Promise<boolean> {
  blurActive()          // 名字改到一半点了颜色、开关：先存名字
  try {
    const saved = await api.patch<Category>(`/api/categories/${c.id}`, patch)
    meta.patch('categories', saved)
    return true
  } catch (e) {
    $q.notify({ type: 'negative', message: errorText(e), timeout: 5000 })
    return false
  }
}

/** 改名。清空了、或者存不上（重名、断网），框里写回生效的那个名字 ——
 *  不然框里写着「网费」，面板和账单上它还叫「电费」 */
async function rename(c: Category, el: HTMLInputElement) {
  const name = el.value.trim()
  if (!name || name === c.name) {
    el.value = c.name
    return
  }
  if (!(await save(c, { name }))) el.value = c.name
}

/** 比名字用：全角半角、大小写都抹平（和后端 monthly.py 的 _norm 同一个口径） */
const norm = (name: string) => name.normalize('NFKC').toLowerCase().trim()

async function add() {
  const name = newName.value.trim()
  if (!name || adding.value) return
  // 先看在用的：后端只按原样比重名，「NHK」在用时再加「ＮＨＫ」会放行，删掉过的那个也会被恢复出来，
  // 清单里就并排两项几乎一样的，两边都能填、都进账单
  const live = items.value.find((c) => norm(c.name) === norm(name))
  if (live) {
    $q.notify({ type: 'negative', message: t('errors.name_taken', { name: live.name }) })
    return
  }
  adding.value = true
  try {
    // 加的是删掉过的那一项：恢复旧的。新建一个同名的话，它的历史和备注都接不上，
    // 旧的那个还占着「已删掉的」、再也恢复不了（重名）
    const old = removed.value.find((c) => norm(c.name) === norm(name))
    if (old) {
      if (!(await restore(old))) return
      newName.value = ''
      $q.notify({ type: 'positive', message: t('monthly.restoredOld', { name: old.name }), timeout: 3000 })
      return
    }
    await api.post('/api/categories', {
      name,
      monthly: true,
      display_order: 100 + items.value.length,
    })
    newName.value = ''
    await meta.load()
    $q.notify({ type: 'positive', message: t('monthly.added'), timeout: 2000 })
  } catch (e) {
    $q.notify({ type: 'negative', message: errorText(e) })
  } finally {
    adding.value = false
  }
}

async function restore(c: Category): Promise<boolean> {
  if (!(await save(c, { archived: false }))) return false
  await meta.load()
  return true
}

/**
 * 删掉一项 —— **归档，不是真删**：它名下的历史账目还要显示原来的名字。
 * 给一次撤销的机会，误删一项的代价不该是「去数据库里捞」。
 */
function remove(c: Category) {
  // 「确定」连点两下 onOk 会跑两遍 —— 第二遍直接丢掉，不然就是两条「已删掉」
  let fired = false
  $q.dialog({
    title: t('monthly.removeItem'),
    message: t('monthly.removeConfirm', { name: c.name }),
    ...askToLose(t('common.delete')),
  }).onOk(async () => {
    if (fired) return
    fired = true
    // save() 自己已经把错弹出来了。这里必须看它的脸色：原来无论成没成都照样
    // 弹一句绿色的「已删掉」，而那个撤销按钮点下去还会再静默失败一次
    if (!(await save(c, { archived: true }))) return
    await meta.load()
    $q.notify({
      type: 'positive',
      message: t('monthly.removed', { name: c.name }),
      timeout: 6000,
      actions: [
        {
          label: t('common.undo'),
          color: 'white',
          handler: () => void restore(c),
        },
      ],
    })
  })
}
</script>

<style scoped>
.fixed-row { padding-top: 8px; padding-bottom: 8px; }
.icon-btn { border: none; background: none; padding: 0; cursor: pointer; line-height: 0; }
.picker { width: 232px; }
.icons { display: grid; grid-template-columns: repeat(6, 1fr); gap: 4px; }
.icon-cell {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 34px;
  border: none;
  border-radius: 6px;
  background: var(--nagaya-fill);
  color: var(--nagaya-ink-2);
  cursor: pointer;
}
.icon-cell.on { background: var(--q-primary); color: var(--nagaya-on-fill); }
.colors { display: flex; flex-wrap: wrap; gap: 6px; }
.color-cell {
  width: 26px;
  height: 26px;
  border-radius: 13px;
  border: none;
  padding: 0;
  cursor: pointer;
}
.color-cell.on { box-shadow: 0 0 0 2px var(--nagaya-surface) inset, 0 0 0 2px var(--nagaya-ink-2); }
.name,
.new-name {
  border: none;
  outline: none;
  background: transparent;
  font: inherit;
  font-size: 16px;           /* 16 是 iOS 的底线：再小一点，聚焦时整页会被放大 */
  padding: 0;
  color: inherit;
}
.new-name { padding: 6px 0; }
.new-name::placeholder { color: var(--nagaya-ink-4); }
.add-row { border-top: 1px solid var(--nagaya-line); min-height: var(--nagaya-add-row-h); }
.removed-head { width: 100%; border-top: 1px solid var(--nagaya-line); }
.dim { opacity: 0.45; }
</style>
