<!--
  记一笔 —— PWA 打开的默认页（D16），也是整个 app 最该快的一屏。

  验收标准（SPEC §7.4）：常见场景 ≤ 3 次点击 + 1 次输入。
  金额 → 分类 → 保存，付款人和分摊默认折叠着，不展开也能存。

  顶上那条四格（支出 / 收入 / 转账 / 备忘）由布局画在固定顶栏里，见 AddTabs.vue。
-->
<template>
  <q-page class="page">
    <!-- 编辑模式：顶上一条返回 + 这笔在哪张账单上。
         「已出账也能改」这件事必须当场说清楚差额去哪了，否则没人敢按保存 -->
    <div v-if="editingId !== null" class="page-head">
      <q-btn dense flat round icon="arrow_back" :aria-label="t('common.back')" @click="goBack" />
      <div class="col text-weight-medium">{{ t('entry.editTitle') }}</div>
    </div>
    <!-- 记新账时这条在固定顶栏里（布局画的，见 AddTabs）。改一笔已有的账时
         顶栏不画它 —— 那一屏顶上站着返回条，类型就在这儿选，没有备忘那一格 -->
    <q-btn-toggle
      v-if="loaded"
      v-model="kind"
      spread no-caps unelevated
      :toggle-color="kindPalette"
      class="kind-toggle"
      :options="kindOptions"
      :inert="patching"
    />

    <!-- 备忘和「支出/收入/转账」同一级：不随某一笔账走的事（水费隔月收、
         备用钥匙在哪）写在这儿。它不是一种账，所以选中时是中性灰，
         不借用任何一种记账类型的颜色 -->
    <MemoPanel v-if="showMemo" />
    <!-- 改旧账：那笔还没取到之前只画个样子。原来先露出一张能打字的 ¥0 空表单，
         慢网下打进去的字等数据一到就被冲掉 -->
    <div v-if="!ready" class="card q-pa-md" aria-busy="true">
      <q-skeleton type="text" width="40%" height="28px" />
      <q-skeleton class="q-mx-auto q-my-md" width="45%" height="46px" />
      <q-skeleton v-for="i in 3" :key="i" class="q-mt-md" height="36px" />
    </div>
    <!-- 表单用 v-show 不用 v-if：去备忘看一眼「水费隔月收」再回来，填的都得在 -->
    <div v-else v-show="!showMemo" class="form-pane" :inert="patching">

    <!-- 两张卡片：上面一张是「这笔是什么」（备注、日期、金额、分类），
         下面一张是「谁出的钱、怎么分」。 -->
    <div class="card entry-card">
    <!-- 备注和日期摆在最上面：它们是「这笔是什么、哪天的」，
         先交代清楚再填钱，比夹在中间容易被忽略强 -->
    <div class="q-px-md">
      <div class="row items-center no-wrap field">
        <q-input
          v-model="title"
          dense borderless
          class="col"
          :placeholder="isHelpBuy ? t('entry.helpTitle') : t('entry.title')"
          maxlength="40"
          enterkeyhint="done"
          @keydown.enter="onEnter"
        />
        <q-btn dense flat no-caps icon="event" :label="dateLabel" class="text-grey-7 date-btn">
          <q-popup-proxy ref="datePop" cover transition-show="scale">
            <div class="date-pop" @click="onDateTap">
              <!-- no-unset：点一下已经选中的那天，q-date 默认是「取消选择」→ 发 null，
                   日期标签当场 null.slice 抛错，整页渲染成空白 -->
              <q-date v-model="date" mask="YYYY-MM-DD" today-btn minimal no-unset :options="dateAllowed" />
              <!-- 已出过账的日期选不了：那张单子锁着，记进去也不会出现在上面，
                   只会让人以为补上了。要补记就写在备注里 -->
              <div v-if="minDate && editingId === null" class="text-caption text-grey-7 q-pa-sm date-hint">
                {{ t('entry.dateLocked', { date: shortDate(minDate) }) }}
              </div>
            </div>
          </q-popup-proxy>
        </q-btn>
      </div>
    </div>

    <!-- 「这笔已经出过账」的提示贴着金额放：改动最可能发生在金额上，
         提示离得越近越有用。原来顶在最上面，滚一下就看不见了 -->
    <q-banner v-if="billedLabel" dense class="edit-note">
      {{ t('entry.editBilled', { label: billedLabel }) }}
    </q-banner>

    <div v-if="restored" class="restored">
      {{ t('entry.resumed') }} · <button type="button" @click="clearForm">{{ t('entry.clearForm') }}</button>
    </div>
    <AmountInput ref="amountEl" v-model="amount" :color="`var(--nagaya-kind-${kind})`" @keydown.enter="onEnter" />

    <!-- 分类：大色块网格，一点即选。只有支出分类；收入和转账都没有 -->
    <div
      v-if="kind === 'expense'"
      class="cat-grid"
      :style="{ gridTemplateColumns: `repeat(${Math.min(4, gridCategories.length)}, 1fr)` }"
    >
      <button
        v-for="c in gridCategories"
        :key="c.id"
        class="cat"
        type="button"
        :aria-pressed="categoryId === c.id"
        :class="{ on: categoryId === c.id }"
        :style="catStyle(c)"
        @click="pickCategory(c.id)"
      >
        <q-icon :name="c.icon" size="22px" :style="{ color: catIcon(c) }" />
        <span>{{ c.name }}</span>
      </button>
    </div>
    </div>

    <div class="card q-px-md">
      <!-- 谁付的 / 转给谁 / 备注 三行统一行高，中间拉细分隔线 ——
           原来它们各自飘着，看上去像三段无关的文字，不像一个表单 -->
      <div class="fields">
      <!-- 帮买：转账页里一个开关。帮人买东西和转账在余额上是一回事（Go 出钱、Kan 欠 Go），
           差在显示：帮买进 Kan 的「应担」、写着买了什么，不会被当成还款点亮「已结清」。
           存下去是一笔只算 Kan 的支出（见 core/helpBuy）；开着时两行人换成「谁付的 / 帮谁买」，
           方向和转账一样，按错了也只是显示不同，钱不会算错 -->
      <div v-if="kind === 'settlement'" class="row items-center field">
        <q-icon name="shopping_bag" size="18px" class="text-grey-6 q-mr-sm" />
        <div class="col-auto text-grey-7 label">{{ t('entry.helpBuy') }}</div>
        <q-space />
        <q-toggle v-model="helpBuy" class="help-toggle" :color="kindPalette" :aria-label="t('entry.helpBuy')" />
      </div>
      <div class="row items-center field" :class="{ miss: flagged === 'payer' }">
        <div class="col-auto text-grey-7 label">
          {{ kind === 'income' ? t('entry.receiver') : t('entry.payer') }}
        </div>
        <q-space />
        <MemberPicker v-model="payerId" :members="payerChoices" />
      </div>

      <div v-if="kind === 'settlement'" class="row items-center field" :class="{ miss: flagged === 'to' }">
        <div class="col-auto text-grey-7 label">{{ isHelpBuy ? t('entry.helpFor') : t('entry.to') }}</div>
        <q-space />
        <MemberPicker v-model="toMemberId" :members="toChoices" />
      </div>

      </div>

      <!-- 不做折叠：日常网格只剩三个按钮之后竖向空间够用，
           每人分多少一直摆在那儿，比藏在一个要点开的抽屉里踏实。
           折起来的那个抽屉还带个没用的摘要行（「Go / Kan / Zen」），白占一行 -->
      <div v-if="kind !== 'settlement'" class="split-panel">
        <!-- 支出、收入各是各的一份（key），切走再切回来从自己上次调过的起步 -->
        <SplitEditor
          :key="`${kind}-${fills}`"
          ref="splitEl"
          :amount="signedAmount"
          :members="splitMembers"
          :payer-id="payerId"
          :seed-rule="seedRule"
          :away="awayIds"
          :rotate-seed="editingId === null ? null : loaded?.rotate_seed"
          :income="kind === 'income'"
          :initial="splits[kind]"
          @change="onSplitChange"
        />
        <!-- 离家模式默认剔了谁，说出来：分摊里他是「不参与」，不写一句的话看着像是谁误点的 -->
        <AwayHint
          v-if="awayHere.length"
          :members="awayHere"
          :weights="(shown?.weights as Record<string, number>) ?? {}"
          :adjustments="(shown?.adjustments as Record<string, number>) ?? {}"
          :payer-id="payerId"
          :date="date"
          :today="today"
          @back="onBack"
        />
      </div>
    </div>

    <EntryHistory v-if="editingId !== null" :entry-id="editingId" />
    <!-- 小算盘自己一块，垫在最底下、按钮条的上面：内容不满一屏时把它推下去，拇指够得着 -->
    <q-space />
    <TaxCalc />

    <!--
      金额没填就按了「记入账」—— 别让它变成一次没反应的点击。

      按钮仍然是灰的（该填的还没填，这个信号得留着），但**点得动**：
      点了就在这儿补金额和备注，填完直接记账。不然人得先滚回屏幕上半部
      那个大数字框，而拇指正好在屏幕底下。
    -->
    <q-dialog v-model="asking">
      <q-card style="width: 92vw; max-width: 360px">
        <q-card-section class="text-subtitle1">{{ t('entry.needAmount') }}</q-card-section>
        <q-card-section class="q-pt-none">
          <AmountInput
            v-model="askAmount"
            autofocus
            :color="`var(--nagaya-kind-${kind})`"
            @keydown.enter="isSubmitEnter($event) && confirmAsk()"
          />
          <q-input
            v-model="askNote"
            class="q-mt-sm"
            type="text"
            maxlength="40"
            :label="isHelpBuy ? t('entry.helpTitle') : t('entry.title')"
            @keydown.enter="isSubmitEnter($event) && confirmAsk()"
          />
        </q-card-section>
        <q-card-actions align="right">
          <q-btn v-close-popup flat no-caps color="grey-7" :label="t('common.cancel')" />
          <q-btn
            unelevated
            no-caps
            :color="kindPalette"
            :disable="askAmount <= 0"
            :label="editingId === null ? t('entry.record') : t('entry.save')"
            @click="confirmAsk"
          />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <!-- 主操作在拇指区；合计对不上时差额就摆在按钮正上方，不用滚回去找。

         **键盘弹起来时不抬它。** 试过用 visualViewport 把它顶到键盘上沿：
         位置是对的，但 iOS 的键盘是一段动画，resize 一路分帧抛出来，
         按钮跟着一格一格挪，卡得很难看。宁可它被键盘压住 —— 收了键盘就在那儿。

         **画在底栏里**（Teleport 到 .footer-slot），不自己 fixed 定位：
         「量出底栏高度再往上摆」那套在首帧会量早一拍（安全区还没生效），
         操作条整条沉进底栏 —— 头一次进应用正好撞上。放进底栏，位置由布局定，
         也不用再和它叠 1px 防发丝缝 -->
    <Teleport defer to=".footer-slot">
    <div v-show="!showMemo" class="actions" :inert="patching">
      <div v-if="kind !== 'settlement' && splitDiff !== 0 && amount > 0" class="diff-line text-negative">
        {{ t('split.notBalanced', { n: formatYen(Math.abs(splitDiff)) }) }}
      </div>
      <div class="row">
      <q-btn
        class="col"
        :color="kindPalette"
        size="lg"
        no-caps
        unelevated
        :class="{ 'looks-off': !canSave }"
        :loading="busy"
        :label="editingId === null ? t('entry.record') : t('entry.save')"
        @click="onPrimary"
      />
      <q-btn
        v-if="editingId !== null"
        class="col-auto q-ml-sm"
        color="negative"
        size="lg"
        no-caps
        outline
        icon="delete"
        :label="t('common.delete')"
        @click="removeEntry"
      />
      </div>
    </div>
    </Teleport>
    </div>
  </q-page>
</template>

<script lang="ts">
/** 这次页面加载以来，记一笔是不是还没挂载过 */
let firstMount = true
/**
 * 触屏设备、而且是**冷启动就落在这一屏**。每次挂载问一次，问过就不再是了。
 * 「第一次挂载」还不够：从账单页冷启动、看完再点进记一笔，也是第一次挂载，
 * 那时视口早就稳了，该聚焦照样聚焦。vue-router 在历史记录里给第一条记的 back 是 null
 */
function coldTouchLaunch(): boolean {
  const first = firstMount
  firstMount = false
  const landed = (window.history.state as { back?: unknown } | null)?.back == null
  return first && landed && window.matchMedia('(pointer: coarse)').matches
}
</script>

<script setup lang="ts">
import { useQuasar, type DialogChainObject, type QPopupProxy } from 'quasar'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'

import { ApiError, api, errorText } from 'src/api/client'
import { askTo, askToLose } from 'src/composables/askButtons'
import { jstDateOf, shortDate, todayJst } from 'src/date'
import { newClientKey } from 'src/clientKey'
import { isSubmitEnter } from 'src/html'
import { formatYen } from 'src/i18n'
import { statementLabel } from 'src/statement'
import type { Entry, EntryKind, EntryPayload, Member } from 'src/api/types'
import AmountInput from 'src/components/AmountInput.vue'
import AwayHint from 'src/components/AwayHint.vue'
import EntryHistory from 'src/components/EntryHistory.vue'
import { useEntryAsks } from 'src/composables/entryAsks'
import { useSavedNotice } from 'src/composables/savedNotice'
import { needsLabelOnly } from 'src/core/entryChecks'
import { newEntryRule } from 'src/core/away'
import { dropForm, giveBack, keepForm, takeBack, takeForm, type EntryForm } from 'src/core/keptForm'
import { helpBuyFor } from 'src/core/helpBuy'
import { sendConfirmingJump } from 'src/core/entryEdit'
import { jumpFactor } from 'src/core/monthlyRows'
import MemberPicker from 'src/components/MemberPicker.vue'
import MemoPanel from 'src/components/MemoPanel.vue'
import SplitEditor from 'src/components/SplitEditor.vue'
import TaxCalc from 'src/components/TaxCalc.vue'
import { defaultPayer } from 'src/prefs'
import { holdReload } from 'src/unsaved'
import { KIND_PALETTE } from 'src/theme'
import { useAuth } from 'src/stores/auth'
import { shouldKeepAsDraft, useDrafts } from 'src/stores/drafts'
import { useLedger } from 'src/stores/ledger'
import { useMeta } from 'src/stores/meta'
import { useNav } from 'src/stores/nav'

const { t } = useI18n()
const $q = useQuasar()
const route = useRoute()
const router = useRouter()
const meta = useMeta()
const ledger = useLedger()
const nav = useNav()
const drafts = useDrafts()
const auth = useAuth()
const { notifySaved } = useSavedNotice()
const { payerHereOk, transferOk } = useEntryAsks()

type Rule = Record<string, unknown>

/** 改一笔已有的账时，类型是那笔账自己的 —— 不能去动记新账那边存着的选择 */
const editKind = ref<EntryKind>('expense')
const amount = ref(0)
const categoryId = ref<number | null>(null)
const toMemberId = ref<number | null>(null)
/** 转账页上那个「帮买」开关（见模板里那段注释） */
const helpBuy = ref(false)
const title = ref('')
const date = ref(todayJst())
/**
 * 「今天」是哪天。**不能在创建时取一次就定死**：这一屏是 PWA 的落地页，
 * 常年挂在后台，过了午夜再切回来，日期还是昨天、按钮上却写着「今天」，
 * 记进去的就是昨天的账。每分钟、以及每次切回前台都对一下
 */
const today = ref(todayJst())
function tickToday() {
  const now = todayJst()
  if (now === today.value) return
  // 停在「今天」上的日期跟着走；自己挑过的日期不动。改已有的账从来不动
  if (editingId.value === null && date.value === today.value) date.value = now
  today.value = now
}
let todayTimer = 0
function onVisibleToday() {
  if (document.visibilityState === 'visible') tickToday()
}
onMounted(() => {
  todayTimer = window.setInterval(tickToday, 60_000)
  document.addEventListener('visibilitychange', onVisibleToday)
})
onBeforeUnmount(() => {
  clearInterval(todayTimer)
  document.removeEventListener('visibilitychange', onVisibleToday)
})
const busy = ref(false)
/**
 * 这一笔正在发出去。**和 busy 不是一回事**：问「这笔是什么」时 busy 也占着，那时还什么都没存，
 * 走开要照样留住填的；真在发了，就既不能当「没记完」还给人，也不该再问「改动还没保存」
 */
const sending = ref(false)
/** 改旧账、PATCH 在路上：表单先别动，这会儿改的存不进去。记新账不锁 —— 一锁键盘就收了，没法连着录 */
const patching = computed(() => sending.value && editingId.value !== null)

/** 路由带了 id ＝ 在改一笔已经记下的账（已出账的也算）。空 ＝ 记新的一笔 */
const editingId = computed(() => (route.params.id ? Number(route.params.id) : null))
/**
 * 这一笔的类型。记新账时读写 store（顶栏那条 AddTabs 看的是同一份），
 * 改已有的账时读写自己的 editKind。
 */
const kind = computed<EntryKind>({
  get: () => (editingId.value === null ? nav.addKind : editKind.value),
  set: (v) => {
    if (editingId.value === null) nav.addKind = v
    else editKind.value = v
  },
})
const showMemo = computed(() => editingId.value === null && nav.addTab === 'memo')
/** 这一笔按「帮买」存：转账页、开关开着 */
const isHelpBuy = computed(() => kind.value === 'settlement' && helpBuy.value)

/** 每种类型各自点过的付款人。没点过就按下面那条默认算 */
const payers = ref<Partial<Record<EntryKind, number>>>({})
/**
 * 新记一笔先填谁付：我给自己设过的 → 全屋设置的 → 自己，不在籍的跳过。
 * **只有支出这么填**：转账、帮买、收入记的几乎都是自己经手的那笔，套上别人就把方向记反了
 */
const startPayer = computed(() => {
  if (kind.value !== 'expense') return auth.me?.id ?? null
  const mine = defaultPayer.value
  return meta.membersOn(date.value).some((m) => m.id === mine) ? mine : meta.defaultPayerOn(date.value)
})
const payerId = computed<number | null>({
  get: () => payers.value[kind.value] ?? startPayer.value,
  set: (id) => {
    if (id !== null) payers.value = { ...payers.value, [kind.value]: id }
  },
})

/**
 * 选人那两行的候选：在籍的人。**改旧账时当前选着的人搬走了也摆出来** ——
 * 不摆的话一个都不亮，存下去却还是他，看着像没选上
 */
function withCurrent(list: Member[], id: number | null): Member[] {
  const m = id === null ? undefined : meta.byId[id]
  return m && !list.some((x) => x.id === id) ? [...list, m] : list
}
const payerChoices = computed(() => withCurrent(meta.activeMembersSelfFirst, payerId.value))
const toChoices = computed(() =>
  withCurrent(meta.activeMembersSelfFirst.filter((m) => m.id !== payerId.value), toMemberId.value),
)
// 付款人换成了「转给谁 / 帮谁买」选着的那个人：下面那行把他藏了，选中值却还留着。清掉，让人重选
watch(payerId, (id) => {
  if (kind.value === 'settlement' && id === toMemberId.value) toMemberId.value = null
})
const kindOptions = computed(() => [
  { label: t('kind.expense'), value: 'expense' },
  { label: t('kind.income'), value: 'income' },
  { label: t('kind.settlement'), value: 'settlement' },
])
const version = ref(0)
const billedLabel = ref<string | null>(null)
/** 改的时候分摊要从**这笔自己的规则**起步，不是分类默认值 —— 否则一打开就被改回默认 */
const ownRule = ref<Record<string, unknown> | null>(null)
/**
 * 这笔账**落库时**那条规则和 kind。和 ownRule 分开存：ownRule 会被「换分类」清掉，
 * 而后端算参与人时看的是 entry.split_rule_json，换不换分类都照看不误。
 * 只用 ownRule 的话，「改日期 ＋ 换分类」会再次和后端对不上。
 */
const loadedRule = ref<Record<string, unknown> | null>(null)
const loadedKind = ref<EntryKind | null>(null)

/** 支出、收入各自调过的分摊（没动过是 null）。切类型、换页都靠它把调好的带回来 */
const splits = ref<Partial<Record<EntryKind, Rule | null>>>({})
const rule = computed(() => splits.value[kind.value] ?? null)
/** 分摊面板此刻显示的那条，动没动过都有 */
const shown = ref<Rule | null>(null)
const splitValid = ref(true)
const splitDiff = ref(0)
/**
 * 分类格子的配色。
 *
 * **未选中不铺底**（你定的）：这一排就是干干净净的图标 + 名字，选中的那块
 * 才是实心分类色 —— 两态落差本身就够强。
 * 图标保留分类色：不占面积，但「哪一格是哪一类」一眼认得出，
 * 不至于退回一排全黑的图标。
 *
 * **选中一律白字**（你定的）：原来按底色亮度挑黑白，于是 伙食（浅绿）和
 * 其他（蓝灰）出来是黑字，三格里两格一个样、一格另一个样。统一成白字整齐，
 * 代价是这两个浅色上的对比度只有 2:1 上下 —— 认掉了。
 */
type Swatch = { id: number; color: string }
const catStyle = (c: Swatch) =>
  categoryId.value === c.id ? { background: c.color, color: 'var(--nagaya-on-fill)' } : {}
const catIcon = (c: Swatch) => (categoryId.value === c.id ? 'var(--nagaya-on-fill)' : c.color)

const amountEl = ref<InstanceType<typeof AmountInput> | null>(null)
const splitEl = ref<InstanceType<typeof SplitEditor> | null>(null)

/**
 * 网格里**只放日常分类**。
 *
 * 固定费（房租/电费/燃气/水费/网费）不在这儿填 —— 它们有自己那一屏，
 * 而且账目里点一条固定费也是跳去那一屏，根本到不了这个编辑页。
 * 摆在这儿只会让人以为「在这儿也能记房租」，记出来的那笔还落不进固定费面板。
 *
 * 唯一的例外是这笔账本来就归某个不在网格里的分类（比如直接输地址进来改一笔
 * 房租）：那就把它自己那一格补上，否则网格里一个选中的都没有，像是分类丢了。
 */
const gridCategories = computed(() => {
  const daily = meta.dailyCategories
  const own = categoryId.value === null ? undefined : meta.categoryById[categoryId.value]
  return own && !daily.some((c) => c.id === own.id) ? [...daily, own] : daily
})

/**
 * 从「转账」切成支出/收入时，把这笔账原来的规则丢掉。
 *
 * 转账落库的规则是 `{"mode":"exact","exact":{转入人: 全额}}`。拿它当分摊基准，
 * SplitEditor 会把它换算成「全额挂在原转入人头上」的调整额 —— 屏幕上写着
 * A ¥0 / B ¥1,000 / C ¥0，合计对得上、还是绿的。直接存 → 后端按均分存，
 * 和刚才看到的不是一回事；在面板上碰一下 → 那条换算规则真被上传，B 凭空多担 667 円。
 * 后端本来就防着这件事（update_entry 里 `inheritable = prev_kind != settlement`），
 * 是前端把这道防线绕开的，这里把同一条规矩镜像一遍。
 */
/** loadForEdit 正在把一笔账灌进表单：这期间 kind 的变化不是人切的，别清规则 */
let hydrating = false
watch(kind, (now, before) => {
  if (hydrating || before !== 'settlement') return
  // 打开时就在转账页的那种才清：支出切去转账看一眼再切回来，它自己的分摊得还在
  if (cameAsTransfer) {
    ownRule.value = null
    loadedRule.value = null
  }
  // 什么都没填就走了：开关别留着，下次来记转账的人看不出它还开着
  if (now !== 'settlement' && !amount.value) helpBuy.value = false
})
let cameAsTransfer = false

/** 支出蓝 / 收入绿 / 转账黄 —— 金额、主按钮、段选中态都跟着它走，
    一眼就知道自己在记哪种账，不用回头看顶上选中的是哪个 */
const kindPalette = computed(() => KIND_PALETTE[kind.value])

/** 收入在库里存负数（SPEC §5）；界面上只让人填正数，符号这里加 */
const signedAmount = computed(() => (kind.value === 'income' ? -amount.value : amount.value))

/**
 * 分摊面板的参与人。**必须是 computed 而不是模板里直接调 meta.membersOn(date)**：
 * 那样每次渲染都返回一个新数组，prop 身份一直在变，SplitEditor 里那个
 * watch(() => props.members) 会不停地把用户刚调好的比例重置回默认
 */
const splitMembers = computed(() => {
  // **改一笔账时不按新日期重挑参与人。** 后端明写着「改日期不该换人」
  // （update_entry 的 from_entry 那一支），预览要是跟着日期走，只要这笔账原来的
  // 参与人里有谁不在新日期当天在籍的名单里（改日期跨过某人的入住日、或者事后
  // 补填了谁的搬出日），屏幕上就比落库少分一个人 —— 而合计照样等于总额，
  // balanced 是绿的，一点提示都没有
  if (editingId.value !== null && loadedRule.value && loadedKind.value !== 'settlement') {
    const ids = Object.keys(
      (loadedRule.value.exact as Record<string, unknown>) ??
        (loadedRule.value.weights as Record<string, unknown>) ??
        {},
    ).map(Number)
    const rows = ids.map((id) => meta.byId[id]).filter(Boolean)
    if (rows.length) return [...rows].sort((a, b) => a.display_order - b.display_order || a.id - b.id)
  }
  return meta.membersOn(date.value)
})

const minDate = computed(() => (ledger.prevCutAt ? jstDateOf(ledger.prevCutAt) : null))
// 只有**新记**的账才限日期：新的一笔不管写哪天都落进当前草稿，选回已出账的范围
// 只会让人以为补进了那张单子。改已有的账不受这条约束 —— 它归哪张单子由
// statement_id 定死，改日期不会让它换单子
const dateAllowed = (d: string) =>
  editingId.value !== null || !minDate.value || d.replace(/\//g, '-') >= minDate.value

const dateLabel = computed(() => (date.value === today.value ? t('common.today') : shortDate(date.value)))
const datePop = ref<QPopupProxy | null>(null)
/** 点了某一天就收起日历（翻月翻年不收）。看点的是什么而不是看值变没变：点当前那天也是「就这天」 */
function onDateTap(e: Event) {
  if ((e.target as Element).closest('.q-date__calendar-item--in')) datePop.value?.hide()
}

/**
 * 除了金额，还缺什么。
 *
 * 按钮**一直点得动**：缺了东西只是长得灰，点下去把缺的那一行标出来、说一句。
 * 原来没选「转给谁」时它是死的，点了没反应，也不说在等什么。
 * （分类不算缺：没选但写了备注就记「其他」，两个都没有时按保存会弹框问）
 */
const missing = computed<'payer' | 'to' | 'split' | null>(() => {
  if (payerId.value === null) return 'payer'
  if (kind.value === 'settlement') return toMemberId.value === null ? 'to' : null
  // 分摊面板只在支出 / 收入时挂着，转账不看它
  // 三个人都点成了「不参与」、金额又还没填：差额是 0，光看 splitValid 看不出来
  const nobody = !amount.value && !Object.values((shown.value?.weights ?? {}) as Record<string, number>).some(Boolean)
  return splitValid.value && !nobody ? null : 'split'
})
/** 点了按钮才标，补上就灭 */
const flagged = ref<typeof missing.value>(null)
watch(missing, () => {
  flagged.value = null
})
const canSave = computed(() => amount.value > 0 && missing.value === null)

// ---------------------------------------------- 金额没填时那个补填框

const asking = ref(false)
const askAmount = ref(0)
const askNote = ref('')

/** 记新账还是改旧账，各存各的 */
function submit() {
  return editingId.value !== null ? saveEdit() : save()
}

/** 刚记完、表单已经清空：手快多点的那一下不该弹出「多少钱？」 */
let quietUntil = 0
const QUIET_MS = 800

function onPrimary() {
  if (busy.value || performance.now() < quietUntil) return
  if (missing.value !== null) {
    flagged.value = missing.value
    const why = {
      payer: kind.value === 'income' ? t('entry.missReceiver') : t('entry.missPayer'),
      to: isHelpBuy.value ? t('entry.missHelpFor') : t('entry.missTo'),
      split: t('entry.missSplit'),
    }[missing.value]
    $q.notify({ type: 'warning', message: why, timeout: 2000 })
    return
  }
  if (amount.value > 0) {
    void submit()
    return
  }
  // 只差金额：当场补。改旧账时把金额清空了也走这儿 —— 原来点了毫无反应
  askAmount.value = 0
  askNote.value = title.value
  asking.value = true
}

/**
 * 金额、备注框里按回车。接着实体键盘的（桌面）＝提交；手机上只收键盘 ——
 * 安卓数字键盘的「完成」也是回车，当成提交的话，收一下键盘账就记进去了
 */
function onEnter(e: Event) {
  if (!isSubmitEnter(e)) return
  if (window.matchMedia('(pointer: fine)').matches) onPrimary()
  else (e.target as HTMLElement).blur()
}

function confirmAsk() {
  // 框已经在收起了还在点（连点两下「记入账」）：第二下不算，否则记两笔
  if (!asking.value || askAmount.value <= 0) return
  amount.value = askAmount.value
  title.value = askNote.value.trim()
  asking.value = false
  // 等框收起来再存：save() 里可能还要再弹一个「这笔是什么」，
  // 两个框叠在一起时后面那个的遮罩会吃掉点击
  void nextTick(() => submit())
}

const awayCategoryId = computed(() => meta.setting<number | null>('away_category_id', null))
/**
 * 离家规则管不管这一笔：只有**新记的支出**、分类正是设置里那一类（默认伙食）时才管；
 * 改旧账不套 —— 后端也是这个口径（ledger._away_here），预览和存下去的才一样
 */
const awayApplies = computed(
  () =>
    editingId.value === null &&
    kind.value === 'expense' &&
    awayCategoryId.value !== null &&
    categoryId.value === awayCategoryId.value,
)
/** 这一笔里正离家的人（提示一人一行）。剔不剔、剔了谁由分摊编辑器按 core/away.awaySeed 定 */
const awayHere = computed(() => (awayApplies.value ? splitMembers.value.filter((m) => m.away) : []))
/** 交给分摊编辑器的离家名单：null ＝ 离家规则不管这一笔 */
const awayIds = computed(() => (awayApplies.value ? awayHere.value.map((m) => String(m.id)) : null))
/**
 * 交给分摊编辑器的起步规则，和后端 ledger._inherit 同一条链：这笔自己的 → 分类默认 → 全屋默认。
 * 收入没有分类（切过来时支出选着的那格还留着，不能拿它的分法）
 */
const seedRule = computed(
  () =>
    ownRule.value ??
    (kind.value === 'expense' ? categoryRule(categoryId.value) : null) ??
    meta.setting<Rule | null>('default_rule', null),
)
/** 分类自己的默认分法，没设过是 null */
function categoryRule(id: number | null): Rule | null {
  return id === null ? null : (meta.categoryById[id]?.default_rule_json ?? null)
}

/**
 * 「进这一屏，光标就在金额上」（D16）。
 *
 * **唯独触屏设备冷启动那一下不聚焦。** iOS 没有用户手势本来就不弹键盘，
 * 这时聚焦换来的只是一个闪着的插入符 —— 而主屏 app 刚启动、视口还在往全屏
 * 长的那几拍里去聚焦一个输入框，WebKit 会按「键盘要来了」重摆一次视口，
 * 底栏就悬在半空（只有冷启动落在记一笔上才出现，落在账单上从来没有）。
 * 从别的页点回来、记完一笔、从备忘翻回来，照旧聚焦。
 */
function focusAmountIfTypable() {
  amountEl.value?.focus()
}

// 从备忘翻回表单：光标回到金额上（D16）
watch(showMemo, (hidden) => {
  if (!hidden) void nextTick(focusAmountIfTypable)
})

onMounted(async () => {
  const cold = coldTouchLaunch()
  if (editingId.value !== null) {
    await loadForEdit(editingId.value)
    return
  }
  // 「PWA 一打开就是记一笔，启动即光标就位」（router 里那条 D16）——
  // 触屏设备冷启动那一下除外，理由见 focusAmountIfTypable。
  // 接着刚才那笔的也不聚焦：一聚焦就全选，碰一下键盘金额就没了
  if (!cold && !restored.value) focusAmountIfTypable()
})

/** 正在编辑的那一笔的原样。删除要用它 —— ledger.remove 靠它决定刷哪几份缓存 */
const loaded = ref<Entry | null>(null)
const ready = computed(() => editingId.value === null || loaded.value !== null)
/** 挂在固定费分类上（这种不认作帮买，见 core/helpBuy） */
const isFixedCost = (e: Entry) => e.category_id !== null && meta.categoryById[e.category_id]?.monthly === true

async function loadForEdit(id: number) {
  try {
    const e = await api.get<Entry>(`/api/entries/${id}`)
    hydrating = true
    loaded.value = e
    splits.value = {}
    // 帮买存下去是支出，打开时回到它记的地方：转账页、开关点亮、「帮谁买」选着那个人
    const helped = helpBuyFor(e, isFixedCost(e))
    editKind.value = helped !== null ? 'settlement' : e.kind
    helpBuy.value = helped !== null
    amount.value = Math.abs(e.amount_jpy)
    categoryId.value = e.category_id
    // 三种类型都先填这笔自己的付款人：切一下类型不该换人
    payers.value = { expense: e.payer_id, income: e.payer_id, settlement: e.payer_id }
    cameAsTransfer = editKind.value === 'settlement'
    toMemberId.value = helped ?? e.to_member_id
    title.value = e.title
    date.value = e.date
    version.value = e.version
    ownRule.value = e.split_rule_json
    loadedRule.value = e.split_rule_json
    loadedKind.value = e.kind
    // label 是空的是常态（名字由出账日渲染）—— 原来直接拿 label，于是这条提示从来不出现
    billedLabel.value =
      e.statement_id !== null ? statementLabel({ label: e.statement_label, cut_at: e.statement_cut_at }) || null : null
    // watch(kind) 是在下一拍才跑的：等它跑完再放开
    await nextTick()
    hydrating = false
    asLoaded = formNow()
  } catch (err) {
    hydrating = false
    // 慢网时还没加载完人就点底栏走了：别在别的页上弹错
    if (gone) return
    $q.notify({ type: 'negative', message: errorText(err) })
    goBack()
  }
}

/** 人已经离开这一屏了 */
let gone = false

function goBack() {
  // 存着的时候人自己走了：这一下退的是他现在看的那一页
  if (gone) return
  if (window.history.length > 1) router.back()
  else void router.push({ name: 'entries' })
}

// ------------------------------------------------ 改到一半就走：先问一句

/** 表单此刻填的（含分摊）。和取回来时不一样 ＝ 有没存的改动 */
const formNow = () =>
  JSON.stringify([
    kind.value, amount.value, title.value, date.value, payerId.value, toMemberId.value, categoryId.value, isHelpBuy.value,
    kind.value === 'settlement' ? null : [shown.value?.weights, shown.value?.adjustments],
  ])
let asLoaded = ''
/** 存好了、删掉了：这一下离开不用问 */
let settled = false
/** 正开着的那个「改动还没保存」 */
let leaveAsk: DialogChainObject | null = null

// 返回箭头、浏览器返回、点底栏都从这儿过。登录过期被带去登录页的那种不拦，拦了也存不上
onBeforeRouteLeave((to) => {
  if (!loaded.value || settled || sending.value || to.name === 'login' || formNow() === asLoaded) return true
  // 框开着又返回一次：只关框、留在这一页，不再叠一个一样的
  if (leaveAsk) {
    leaveAsk.hide()
    return false
  }
  return new Promise<boolean>((resolve) => {
    leaveAsk = $q.dialog({
      title: t('entry.leaveTitle'),
      message: t('entry.leaveBody'),
      ok: { label: t('entry.leaveDrop'), flat: true, noCaps: true, color: 'negative' },
      cancel: { label: t('entry.leaveStay'), flat: true, noCaps: true },
      focus: 'cancel',
    })
      .onOk(() => resolve(true))
      .onCancel(() => resolve(false))
      .onDismiss(() => {
        leaveAsk = null
      })
  })
})

/** 那一笔已经不在屏幕上了才知道没存上：光说为什么不够，得说清是哪一笔 */
function notSaved(body: EntryPayload, why?: string) {
  const name = body.title?.trim() || (body.category_id == null ? '' : meta.categoryById[body.category_id]?.name)
  const what = `${name || t(`kind.${body.kind}`)} ${formatYen(Math.abs(body.amount_jpy))}`
  $q.notify({
    type: why ? 'negative' : 'warning',
    message: why ? t('entry.notSaved', { what, why }) : t('entry.notRecorded', { what }),
    timeout: 6000,
  })
}

async function saveEdit() {
  // busy 一进门就占上：「这笔是什么」那个问框也在这段路上，
  // 等它问完再占的话，这期间连点就是两次提交
  // gone：冲突框是走开之后才答的话，editingId 已经是别的账了，拿它存就写到那一笔上去
  if (gone || busy.value || !canSave.value || payerId.value === null || editingId.value === null) return
  busy.value = true
  let body: EntryPayload | null = null
  try {
    const category = await settleCategory()
    if (category === undefined) return
    const id = editingId.value
    const edited: EntryPayload = isHelpBuy.value ? helpBuyBody() : {
      kind: kind.value,
      date: date.value,
      amount_jpy: signedAmount.value,
      payer_id: payerId.value,
      to_member_id: kind.value === 'settlement' ? toMemberId.value : null,
      category_id: category,
      title: title.value,
      // **改旧账时一律把预览正在用的规则发上去**，不去镜像后端「没发规则时用哪条」
      // 的判据：换过分类又换回来、支出改收入、改过余数设置 …… 那套判据前端总有
      // 一处对不上，屏幕上的分摊和存下去的就成了两回事
      rule: kind.value === 'settlement' ? null : shown.value,
    }
    body = edited
    // 只在付款人或日期真改了时问：left_on 常常是事后补标的，原样打开一笔老账再存不该被拦着问
    const before = loaded.value
    if ((!before || before.payer_id !== edited.payer_id || before.date !== edited.date) && !(await payerHereOk(edited))) return
    // **固定费撞上量级闸**（和上期差出好几倍）：不是存失败，是要人确认一句（core/entryEdit）。
    // 点「回去改」＝什么都没写，留在这一页
    const send = async (extra: { confirm_jump?: true }) => {
      sending.value = true
      try {
        return await ledger.update(id, version.value, { ...edited, ...extra })
      } finally {
        sending.value = false
      }
    }
    const saved = await sendConfirmingJump(send, (jump) => confirmJump(jump, category))
    if (saved === null) return
    settled = true
    // 那一行已经就地换上了，整份列表后台慢慢对：慢网下等它，人对着转圈白等十秒
    void ledger.refresh().catch(() => {})
    $q.notify({ type: 'positive', message: t('entry.saved'), timeout: 2000 })
    goBack()
  } catch (e) {
    if (gone && body) {
      notSaved(body, errorText(e))
      return
    }
    if (e instanceof ApiError && e.code === 'version_conflict') {
      busy.value = false
      void resolveConflict()
      return
    }
    $q.notify({
      type: 'negative',
      message: errorText(e),
      timeout: 4000,
    })
  } finally {
    busy.value = false
  }
}

/**
 * 量级闸问一句「真是这个数？」—— 和固定费面板（MonthlyFixed.confirmJump）同一个框、同一套话。
 * 倍数是后端拿本期这一项的合计和上次出账时的比出来的。点空白处关掉＝回去改
 */
function confirmJump(jump: { ratio?: unknown; direction?: unknown }, category: number | null): Promise<boolean> {
  const n = jumpFactor(jump.ratio)
  const down = jump.direction === undefined ? Number(jump.ratio) < 1 : jump.direction === 'down'
  const name = (category === null ? undefined : meta.categoryById[category]?.name) ?? ''
  const p = { name, amount: formatYen(Math.abs(signedAmount.value)), n }
  const message = n === null ? t('errors.amount_jump') : down ? t('monthly.jumpDown', p) : t('monthly.jumpUp', p)
  return new Promise((resolve) => {
    $q.dialog({
      message,
      ok: { label: t('monthly.jumpOk'), flat: true },
      cancel: { label: t('monthly.jumpFix'), flat: true },
    })
      .onOk(() => resolve(true))
      .onCancel(() => resolve(false))
  })
}

/**
 * 保存时撞上版本冲突：别人在我打开这一页之后改过这一笔（或者它被出账带走了）。
 *
 * 原来只说一句「请刷新后重试」，可这一页不会自己重取 —— 再按多少次都是同一个 409，
 * 只能退出去重进，刚填的全没了。现在取回服务器上的最新版，把**别人改了什么**
 * 摆出来，让人自己挑：用我这份覆盖（后写的算数），还是换成别人改完的样子
 */
async function resolveConflict() {
  const id = editingId.value
  if (id === null) return
  let latest: Entry
  try {
    latest = await api.get<Entry>(`/api/entries/${id}`)
  } catch (err) {
    if (!gone) $q.notify({ type: 'negative', message: errorText(err) })
    return
  }
  // 等的时候选了「放弃」走开：再弹出来问「用哪一份」，问的就是另一页上的另一笔账
  if (gone) return
  const before = loaded.value
  // **这笔刚被出账带走了**（没人改过它）：得照实说。用「别人改了分摊或备注」兜底的话，
  // 人点了覆盖，改的就是一张刚发进群里的账单，而他全程不知道
  if (before && before.statement_id === null && latest.statement_id !== null) {
    const label = statementLabel({ label: latest.statement_label, cut_at: latest.statement_cut_at })
    billedLabel.value = label || null
    $q.dialog({
      title: t('entry.conflictTitle'),
      message: t('entry.conflictCut', { label }),
      ...conflictButtons(),
      persistent: true,
    })
      .onOk(() => {
        version.value = latest.version
        loaded.value = latest
        void saveEdit()
      })
      .onCancel(() => void reloadFresh(id))
    return
  }
  const changes: string[] = []
  if (before) {
    if (before.amount_jpy !== latest.amount_jpy) {
      changes.push(`${t('entry.amountLabel')} ${formatYen(Math.abs(before.amount_jpy))} → ${formatYen(Math.abs(latest.amount_jpy))}`)
    }
    if (before.payer_id !== latest.payer_id) {
      const name = (mid: number) => meta.byId[mid]?.display_name ?? String(mid)
      changes.push(`${t('entry.payer')} ${name(before.payer_id)} → ${name(latest.payer_id)}`)
    }
    if (before.date !== latest.date) changes.push(`${t('entry.conflictDate')} ${shortDate(before.date)} → ${shortDate(latest.date)}`)
    if (before.kind !== latest.kind) changes.push(`${t(`kind.${before.kind}`)} → ${t(`kind.${latest.kind}`)}`)
    if (before.category_id !== latest.category_id) {
      const cat = (cid: number | null) => (cid === null ? '—' : (meta.categoryById[cid]?.name ?? String(cid)))
      changes.push(`${cat(before.category_id)} → ${cat(latest.category_id)}`)
    }
    if (before.title !== latest.title) changes.push(`「${before.title}」→「${latest.title}」`)
  }
  $q.dialog({
    title: t('entry.conflictTitle'),
    message: t('entry.conflictBody', { changes: changes.join('、') || t('entry.conflictOther') }),
    ...conflictButtons(),
    persistent: true,
  })
    .onOk(() => {
      // 用我这份覆盖：只换版本号，屏幕上填的一个字不动，再存一次
      version.value = latest.version
      loaded.value = latest
      void saveEdit()
    })
    .onCancel(() => void reloadFresh(id))
}

const conflictButtons = () => ({
  ok: { label: t('entry.conflictMine'), flat: true, noCaps: true },
  cancel: { label: t('entry.conflictTheirs'), flat: true, noCaps: true },
})

/**
 * 放弃我的修改、换成服务器上的最新版。**表单里动过的分摊也一并清掉** —— 只重灌字段的话，
 * 金额换成了别人的、分摊却还是我刚才调的，随手再存一次就把以为已经放弃的分摊存了进去
 */
async function reloadFresh(id: number) {
  await loadForEdit(id)
  splitEl.value?.reset()
  await nextTick()
  asLoaded = formNow()
}

/**
 * 删掉这一笔。
 *
 * 两处以前是缺的：
 *   * **失败没有任何提示** —— 回调裸着一个 await，断网或者这笔刚被别人删掉时
 *     对话框关掉、页面不动，用户只会反复点；
 *   * **删完没有撤销** —— 后端一直是软删（`POST /entries/{id}/restore` 早就在那儿），
 *     可前端从没接过这个入口。对比一下：删掉一个**固定费项目**（只是归档一个分类）
 *     反而给了 6 秒撤销，而删掉一笔真金白银的账没有后悔药，轻重正好反了。
 */
function removeEntry() {
  if (editingId.value === null) return
  const id = editingId.value
  const entry = loaded.value
  // 「确定」连点两下 onOk 会跑两遍：第二遍的 DELETE 是空操作照样成功，于是弹两条「已删掉」、
  // goBack() 退两步 —— 人被带回更早的那一页，甚至退出 App
  let fired = false
  $q.dialog({ title: t('common.delete'), message: t('entry.deleteConfirm'), ...askToLose(t('common.delete')) }).onOk(
    async () => {
      if (fired) return
      fired = true
      try {
        // 走 store 而不是直接 DELETE：**「写完要刷哪几份缓存」只该有一处定义**。
        // 自己打接口的话账单缓存一份都不刷 —— 账目页少了一笔，账单页还挂着它，
        // 连复制进 LINE 的那段文字都带着。撤销那一支走的一直是 store，一正一反
        if (entry) await ledger.remove(entry)
        else await api.del(`/api/entries/${id}`)
      } catch (e) {
        // 删的时候带着 version：打开这一页之后这笔被人改过、或者被出账带走了。
        // 换成最新的摆出来让人再看一眼 —— 不换的话再点多少次都是同一个 409
        if (e instanceof ApiError && e.code === 'version_conflict') {
          await reloadFresh(id)
          $q.notify({ type: 'warning', message: t('entry.deleteConflict'), timeout: 5000 })
          return
        }
        $q.notify({ type: 'negative', message: errorText(e) })
        return
      }
      settled = true
      void ledger.refresh().catch(() => {})
      // 先弹再走。直接用地址打开这一屏时（刷新、PWA 快捷方式），goBack() 会跨文档，
      // 整页一重载这条撤销就没了 —— 而它正是这次删除唯一的后悔药
      $q.notify({
        type: 'positive',
        message: t('entry.deleted'),
        timeout: 6000,
        actions: [
          {
            label: t('common.undo'),
            color: 'white',
            handler: async () => {
              try {
                await ledger.restore(id)
                void ledger.refresh().catch(() => {})
                $q.notify({ type: 'positive', message: t('entry.restored'), timeout: 1500 })
              } catch (e) {
                $q.notify({ type: 'negative', message: errorText(e) })
              }
            },
          },
        ],
      })
      goBack()
    },
  )
}
function pickCategory(id: number) {
  const next = categoryId.value === id ? null : id
  categoryId.value = next
  // 这笔原来的分法，只在新旧两个分类都没有自己的默认分法时跟着走；选回原来那一类就恢复
  const was = loaded.value?.category_id ?? null
  const keeps = next === was || (categoryRule(next) === null && categoryRule(was) === null)
  ownRule.value = keeps ? loadedRule.value : null
}

/** 点了「X 已回来」：正在填的这笔也算上他。等一拍 —— 没动过分摊的，名单一变自己就重来了 */
async function onBack(id: number) {
  await nextTick()
  splitEl.value?.include(id)
}

function onSplitChange(next: Rule | null, valid: boolean, diff: number, now: Rule) {
  splits.value = { ...splits.value, [kind.value]: next }
  shown.value = now
  splitValid.value = valid
  splitDiff.value = diff
}

/** 兜底分类（默认「其他」）。哪一个由设置说了算，代码里不写死名字 */
const fallbackCategoryId = computed(() => meta.setting<number | null>('fallback_category_id', null))

/**
 * 这笔挂哪个分类。`undefined` ＝ 人在问话框里取消了（和「不带分类」的 null 不是一回事）。
 *
 * 支出没选分类时：写了备注就记进「其他」—— 备注已经说清这笔是什么了，再逼人点一下分类是多余的。
 * 两样都没有就弹框问：这种账过三个月自己都认不出来，不该让它这么进库。
 * 弹框里填了备注就直接存，想选分类就取消回去点。
 * 兜底分类没设（全新部署、或者在面板上清空了）就不带分类记。
 *
 * **只算出来，不写回表单**：写回去的话分摊面板当场按那一类的分法重来，存下去的就不是人看着的那份；
 * 后面再问一句被取消，表单上也凭空多出一个没点过的分类
 */
async function settleCategory(): Promise<number | null | undefined> {
  const labelled = needsLabelOnly(kind.value, isHelpBuy.value) || (kind.value === 'expense' && categoryId.value === null)
  if (labelled && !(await askLabel())) return undefined
  if (kind.value !== 'expense') return null
  return categoryId.value ?? fallbackCategoryId.value
}

/**
 * 备注空着就弹框问「这笔是什么」：填了写进备注 → true，取消或填空 → false（回表单，填的一字不动）。
 * 帮买和收入只问这一句、不挂兜底分类（core/entryChecks.needsLabelOnly）
 */
async function askLabel(): Promise<boolean> {
  if (title.value.trim()) return true
  const typed = await new Promise<string | null>((resolve) => {
    $q.dialog({
      title: t('entry.needLabel'),
      prompt: { model: '', type: 'text', maxlength: 40, isValid: (v: string) => !!v.trim() },
      ...askTo(editingId.value === null ? t('entry.record') : t('entry.save')),
    })
      .onOk((v: string) => resolve(v))
      .onCancel(() => resolve(null))
  })
  if (typed === null || !typed.trim()) return false
  title.value = typed.trim()
  return true
}

/**
 * 帮买存成什么：一笔只算「帮谁买」那一个人的支出，付款人不担（core/helpBuy 认的就是这个形状）。
 * **新记的不挂分类**：它是一个人的东西，不该混进家里的分类统计，也不走「没选分类就记其他」
 * 那一套。改已有的那笔时分类原样留着 —— 打开再存，不该悄悄改掉别的字段
 */
function helpBuyBody(): EntryPayload {
  const who = toMemberId.value!
  // 改的这笔本来就是「帮这个人买」：规则不发，后端原样沿用。老的帮买多半是在支出页
  // 把别人点成「不参与」记的（{go:0, kan:1, zen:0}），换成 {kan:1} 一分钱不差、
  // 形状却变了 —— 原样点一下保存也算改过，已出的账单就此挂上「出账后被改过」
  const keepRule = loaded.value !== null && helpBuyFor(loaded.value, isFixedCost(loaded.value)) === who
  return {
    kind: 'expense',
    date: date.value,
    amount_jpy: amount.value,
    payer_id: payerId.value!,
    to_member_id: null,
    category_id: editingId.value === null ? null : categoryId.value,
    title: title.value,
    ...(keepRule ? {} : { rule: { mode: 'ratio', weights: { [String(who)]: 1 } }, member_ids: [who] }),
  }
}

async function save() {
  // busy 一进门就占上（理由见 saveEdit）
  if (busy.value || !canSave.value || payerId.value === null) return
  busy.value = true
  try {
    const category = await settleCategory()
    if (category === undefined) return
    // 兜底分类是存的这一刻才挂上的：它自己有分法、或者正是离家那一类，后端就会换一种分
    const fellBack = category !== null && category !== categoryId.value
    const freeze =
      awayApplies.value || (fellBack && (category === awayCategoryId.value || categoryRule(category) !== null))
    const body: EntryPayload = isHelpBuy.value ? helpBuyBody() : {
      kind: kind.value,
      date: date.value,
      amount_jpy: signedAmount.value,
      payer_id: payerId.value!,
      to_member_id: kind.value === 'settlement' ? toMemberId.value : null,
      category_id: category,
      title: title.value,
      // 没动过分摊时多半发 null 交给后端继承，要冻结预览的那几种见 core/away.newEntryRule。
      // 离线草稿里存的也是这一份 —— 补交时谁离家变了，也照记账那一刻屏幕上的分
      rule: newEntryRule(kind.value, freeze, rule.value, shown.value),
    }
    const payload = {
      ...body,
      // 响应丢在路上时这笔会转成离线草稿，补交带着同一个键 —— 后端认得出，不记第二遍。
      // 反代回个 502（其实已经记上了）、人再点一次，也得是同一个键；
      // 但内容改过就换一个 —— 否则改过的这笔会被当成上一笔的重试，拿回来的是旧的那笔
      client_key: keyFor(body),
    }
    // 发出去的就是这一刻屏幕上的：等回音时人可能已经在打下一笔了，撤销、失败要放回的是这份
    const form = snapshot()
    const me = auth.me?.id ?? null
    // 记上了、或者转成草稿了：清空等下一笔。已经在打下一笔的，打了的留着
    const landed = (after?: () => void) => {
      if (gone) return
      if (typing(form)) {
        dropSent(form)
        return
      }
      quietUntil = performance.now() + QUIET_MS
      after?.()
      reset()
    }
    // 从问话就算「在发」：那时走开、随后又答了「照记」的，这笔照样会记上，不能再摆回表单里
    sending.value = true
    sent = form
    // 取余额、等人答的时候还没有写请求，走开那一下正好换新版的话整页重载，这笔就无声没了
    const release = holdReload(() => true)
    try {
      // 存之前多问一句的那几条（composables/entryAsks）
      if (!(await payerHereOk(body)) || (body.kind === 'settlement' && !(await transferOk(body)))) {
        if (gone && !giveBack(form, me)) notSaved(body)
        return
      }
      const saved = await ledger.create(payload)
      // 撤销十有八九是发现填错了要改：还没开始填下一笔的话，把这笔放回来，不用从头再打
      notifySaved(saved, () => {
        if (gone) giveBack({ ...form, key: { value: newClientKey(), body: '' } }, me)
        else if (isBlank()) fill(form)
      })
      landed(() => {
        if (body.kind === 'expense' && !isHelpBuy.value && categoryId.value === form.categoryId) categoryId.value = category
      })
    } catch (e) {
      // 只有「连不上服务器」和「登录过期」才转存草稿（drafts.shouldKeepAsDraft）。金额方向错、
      // 账期已关这类是**服务器明确拒绝**，存成草稿只会让人以后反复补交同一笔失败的账（D15）
      if (shouldKeepAsDraft(e)) {
        // **本机也存不进去**（站点存储被整个禁用）：别说「先存在本地了」、别清表单 ——
        // 那一笔只会活在内存里，切到后台被杀掉就没了。表单原样留着（幂等键也不换），
        // 有网了再点一次「记入账」就是这一笔
        if (!drafts.add(payload, auth.me?.id ?? null)) {
          $q.notify({ type: 'negative', message: t('draft.notStored'), timeout: 6000 })
          if (gone) giveBack(form, me)
          return
        }
        // 登录过期：页面正被跳去登录，这句得说清这一笔去哪了、回来怎么补交
        const expired = e instanceof ApiError && e.code === 'unauthorized'
        $q.notify({
          type: 'warning',
          message: expired ? t('draft.savedExpired') : t('draft.savedOffline'),
          timeout: expired ? 6000 : 2500,
        })
        landed()
      } else if (gone || typing(form)) {
        // 人走了、或者已经在打下一笔：屏幕上看不到这一笔了，得说清是哪一笔
        if (gone) giveBack(form, me)
        notSaved(body, errorText(e))
      } else {
        $q.notify({
          type: 'negative',
          message: errorText(e),
          timeout: 4000,
        })
      }
    } finally {
      release()
    }
  } finally {
    busy.value = false
    sending.value = false
    sent = null
  }
}

/** 新记的这笔正在发的那一份。没在发就是 null */
let sent: EntryForm | null = null

/**
 * 等回音的时候在打下一笔了。**只看金额和备注**：去「收入」看一眼、点一下别的分类也算的话，
 * 已经记上的那笔就一直摆着，再点一次就是两笔
 */
const typing = (form: EntryForm) => amount.value !== form.amount || title.value !== form.title

/** 打了的留着，还是上一笔的那几样清掉，换个幂等键 */
function dropSent(form: EntryForm) {
  if (amount.value === form.amount) amount.value = 0
  if (title.value === form.title) title.value = ''
  // 支出、收入各有一份分摊：只清没动过的那几份，等的时候新调的留着
  splits.value = Object.fromEntries(
    Object.entries(splits.value).filter(([k, r]) => JSON.stringify(r) !== JSON.stringify(form.splits[k as EntryKind] ?? null)),
  )
  if (!splits.value[kind.value]) splitEl.value?.reset()
  formKey = { value: newClientKey(), body: '' }
  restored.value = false
}

/** 这一笔的幂等键：内容没变就沿用（重试），变了就换新的（见 save 里那段） */
let formKey = { value: newClientKey(), body: '' }
function keyFor(body: object): string {
  const sig = JSON.stringify(body)
  if (sig !== formKey.body) formKey = { value: newClientKey(), body: sig }
  return formKey.value
}

/**
 * 记完留在原页：清掉金额、备注、分摊，**分类留着**，光标回金额框。
 * 超市小票一串日用品可以连着录；要换分类点一下就行，不必先清空。
 */
function reset() {
  formKey.body = ''              // 下一笔是新的一笔，换键
  amount.value = 0
  title.value = ''
  clearSplits()
  // 从转账页切出来记完的：那边开着的「帮买」是上一笔的事了
  if (kind.value !== 'settlement') helpBuy.value = false
  restored.value = false
  dropForm()
  amountEl.value?.focus()
}

// ------------------------------------------------ 记到一半切走，回来接着记（core/keptForm）

/** 表单是接着刚才那笔填的，不是空的 */
const restored = ref(false)
/** 放回过几次。分摊表只在挂上时读一次 initial，靠它换 key 重挂 */
const fills = ref(0)

function clearSplits() {
  splits.value = {}
  splitEl.value?.reset()
}

/** 从头来：类型留着，别的都回到刚进这一屏的样子 */
function clearForm() {
  payers.value = {}
  categoryId.value = null
  toMemberId.value = null
  helpBuy.value = false
  date.value = today.value
  reset()
}

const isBlank = () => !amount.value && !title.value.trim() && !Object.values(splits.value).some(Boolean)

const snapshot = (): EntryForm => ({
  kind: kind.value,
  amount: amount.value,
  title: title.value,
  categoryId: categoryId.value,
  payers: payers.value,
  toMemberId: toMemberId.value,
  helpBuy: helpBuy.value,
  date: date.value === today.value ? null : date.value,
  splits: splits.value,
  key: { ...formKey },
})

/** 放回表单。幂等键不在这儿管：切走回来的要沿用，撤销掉的那笔得换新的 */
function fill(form: EntryForm) {
  kind.value = form.kind
  amount.value = form.amount
  title.value = form.title
  categoryId.value = form.categoryId
  payers.value = form.payers
  toMemberId.value = form.toMemberId
  helpBuy.value = form.helpBuy
  date.value = form.date ?? today.value
  splits.value = form.splits
  restored.value = true
  fills.value++
}

if (editingId.value === null) {
  const form = takeForm(auth.me?.id ?? null)
  if (form) {
    fill(form)
    formKey = form.key
  }
  onBeforeUnmount(takeBack((form) => {
    // 正写着备忘也不接：放回来会把他从备忘拽到「支出」
    if (showMemo.value || !isBlank()) return false
    fill(form)
    formKey = form.key
    return true
  }))
  onBeforeUnmount(() => {
    // 正在发的那笔不留：记上了还摆回来，再点一次就是两笔。没记上的由 save 自己留。
    // 等回音时已经打上的下一笔要留
    if (sent && !typing(sent)) return
    if (sent) dropSent(sent)
    if (!isBlank()) keepForm(snapshot(), auth.me?.id ?? null)
  })
}
onBeforeUnmount(() => {
  gone = true
})
</script>

<style scoped>
.edit-note {
  margin: 8px 16px 0;
  border-radius: var(--nagaya-r-sm);
  background: var(--nagaya-info-bg);
  color: var(--nagaya-accent);
  font-size: 12px;
  line-height: 1.5;
}
/* 撑满一屏，最底下那块才推得到底（见 q-space） */
.page, .form-pane { display: flex; flex-direction: column; }
.form-pane { flex: 1 0 auto; }
/* 下边距一份都不用留：操作条已经画在底栏里，而 Quasar 会把底栏的总高
   （导航 + 操作条）算进 q-page-container 的 padding-bottom */
.label { font-size: 14px; }

/* 日期按钮的字和下面那条线的右端对齐：把按钮自己的内边距吐出去 */
.date-btn { min-height: 44px; margin-right: -6px; padding: 0 6px; }
/* 接着上次那半笔：一行小字，「清空」点得到的地方比字大 */
.restored {
  padding-top: 6px;
  color: var(--nagaya-ink-3);
  font-size: 12px;
  text-align: center;
}
.restored button {
  margin: -14px -12px;
  padding: 14px 12px;
  border: none;
  background: none;
  color: var(--nagaya-accent);
  font: inherit;
  font-weight: 600;
  cursor: pointer;
}
.field {
  min-height: 52px;                       /* 三行一样高，拇指点哪一行都一样 */
  border-bottom: 1px solid var(--nagaya-line);
}
/* 转账没有分摊区，「转给谁」就是卡片的最后一行 —— 底下那条线挂空了 */
.fields:last-child .field:last-child { border-bottom: none; }
/* 点了「记入账」才发现缺的那一行 */
.field.miss {
  margin: 0 -16px;
  padding: 0 16px;
  background: var(--nagaya-warn-bg);
}
.field.miss .label { color: var(--nagaya-warn) !important; font-weight: 600; }
.help-toggle { margin-right: -9px; }     /* 开关自带一圈透明的边，右端才和下面的对齐 */
.split-panel { padding-bottom: 6px; }

.cat-grid {
  display: grid;
  /* 列数在模板里按分类数算，最多 4 列。写死 4 列的话分类不足 4 个时
     右边会空出一格，整排偏左，看着像上面的金额没居中 */
  grid-template-columns: repeat(4, 1fr);
  gap: 8px;
  padding: 0 12px 10px;
}
.cat {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  min-height: 62px;                      /* 大色块，一点即中，不用瞄 */
  /* 底色只有选中那一格有（由 catStyle() 给实心分类色）。
     未选中既不描边也不铺底 —— 一排灰盒子难看，淡底也不要 */
  border: none;
  background: transparent;
  border-radius: var(--nagaya-r-md);
  color: var(--nagaya-ink);
  font-size: var(--nagaya-fs-meta);
  cursor: pointer;
  transition: background 0.12s, color 0.12s, transform 0.12s;
}
/* 按下去缩一点：点中了没有，手指底下就知道 */
.cat:active { transform: scale(0.95); background: var(--nagaya-press); }

.actions :deep(.q-btn) { min-height: 48px; font-size: 17px; font-weight: 600; }
/* 「该填的还没填」这个信号要留着，所以长得和禁用一模一样（Quasar 的禁用态
   就是 0.6 透明度）—— 但它点得动，点了当场补金额 */
.actions :deep(.q-btn.looks-off) { opacity: 0.6; }
/* 日期弹层：日历和底下那句「之前的日期选不了」是一整块，底色和圆角一起给 ——
   手机上这个弹层走的是对话框，外面没有卡片包着，提示会直接印在遮罩上 */
.date-pop {
  overflow: hidden;
  border-radius: var(--nagaya-r-lg);
  background: var(--nagaya-surface-2);
}
.date-pop :deep(.q-date) { box-shadow: none; border-radius: 0; }
.date-hint { max-width: 290px; border-top: 1px solid var(--nagaya-line); }
/* 画在底栏里：不需要 fixed、不需要 z-index、也不用和底栏叠 1px 防缝 ——
   它们本来就是同一个固定容器的上下两层，底色也由底栏给 */
.actions {
  padding: 8px 16px 4px;
}
/* 操作栏本身横贯到底（那条上边线要通），但里面的按钮跟页面一样收窄居中 */
.actions > * {
  max-width: var(--nagaya-max-w);
  margin-left: auto;
  margin-right: auto;
}
.diff-line {
  font-size: 12px;
  text-align: center;
  padding-bottom: 4px;
}
</style>
