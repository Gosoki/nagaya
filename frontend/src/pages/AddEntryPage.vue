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
      v-if="editingId !== null"
      v-model="kind"
      spread no-caps unelevated
      :toggle-color="kindPalette"
      class="kind-toggle"
      :options="kindOptions"
    />

    <!-- 备忘和「支出/收入/转账」同一级：不随某一笔账走的事（水费隔月收、
         备用钥匙在哪）写在这儿。它不是一种账，所以选中时是中性灰，
         不借用任何一种记账类型的颜色 -->
    <MemoPanel v-if="showMemo" />
    <!-- 表单用 v-show 不用 v-if：**v-if 会把 SplitEditor 整个卸载**，
         它内部的比例和调整额跟着没了 —— 去备忘看一眼「水费隔月收」再回来，
         刚调好的「Zen 少担 500」会悄悄变回均分，屏幕上一个字都不说 -->
    <div v-show="!showMemo" class="form-pane">

    <!-- 两张卡片：上面一张是「这笔是什么」（备注、日期、金额、分类），
         下面一张是「谁出的钱、怎么分」。 -->
    <div class="card entry-card">
    <!-- 备注和日期摆在最上面：它们是「这笔是什么、哪天的」，
         先交代清楚再填钱，比夹在中间容易被忽略强 -->
    <div class="q-px-md">
      <div class="row items-center q-gutter-sm field top-field">
        <q-input
          v-model="title"
          dense borderless
          class="col"
          :placeholder="isHelpBuy ? t('entry.helpTitle') : t('entry.title')"
          maxlength="40"
        />
        <q-btn dense flat no-caps icon="event" :label="dateLabel" class="text-grey-7 date-btn">
          <q-popup-proxy cover transition-show="scale">
            <div class="date-pop">
              <!-- no-unset：点一下已经选中的那天，q-date 默认是「取消选择」→ 发 null，
                   日期标签当场 null.slice 抛错，整页渲染成空白 -->
              <q-date v-model="date" mask="YYYY-MM-DD" today-btn minimal no-unset :options="dateAllowed" />
              <!-- 已出过账的日期选不了：那张单子锁着，记进去也不会出现在上面，
                   只会让人以为补上了。要补记就写在备注里 -->
              <div v-if="minDate && editingId === null" class="text-caption text-grey-7 q-pa-sm date-hint">
                {{ t('entry.dateLocked', { date: minDate }) }}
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

    <AmountInput ref="amountEl" v-model="amount" :color="`var(--nagaya-kind-${kind})`" />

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
      <div class="row items-center field">
        <div class="col-auto text-grey-7 label">
          {{ kind === 'income' ? t('entry.receiver') : t('entry.payer') }}
        </div>
        <q-space />
        <MemberPicker v-model="payerId" :members="payerChoices" />
      </div>

      <div v-if="kind === 'settlement'" class="row items-center field">
        <div class="col-auto text-grey-7 label">{{ isHelpBuy ? t('entry.helpFor') : t('entry.to') }}</div>
        <q-space />
        <MemberPicker v-model="toMemberId" :members="toChoices" />
      </div>

      </div>

      <!-- 不做折叠：日常网格只剩三个按钮之后竖向空间够用，
           每人分多少一直摆在那儿，比藏在一个要点开的抽屉里踏实。
           折起来的那个抽屉还带个没用的摘要行（「Go / Kan / Zen」），白占一行 -->
      <div v-if="kind !== 'settlement'" class="q-mt-sm split-panel">
        <SplitEditor
          ref="splitEl"
          :amount="signedAmount"
          :members="splitMembers"
          :payer-id="payerId"
          :seed-rule="seedRule"
          :away="awayIds"
          :entry-id="editingId"
          @change="onSplitChange"
        />
        <!-- 离家模式默认剔了谁，说出来：分摊里他是「不参与」，不写一句的话看着像是谁误点的 -->
        <div v-if="awayHinted.length" class="away-hint row items-center no-wrap">
          <q-icon name="luggage" size="14px" class="q-mr-xs" />
          <span>{{ t('entry.awayHint', { names: awayHinted.map((m) => m.display_name).join('、') }) }}</span>
        </div>
      </div>
    </div>

    <!--
      金额没填就按了「记入账」—— 别让它变成一次没反应的点击。

      按钮仍然是灰的（该填的还没填，这个信号得留着），但**点得动**：
      点了就在这儿补金额和备注，填完直接记账。不然人得先滚回屏幕上半部
      那个大数字框，而拇指正好在屏幕底下。
    -->
    <q-dialog v-model="asking" @hide="onAskHide">
      <q-card style="width: 92vw; max-width: 360px">
        <q-card-section class="text-subtitle1">{{ t('entry.needAmount') }}</q-card-section>
        <q-card-section class="q-pt-none">
          <q-input
            ref="askAmountEl"
            v-model="askAmount"
            type="text"
            inputmode="numeric"
            autofocus
            :prefix="locale === 'ja' ? undefined : t('common.currency')"
            :suffix="locale === 'ja' ? t('common.currency') : undefined"
            :label="t('entry.amountLabel')"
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
            :disable="askValue <= 0"
            :label="t('entry.record')"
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
    <div v-show="!showMemo" class="actions">
      <div v-if="kind !== 'settlement' && splitDiff !== 0 && amount > 0" class="diff-line text-negative">
        {{ t('split.notBalanced', { n: formatYen(splitDiff) }) }}
      </div>
      <div class="row">
      <q-btn
        class="col"
        :color="kindPalette"
        size="lg"
        no-caps
        unelevated
        :class="{ 'looks-off': !canSave }"
        :disable="!readyExceptAmount"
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
import { useQuasar } from 'quasar'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'

import { ApiError, api, errorText } from 'src/api/client'
import { jstDateOf, todayJst } from 'src/date'
import { newClientKey } from 'src/clientKey'
import { digitsOf } from 'src/digits'
import { isSubmitEnter } from 'src/html'
import { formatYen } from 'src/i18n'
import { statementLabel } from 'src/statement'
import type { Bill, BillTransfer, Entry, EntryKind, EntryPayload, Member } from 'src/api/types'
import AmountInput from 'src/components/AmountInput.vue'
import { useSavedNotice } from 'src/composables/savedNotice'
import { needsLabelOnly, payerAbsence, recentTwin, transferDoubt } from 'src/core/entryChecks'
import { awayDropped, newEntryRule } from 'src/core/away'
import { helpBuyFor } from 'src/core/helpBuy'
import { sendConfirmingJump } from 'src/core/entryEdit'
import { jumpFactor } from 'src/core/monthlyRows'
import MemberPicker from 'src/components/MemberPicker.vue'
import MemoPanel from 'src/components/MemoPanel.vue'
import SplitEditor from 'src/components/SplitEditor.vue'
import { KIND_PALETTE } from 'src/theme'
import { useAuth } from 'src/stores/auth'
import { shouldKeepAsDraft, useDrafts } from 'src/stores/drafts'
import { useLedger } from 'src/stores/ledger'
import { useMeta } from 'src/stores/meta'
import { useNav } from 'src/stores/nav'

const { t, locale } = useI18n()
const $q = useQuasar()
const route = useRoute()
const router = useRouter()
const meta = useMeta()
const ledger = useLedger()
const nav = useNav()
const drafts = useDrafts()
const auth = useAuth()
const { notifySaved } = useSavedNotice()

/** 改一笔已有的账时，类型是那笔账自己的 —— 不能去动记新账那边存着的选择 */
const editKind = ref<EntryKind>('expense')
const amount = ref(0)
const categoryId = ref<number | null>(null)
const payerId = ref<number | null>(null)
const toMemberId = ref<number | null>(null)
/** 转账页上那个「帮买」开关（见模板里那段注释）。离开转账页就关 */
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
// 付款人换成了「转给谁 / 帮谁买」选着的那个人：下面那行把他藏了，选中值却还留着，
// 按钮一声不吭地灰掉。清掉，让人重选
watch(payerId, (id) => {
  if (id !== null && id === toMemberId.value) toMemberId.value = null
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

const rule = ref<Record<string, unknown> | null>(null)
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
  categoryId.value === c.id ? { background: c.color, color: '#fff' } : {}
const catIcon = (c: Swatch) => (categoryId.value === c.id ? '#fff' : c.color)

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
  if (hydrating) return
  if (now !== 'settlement') helpBuy.value = false
  if (before === 'settlement' && now !== 'settlement') {
    ownRule.value = null
    loadedRule.value = null
  }
})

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

const dateLabel = computed(() => (date.value === today.value ? t('common.today') : date.value.slice(5)))

/**
 * 除了金额，别的都齐了没有。
 *
 * 和 canSave 分开，是因为「金额没填」和别的没填**不该是同一种拦法**：
 * 别的没填（分摊不平、转账没选转给谁）是真的走不下去，按钮就该点不动；
 * 而金额没填只是少一个数 —— 按钮保持灰色提醒你，但点得动，点了当场补。
 */
const readyExceptAmount = computed(
  () =>
    payerId.value !== null &&
    // 分摊面板只在支出 / 收入时挂着。切到转账它就卸了，splitValid 停在支出页最后那个值 ——
    // 那边点成「谁都不参与」再切过来，这一页没有能改的地方，按钮却一直灰着
    (kind.value === 'settlement' || splitValid.value) &&
    // 分类不再是硬门槛：没选但写了备注就记「其他」，两个都没有时按保存会弹框问。
    // 收入本来就没有分类（返现、給付金套不上「日用品/伙食」，写备注更清楚）。
    (kind.value !== 'settlement' || (toMemberId.value !== null && toMemberId.value !== payerId.value)),
)
const canSave = computed(() => amount.value > 0 && readyExceptAmount.value)

// ---------------------------------------------- 金额没填时那个补填框

const asking = ref(false)
const askAmount = ref('')
const askNote = ref('')
/** 框里打的那串数字。只认数字，和大金额框一个规矩 */
const askValue = computed(() => Number(digitsOf(askAmount.value)) || 0)
// 边打边加千分位，和上面那个大金额框一样 —— 三千二和三万二在没有逗号时很容易看错
watch(askAmount, (v) => {
  const digits = digitsOf(v)
  const shown = digits ? Number(digits).toLocaleString('en-US') : ''
  if (shown !== v) askAmount.value = shown
})

/** 记新账还是改旧账，各存各的 */
function submit() {
  return editingId.value !== null ? saveEdit() : save()
}

function onPrimary() {
  if (amount.value > 0) {
    void submit()
    return
  }
  // 只差金额：当场补。改旧账时把金额清空了也走这儿 —— 原来点了毫无反应
  askAmount.value = ''
  askNote.value = title.value
  asking.value = true
}

function confirmAsk() {
  // 框已经在收起了还在点（连点两下「记入账」）：第二下不算，否则记两笔
  if (!asking.value || askValue.value <= 0) return
  amount.value = askValue.value
  title.value = askNote.value.trim()
  asking.value = false
  // 等框收起来再存：save() 里可能还要再弹一个「这笔是什么」，
  // 两个框叠在一起时后面那个的遮罩会吃掉点击
  void nextTick(() => submit())
}

function onAskHide() {
  askAmount.value = ''
}

/**
 * 离家规则管不管这一笔：只有**新记的支出**、分类正是设置里那一类（默认伙食）时才管；
 * 改旧账不套 —— 后端也是这个口径（ledger._away_here），预览和存下去的才一样
 */
const awayApplies = computed(() => {
  if (editingId.value !== null || kind.value !== 'expense') return false
  const cat = meta.setting<number | null>('away_category_id', null)
  return cat !== null && categoryId.value === cat
})
/**
 * 离家模式：这一笔里交给分摊编辑器去剔的人（剔人在 SplitEditor 里，按 core/away.awaySeed）。
 * 全员都离家时不剔（awaySeed 原样返回）
 */
const awayMembers = computed(() => {
  if (!awayApplies.value) return []
  const away = splitMembers.value.filter((m) => m.away)
  return away.length < splitMembers.value.length ? away : []
})
/** 交给分摊编辑器的离家名单：null ＝ 离家规则不管这一笔 */
const awayIds = computed(() => (awayApplies.value ? awayMembers.value.map((m) => String(m.id)) : null))
/**
 * 提示里只列**真被剔掉**的人（core/away.awayDropped）：定额规则、剔完剩下的人权重全 0 时
 * awaySeed 原样返回、没剔人；规则里本来就是 0 的人也不算被剔。不然提示说「不算 X」，预览却是 X 担着
 */
const awayHinted = computed(() => {
  const ids = awayDropped(
    seedRule.value,
    splitMembers.value.map((m) => String(m.id)),
    awayIds.value ?? [],
  )
  return awayMembers.value.filter((m) => ids.includes(String(m.id)))
})
/** 交给分摊编辑器的起步规则：这笔自己的 → 分类默认。离家剔人由编辑器自己做（见它的 away） */
const seedRule = computed(() => ownRule.value ?? selectedCategoryRule.value)

/** 选中分类的默认分摊规则，交给编辑器当初始值 —— 否则预览和实际存下去的不是一回事 */
const selectedCategoryRule = computed(
  () =>
    (meta.categories.find((c) => c.id === categoryId.value)?.default_rule_json as
      | Record<string, unknown>
      | null
      | undefined) ?? null,
)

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

/**
 * 从备忘翻回表单：补两件 display:none 期间做不了的事 ——
 * 比例轮子重对（隐藏时写 scrollLeft 会被丢掉），光标回到金额上（D16）。
 */
watch(showMemo, (hidden) => {
  if (hidden) return
  void nextTick(() => {
    splitEl.value?.sync()
    focusAmountIfTypable()
  })
})

onMounted(async () => {
  const cold = coldTouchLaunch()
  if (editingId.value !== null) {
    await loadForEdit(editingId.value)
    return
  }
  payerId.value = meta.defaultPayerOn(date.value)
  // 「PWA 一打开就是记一笔，启动即光标就位」（router 里那条 D16）——
  // 触屏设备冷启动那一下除外，理由见 focusAmountIfTypable
  if (!cold) focusAmountIfTypable()
})

/** 正在编辑的那一笔的原样。删除要用它 —— ledger.remove 靠它决定刷哪几份缓存 */
const loaded = ref<Entry | null>(null)
/** 挂在固定费分类上（这种不认作帮买，见 core/helpBuy） */
const isFixedCost = (e: Entry) => e.category_id !== null && meta.categoryById[e.category_id]?.monthly === true

async function loadForEdit(id: number) {
  try {
    const e = await api.get<Entry>(`/api/entries/${id}`)
    hydrating = true
    loaded.value = e
    // 帮买存下去是支出，打开时回到它记的地方：转账页、开关点亮、「帮谁买」选着那个人
    const helped = helpBuyFor(e, isFixedCost(e))
    editKind.value = helped !== null ? 'settlement' : e.kind
    helpBuy.value = helped !== null
    amount.value = Math.abs(e.amount_jpy)
    categoryId.value = e.category_id
    payerId.value = e.payer_id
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
  } catch (err) {
    hydrating = false
    // 慢网时还没加载完人就点底栏走了：十秒后超时，别把他从别的页上拽回来
    if (editingId.value !== id) return
    $q.notify({ type: 'negative', message: errorText(err) })
    goBack()
  }
}

function goBack() {
  if (window.history.length > 1) router.back()
  else void router.push({ name: 'entries' })
}

async function saveEdit() {
  // busy 一进门就占上：「这笔是什么」那个问框也在这段路上，
  // 等它问完再占的话，这期间连点就是两次提交
  if (busy.value || !canSave.value || payerId.value === null || editingId.value === null) return
  busy.value = true
  try {
    if (needsLabelOnly(kind.value, isHelpBuy.value) ? !(await askLabel()) : !(await ensureCategory())) return
    // 只在付款人或日期真改了时问：left_on 常常是事后补标的，原样打开一笔老账再存不该被拦着问
    const before = loaded.value
    if ((!before || before.payer_id !== payerId.value || before.date !== date.value) && !(await payerHereOk())) return
    const id = editingId.value
    const body: Partial<EntryPayload> = isHelpBuy.value ? helpBuyBody() : {
      kind: kind.value,
      date: date.value,
      amount_jpy: signedAmount.value,
      payer_id: payerId.value,
      to_member_id: kind.value === 'settlement' ? toMemberId.value : null,
      category_id: kind.value === 'expense' ? categoryId.value : null,
      title: title.value,
      // **改旧账时一律把预览正在用的规则发上去**，不去镜像后端「没发规则时用哪条」
      // 的判据：换过分类又换回来、支出改收入、改过余数设置 …… 那套判据前端总有
      // 一处对不上，屏幕上的分摊和存下去的就成了两回事
      rule: kind.value === 'settlement' ? null : (rule.value ?? splitEl.value?.currentRule() ?? null),
    }
    // **固定费撞上量级闸**（和上期差出好几倍）：不是存失败，是要人确认一句（core/entryEdit）。
    // 点「回去改」＝什么都没写，留在这一页
    const saved = await sendConfirmingJump((extra) => ledger.update(id, version.value, { ...body, ...extra }), confirmJump)
    if (saved === null) return
    // 改上了就是改上了：后面这次刷新失败（断网）不许报成「没存上」
    await ledger.refresh().catch(() => {})
    $q.notify({ type: 'positive', message: t('entry.saved'), timeout: 1200 })
    goBack()
  } catch (e) {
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
function confirmJump(jump: { ratio?: unknown; direction?: unknown }): Promise<boolean> {
  const n = jumpFactor(jump.ratio)
  const down = jump.direction === undefined ? Number(jump.ratio) < 1 : jump.direction === 'down'
  const name = (categoryId.value === null ? undefined : meta.categoryById[categoryId.value]?.name) ?? ''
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
    $q.notify({ type: 'negative', message: errorText(err) })
    return
  }
  const before = loaded.value
  // **这笔刚被出账带走了**（没人改过它）：得照实说。用「别人改了分摊或备注」兜底的话，
  // 人点了覆盖，改的就是一张刚发进群里的账单，而他全程不知道
  if (before && before.statement_id === null && latest.statement_id !== null) {
    const label = statementLabel({ label: latest.statement_label, cut_at: latest.statement_cut_at })
    billedLabel.value = label || null
    $q.dialog({
      title: t('entry.conflictTitle'),
      message: t('entry.conflictCut', { label }),
      cancel: true,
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
    if (before.date !== latest.date) changes.push(`${t('entry.conflictDate')} ${before.date} → ${latest.date}`)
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
    cancel: true,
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

/**
 * 放弃我的修改、换成服务器上的最新版。**表单里动过的分摊也一并清掉** —— 只重灌字段的话，
 * 金额换成了别人的、分摊却还是我刚才调的，随手再存一次就把以为已经放弃的分摊存了进去
 */
async function reloadFresh(id: number) {
  rule.value = null
  await loadForEdit(id)
  await nextTick()
  splitEl.value?.reset()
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
  $q.dialog({ title: t('common.delete'), message: t('entry.deleteConfirm'), cancel: true }).onOk(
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
      await ledger.refresh().catch(() => {})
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
                await ledger.refresh().catch(() => {})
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
watch(
  () => meta.settings.length,
  () => {
    if (payerId.value === null) {
      payerId.value = meta.defaultPayerOn(date.value)
    }
  },
)

function pickCategory(id: number) {
  categoryId.value = categoryId.value === id ? null : id
  ownRule.value = null       // 换了分类就用新分类的默认分摊，跟记新账时一致
}

function onSplitChange(next: Record<string, unknown> | null, valid: boolean, diff: number) {
  rule.value = next
  splitValid.value = valid
  splitDiff.value = diff
}

/** 兜底分类（默认「其他」）。哪一个由设置说了算，代码里不写死名字 */
const fallbackCategoryId = computed(() => meta.setting<number | null>('fallback_category_id', null))

/**
 * 支出没选分类时怎么办。
 *
 * 写了备注就记进「其他」—— 备注已经说清这笔是什么了，再逼人点一下分类是多余的。
 * 两样都没有就弹框问：这种账过三个月自己都认不出来，不该让它这么进库。
 * 弹框里填了备注就直接存，想选分类就取消回去点。
 */
async function ensureCategory(): Promise<boolean> {
  if (kind.value !== 'expense' || categoryId.value !== null) return true
  if (!(await askLabel())) return false
  // 兜底分类没设（全新部署、或者在面板上清空了）就不带分类记 —— 备注已经说清
  // 这笔是什么了。原来这里 return false，按钮点了毫无反应，也没有一句话
  categoryId.value = fallbackCategoryId.value
  return true
}

/**
 * 备注空着就弹框问「这笔是什么」：填了写进备注 → true，取消或填空 → false（回表单，填的一字不动）。
 * 帮买和收入只走这一步、不挂兜底分类（core/entryChecks.needsLabelOnly）
 */
async function askLabel(): Promise<boolean> {
  if (title.value.trim()) return true
  const typed = await new Promise<string | null>((resolve) => {
    $q.dialog({
      title: t('entry.needLabel'),
      prompt: { model: '', type: 'text', maxlength: 40 },
      cancel: true,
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
    // 人亲手改过的分摊，在补兜底分类之前先拿下来：补了分类，分摊面板会按新分类重来，把它吞掉
    const shownRule = rule.value
    if (needsLabelOnly(kind.value, isHelpBuy.value) ? !(await askLabel()) : !(await ensureCategory())) return
    const body = isHelpBuy.value ? helpBuyBody() : {
      kind: kind.value,
      date: date.value,
      amount_jpy: signedAmount.value,
      payer_id: payerId.value!,
      to_member_id: kind.value === 'settlement' ? toMemberId.value : null,
      category_id: kind.value === 'expense' ? categoryId.value : null,
      title: title.value,
      // 没动过分摊时多半发 null 交给后端继承；离家那一类例外，冻结屏幕上的预览发（core/away.newEntryRule）。
      // 离线草稿里存的也是这一份 —— 补交时谁离家变了，也照记账那一刻屏幕上的分
      rule: newEntryRule(kind.value, awayApplies.value, shownRule, rule.value, splitEl.value?.currentRule() ?? null),
    }
    // 存之前多问一句的那几条：都只问、默认按钮是「照记」，取消就回表单（填的一个字不动）
    if (!(await payerHereOk())) return
    if (kind.value === 'settlement' && !isHelpBuy.value && !(await transferOk(body))) return
    const payload = {
      ...body,
      // 响应丢在路上时这笔会转成离线草稿，补交带着同一个键 —— 后端认得出，不记第二遍。
      // 反代回个 502（其实已经记上了）、人再点一次，也得是同一个键；
      // 但内容改过就换一个 —— 否则改过的这笔会被当成上一笔的重试，拿回来的是旧的那笔
      client_key: keyFor(body),
    }
    try {
      const saved = await ledger.create(payload)
      notifySaved(saved)
      reset()
    } catch (e) {
      // 只有「连不上服务器」和「登录过期」才转存草稿（drafts.shouldKeepAsDraft）。金额方向错、
      // 账期已关这类是**服务器明确拒绝**，存成草稿只会让人以后反复补交同一笔失败的账（D15）
      if (shouldKeepAsDraft(e)) {
        // **本机也存不进去**（站点存储被整个禁用）：别说「先存在本地了」、别清表单 ——
        // 那一笔只会活在内存里，切到后台被杀掉就没了。表单原样留着（幂等键也不换），
        // 有网了再点一次「记入账」就是这一笔
        if (!drafts.add(payload, auth.me?.id ?? null)) {
          $q.notify({ type: 'negative', message: t('draft.notStored'), timeout: 6000 })
          return
        }
        // 登录过期：页面正被跳去登录，这句得说清这一笔去哪了、回来怎么补交
        const expired = e instanceof ApiError && e.code === 'unauthorized'
        $q.notify({
          type: 'warning',
          message: expired ? t('draft.savedExpired') : t('draft.savedOffline'),
          timeout: expired ? 6000 : 2500,
        })
        reset()
      } else {
        $q.notify({
          type: 'negative',
          message: errorText(e),
          timeout: 4000,
        })
      }
    }
  } finally {
    busy.value = false
  }
}

/**
 * 问一句、等人答：「照记」→ true，「回去改」（或点框外）→ false。
 * 默认按钮是「照记」—— 这几条都是弱证据（预付、拖了一轮再还、搬走的人回来还钱都正当），
 * 只是让人看一眼，不该把正常的账拦在门外
 */
function ask(message: string): Promise<boolean> {
  return new Promise((resolve) => {
    $q.dialog({
      title: t('entry.checkTitle'),
      message,
      ok: { label: t('entry.recordAnyway'), unelevated: true, noCaps: true },
      cancel: { label: t('entry.goBackEdit'), flat: true, noCaps: true },
      focus: 'ok',
    })
      .onOk(() => resolve(true))
      .onCancel(() => resolve(false))
  })
}

/**
 * 付款人在这笔的日期当天住不住这儿。后端照收：搬走的人那天之后垫的钱，另外两个人要全担 ——
 * 多半是搬走的人自己的手机默认填了自己，或者日期点错了一年。
 * 只管支出 / 收入（帮买存下去也是支出）。**转账不问**：搬走的人回来把最后那笔还清是常事。
 * **固定费不问**：出账时日期统一盖成出账日（D30），月中搬走的人交的房租在结构上必然「不在籍」
 */
async function payerHereOk(): Promise<boolean> {
  if (payerId.value === null) return true
  if (kind.value === 'settlement' && !isHelpBuy.value) return true
  if (categoryId.value !== null && meta.categoryById[categoryId.value]?.monthly) return true
  const m = meta.byId[payerId.value]
  const away = m ? payerAbsence(m, date.value) : null
  if (!m || away === null) return true
  return ask(
    away === 'left'
      ? t('entry.payerLeft', { name: m.display_name, left: m.left_on ?? '', date: date.value })
      : t('entry.payerNotYet', { name: m.display_name, joined: m.joined_on, date: date.value }),
  )
}

/**
 * 记一笔转账前的两条核对（帮买不走这儿，账单上「确认已完成」那条路也不走 —— 那边后端在锁里核过）：
 *
 * 1. **刚才是不是有人记过一模一样的**（同一对人、同金额，duplicate_transfer_hours 小时内）。
 *    收款人在账单上点了「确认已完成」、付款人又在这儿记一次，两笔都进账，余额动两倍。
 *    看的是本机的流水（ledger.entries）；离线草稿补交不走这儿 —— 那时问了也没人答。
 * 2. **方向和量级**：照此刻的余额和此刻的方案（现取 /api/balances 和草稿账单 /api/bill；
 *    余额取不到就不问 —— 拿缓存的旧数提示，说的数字可能早就不对了；方案取不到就只看余额）。
 *    付款人是被欠钱的那个、收款人是欠钱的那个、方案里也没有这一对：方向多半记反了；
 *    比付款人此刻欠的、方案里这一对的额（取大的）多出 transfer_check_tolerance 以上：
 *    多打了一个 0，或者是预付。关掉「算最少转账」时照方案付的那几笔不该被问（见 transferDoubt）。
 * 都只问一句，措辞是「方向对吗」而不是「方向错了」：Go 借现金给 Kan 也长这样
 */
async function transferOk(body: EntryPayload): Promise<boolean> {
  const name = (id: number | null | undefined) => (id == null ? '' : (meta.byId[id]?.display_name ?? String(id)))
  const twin = recentTwin(ledger.entries, {
    payer_id: body.payer_id,
    to_member_id: body.to_member_id ?? null,
    amount_jpy: body.amount_jpy,
  }, meta.setting<number>('duplicate_transfer_hours', 48))
  if (twin) {
    const by = twin.created_by === null ? '' : name(twin.created_by)
    const ok = await ask(
      t('entry.checkTwin', {
        by: by || t('entry.someone'),
        from: name(twin.payer_id),
        to: name(twin.to_member_id),
        amount: formatYen(twin.amount_jpy),
        date: twin.date.slice(5),
      }),
    )
    if (!ok) return false
  }
  // 明知断网就别去取（取不到也要等它报错）：这一笔马上要转成离线草稿，别挡着它
  if (typeof navigator !== 'undefined' && navigator.onLine === false) return true
  let balances: Record<string, number>
  let plan: BillTransfer[]
  try {
    const [bal, draft] = await Promise.all([
      api.get<{ balances: Record<string, number> }>('/api/balances'),
      // 草稿账单的 transfers 就是「此刻方案」（全部流水、按此刻的「算最少转账」设置算）
      api.get<Bill>('/api/bill').catch(() => null),
    ])
    balances = bal.balances
    plan = draft?.transfers ?? []
  } catch {
    return true
  }
  const toId = body.to_member_id ?? -1
  const doubt = transferDoubt(
    balances,
    body.payer_id,
    toId,
    body.amount_jpy,
    meta.setting<number>('transfer_check_tolerance', 1000),
    plan.find((x) => x.from_id === body.payer_id && x.to_id === toId)?.amount ?? 0,
  )
  if (!doubt) return true
  const from = name(body.payer_id)
  const to = name(body.to_member_id)
  return ask(
    doubt.kind === 'direction'
      ? t('entry.checkDirection', {
          from,
          to,
          owed: formatYen(doubt.payerOwed),
          owes: formatYen(doubt.toOwes),
          amount: formatYen(body.amount_jpy),
        })
      : t('entry.checkOver', { from, owe: formatYen(doubt.owe), over: formatYen(doubt.over) }),
  )
}

/** 这一笔的幂等键：内容没变就沿用（重试），变了就换新的（见 save 里那段） */
let formKey = newClientKey()
let lastBody = ''
function keyFor(body: object): string {
  const sig = JSON.stringify(body)
  if (sig !== lastBody) {
    formKey = newClientKey()
    lastBody = sig
  }
  return formKey
}

/**
 * 记完留在原页：清掉金额、备注、分摊，**分类留着**，光标回金额框。
 * 超市小票一串日用品可以连着录；要换分类点一下就行，不必先清空。
 */
function reset() {
  lastBody = ''                  // 下一笔是新的一笔，换键
  amount.value = 0
  title.value = ''
  rule.value = null
  splitEl.value?.reset()
  amountEl.value?.focus()
}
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
/* 下边距一份都不用留：操作条已经画在底栏里，而 Quasar 会把底栏的总高
   （导航 + 操作条）算进 q-page-container 的 padding-bottom */
.label { font-size: 14px; }

/* 卡片里第一行：备注和日期。下边一条细线把它和金额隔开 */
.top-field { border-bottom: 1px solid var(--nagaya-line); }
.field {
  min-height: 52px;                       /* 三行一样高，拇指点哪一行都一样 */
  border-bottom: 1px solid var(--nagaya-line);
}
/* 转账没有分摊区，「转给谁」就是卡片的最后一行 —— 底下那条线挂空了 */
.fields:last-child .field:last-child { border-bottom: none; }
.split-panel { padding: 4px 0 12px; }

.cat-grid {
  display: grid;
  /* 列数在模板里按分类数算，最多 4 列。写死 4 列的话分类不足 4 个时
     右边会空出一格，整排偏左，看着像上面的金额没居中 */
  grid-template-columns: repeat(4, 1fr);
  gap: 8px;
  padding: 2px 12px 12px;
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
/* 选中态的字色由 catStyle() 给（深色分类配白字、浅色配黑字） */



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
   它们本来就是同一个固定容器的上下两层，底色也由底栏给（半透明 + 模糊） */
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
.away-hint {
  margin-top: 6px;
  font-size: 12px;
  color: var(--nagaya-ink-3);
}
</style>
