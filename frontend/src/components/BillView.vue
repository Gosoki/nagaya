<!--
  一张账单的全貌 —— SPEC F6。**看哪一张由 viewKey 决定，不看路由**：
  两个页签是同一个地址上的状态切换，点页签不会改地址、也不会重建这个组件。

  这里只管取数、出账流程和底部操作条，每一块长什么样在 components/bill/ 下面。
  两页的块顺序一样：头卡 → 待核对（草稿、有才出现）→ 固定费 → 其他开销 → 每人 → 谁给谁。
  花了什么 → 每人怎么算 → 怎么转。我自己要给谁多少，头卡第一眼就有。

  账单只负责展示：余额是全局累计的，这里拆成「期初结转 + 本期发生 + 本期已收付」。
  所以「赊账」不需要任何额外机制 —— 少付的部分自然以「上期结转」出现在下一张账单上。
-->
<template>
  <div class="page">
    <!-- 冷启动时别急着喊「这儿是空的」：请求还在飞就先什么都不显示，
         否则每次头一回进来都要先闪一句「本期还没有账目」 -->
    <div v-if="!bill && !bills.pending" class="text-center q-mt-xl">
      <!-- **「取不到」和「没有」得分开说。** 断网时原来这儿写的是
           「这屋里还没出过账」—— 一句假话，而且没有任何重试的出口 -->
      <template v-if="bills.lastError">
        <div class="text-negative">{{ bills.lastError }}</div>
        <q-btn flat dense color="primary" class="q-mt-sm" :label="t('common.retry')" @click="refresh" />
      </template>
      <div v-else class="text-grey-6">
        {{ isOpenTab ? t('bill.noOpen') : t('bill.noPeriod') }}
      </div>
    </div>

    <!-- **慢网下别给整屏白。** 地铁里 3 秒一跳很常见，实测 6.2 秒纯白 ——
         人会以为卡死了或者这家还没出过账，于是反复点页签，每点一次又重发一轮，
         越点越慢。骨架按真实块高摆，数据到了内容是「填进去」而不是「砸出来」 -->
    <div v-if="!bill && bills.pending">
      <div class="bill-section skel-head">
        <q-skeleton type="text" width="40%" height="28px" />
        <q-skeleton type="text" width="55%" height="20px" />
        <q-skeleton type="text" width="25%" height="20px" class="q-mt-md" />
        <q-skeleton type="text" width="60%" height="44px" />
        <q-skeleton type="text" width="100%" height="54px" class="q-mt-md" />
      </div>
      <!-- 固定费那块也按真实结构摆：44 的标题条 + 每项 48、行间 1px 线 -->
      <div class="bill-section">
        <div class="section-head row items-center q-px-md">
          <q-skeleton type="text" width="30%" height="18px" />
        </div>
        <div v-for="c in meta.monthlyCategories" :key="c.id" class="skel-row row items-center q-px-md">
          <q-skeleton type="rect" height="36px" class="full-width" />
        </div>
      </div>
      <div class="bill-section q-pa-md">
        <q-skeleton v-for="n in 3" :key="n" type="rect" height="56px" class="q-mb-sm" />
      </div>
    </div>

    <!-- 用 v-if 而不是 v-else：上面那句多了个「还在加载」的条件，
         两个都不成立时（冷启动的头几十毫秒）这一页就该是干净的 -->
    <template v-if="bill">
      <BillHead :bill="bill" :entries="entries" @pick="pickStatement" @drift="openDrift" @edit="editEntry" />

      <BillReview v-if="bill.review" :review="bill.review" :entries="entries" @edit="editEntry" @changed="refresh" />

      <!-- 本期固定费：出账单时顺手把家賃/水电煤网填了，账单跟着重算 -->
      <MonthlyFixed v-if="bill.is_draft" ref="fixedPanel" @saved="refreshBill" />
      <BillFixed v-else :bill="bill" :entries="fixedEntries" />

      <!-- 换一张单子就从头来：展开着的那一行是上一张的 -->
      <BillSpending
        :key="`s-${bill.statement_id}`"
        :statement-id="bill.is_draft ? null : bill.statement_id"
        :spending="bill.spending ?? []"
        :entries="others"
        :missing="othersMissing"
        @edit="editEntry"
        @all="openAllEntries"
      />
      <BillMembers :key="`m-${bill.statement_id}`" :bill="bill" />
      <BillPlan :bill="bill" :reload="load" />

      <!-- 主操作固定在拇指区，和记一笔那屏一个规矩：这一页很长，
           「出账单」压在最底下的话每次都要先滚到底。
           **画在底栏里**（Teleport 到 .footer-slot），不自己 fixed 定位 ——
           理由见 AddEntryPage 那条：量底栏高度那套在首帧会量早一拍 -->
      <Teleport defer to=".footer-slot">
        <div class="actions" :class="{ single: !bill.is_draft }">
          <q-btn
            :outline="bill.is_draft"
            :unelevated="!bill.is_draft"
            color="primary"
            no-caps
            :icon="canShare ? 'ios_share' : 'content_copy'"
            :label="shareLabel"
            @click="shareBill(bill)"
          />
          <q-btn
            v-if="bill.is_draft"
            color="primary"
            no-caps
            unelevated
            icon="task_alt"
            :label="t('bill.cut')"
            :disable="!bill.entry_count"
            :loading="cutting"
            @click="doCut"
          />
        </div>
      </Teleport>
    </template>

    <!-- 出账完成：立刻告诉大家谁该转多少 -->
    <q-dialog v-model="showCutResult">
      <q-card style="width: 92vw">
        <q-card-section class="q-pb-none">
          <div class="text-subtitle1 text-weight-medium">{{ t('bill.cutDoneTitle') }}</div>
          <div class="text-caption text-grey-7 q-mt-xs">{{ t('bill.cutDoneHint') }}</div>
        </q-card-section>
        <q-card-section>
          <div v-if="!cutResult?.transfers.length" class="text-grey-7">{{ t('bill.planEmpty') }}</div>
          <div
            v-for="(tr, i) in cutResult?.transfers ?? []"
            :key="i"
            class="row items-baseline q-py-xs"
          >
            <div>{{ nameOf(tr.from_id) }}</div>
            <q-icon name="arrow_forward" size="14px" class="q-mx-xs text-grey-6" />
            <div>{{ nameOf(tr.to_id) }}</div>
            <q-space />
            <div class="text-subtitle1 text-weight-medium num">{{ formatYen(tr.amount) }}</div>
          </div>
        </q-card-section>
        <!-- **主色给真正要做的那件事。** 这个弹窗存在的唯一理由就是「把谁给谁
             多少发到群里」，而原来蓝色的是「确定」（＝关掉它），顺手一点，
             那两行转账方案就此消失，得自己再找一次「分享账单」 -->
        <q-card-actions align="right">
          <q-btn v-close-popup flat no-caps color="grey-7" :label="t('common.confirm')" />
          <q-btn unelevated no-caps color="primary" :label="shareLabel" @click="shareBill(cutResult)" />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <!-- 两条自动复制的路都走不通时，让人手动长按复制 -->
    <q-dialog v-model="showFallback">
      <q-card style="width: 92vw">
        <q-card-section class="text-caption text-grey-7">{{ t('bill.copyFallback') }}</q-card-section>
        <q-card-section>
          <pre class="bill-text">{{ fallbackText }}</pre>
        </q-card-section>
        <q-card-actions align="right">
          <q-btn v-close-popup flat no-caps color="primary" :label="t('common.confirm')" />
        </q-card-actions>
      </q-card>
    </q-dialog>
  </div>
</template>

<script setup lang="ts">
import { copyToClipboard, useQuasar } from 'quasar'
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { onBeforeRouteLeave, useRouter } from 'vue-router'

import { api, errorText } from 'src/api/client'
import type { Bill, CarryResult, Entry, MonthlyRow, Statement } from 'src/api/types'
import BillFixed from 'src/components/bill/BillFixed.vue'
import BillHead from 'src/components/bill/BillHead.vue'
import BillMembers from 'src/components/bill/BillMembers.vue'
import BillPlan from 'src/components/bill/BillPlan.vue'
import BillReview from 'src/components/bill/BillReview.vue'
import BillSpending from 'src/components/bill/BillSpending.vue'
import MonthlyFixed from 'src/components/MonthlyFixed.vue'
import { useBillText } from 'src/composables/billText'
import { carriedRuleText, cutParams, cutRows, shouldStopAfterCarry } from 'src/core/cutHints'
import { editRoute } from 'src/core/entryEdit'
import { escapeHtml } from 'src/html'
import { formatYen } from 'src/i18n'
import { BILL_ENTRY_LIMIT, type BillKey, useBills } from 'src/stores/bills'
import { useDrafts } from 'src/stores/drafts'
import { useLedger } from 'src/stores/ledger'
import { useMeta } from 'src/stores/meta'

const { t } = useI18n()
const $q = useQuasar()
const router = useRouter()

const props = defineProps<{ viewKey: BillKey }>()

const meta = useMeta()
const ledger = useLedger()
const drafts = useDrafts()
const bills = useBills()
const { nameOf, textOf } = useBillText()

/** 「已出账」那页：看的是最近出的那一张，id 由 store 里的单子列表定 */
const isOpenTab = computed(() => props.viewKey === 'current')
const view = computed(() => {
  const ck = bills.cacheKey(props.viewKey)
  return ck === null ? null : (bills.views[ck] ?? null)
})
const bill = computed(() => view.value?.bill ?? null)
const entries = computed<Entry[]>(() => view.value?.entries ?? [])

const isFixed = (e: Entry) => e.category_id !== null && Boolean(meta.categoryById[e.category_id]?.monthly)
/** 这张账单上的固定费 */
const fixedEntries = computed(() => entries.value.filter((e) => e.kind !== 'settlement' && isFixed(e)))
/** 非固定费的明细（日用品/食費/收入之类）。转账不算，它们在方案里 */
const others = computed(() => entries.value.filter((e) => e.kind !== 'settlement' && !isFixed(e)))

/**
 * 点一条明细就去改它。已出账的照样能改（D24）：差额自己进下一张的「上期结转」。
 * **固定费走这张单子的固定费那一屏**（和账目页 openEntry 一样）：「出账后改过」「待核对」
 * 里也会列固定费，进了单笔编辑页撞上量级闸只有一句红字，那一屏才有「没错，就是这个数」的路
 */
function editEntry(id: number, categoryId?: number | null) {
  const monthly = categoryId != null && Boolean(meta.categoryById[categoryId]?.monthly)
  const sid = bill.value?.is_draft ? null : (bill.value?.statement_id ?? null)
  void router.push(editRoute(id, monthly, sid))
}

/** 草稿头上那颗「上期结转变了」：去「已出账」看那一张 */
function openDrift(id: number) {
  bills.tab = 'current'
  pickStatement(id)
}

/** 翻到另一张出过的单子。挑中最近那张就存 null，这样以后再出新账它跟着走 */
function pickStatement(id: number) {
  bills.detail = id === bills.statements?.[0]?.id ? null : id
}

/**
 * 改完数据强制重取这一张。进页面用的是 ensure（缓存先上屏）。
 * 草稿**连固定费一起取**：别人刚出过账的话两块得一起换，不然账单已经清零、
 * 固定费那块还挂着上一期的网费
 */
const load = () => {
  if (props.viewKey === 'draft') void bills.loadMonthly('draft').catch(() => {})
  return bills.reload(props.viewKey)
}
/** 不等结果的那种重取（空态上的「重试」、子组件说「数据变了」）。失败的话 store 的 lastError 会自己更新 */
const refresh = () => void load().catch(() => {})
/**
 * 固定费面板自己存完的那种：它手里已经是最新的，只重取账单。
 * 重取回来发现「上一张」换了，就是别人刚出过账：头卡已经是新一期的，固定费那块还挂着
 * 上一期的房租，人以为录过了就不填 —— 这时才连它一起取
 */
async function refreshBill() {
  const prev = bill.value?.prev_statement_id
  try {
    await bills.reload(props.viewKey)
    if (bill.value?.prev_statement_id !== prev) await bills.loadMonthly('draft')
  } catch {
    /* 取数失败 store 的 lastError 会自己说 */
  }
}

/**
 * 明细没拉全时还差几笔（拉全了是 0）。条件里带上「列表已经拉到上限」：
 * 账单和明细是两个并发的请求，恰好有人在两者之间记了一笔，两边会差 1 —— 那不是没拉全
 */
const othersMissing = computed(() => {
  const n = bill.value?.entry_count ?? 0
  const got = entries.value.length
  return got >= BILL_ENTRY_LIMIT && n > got ? n - got : 0
})
/** 去流水看这一张的全部（草稿 ＝ 还没出账的那些，出过的 ＝ 这张单子上的） */
function openAllEntries() {
  const b = bill.value
  if (!b) return
  void router.push({
    name: 'entries',
    query: b.is_draft || b.statement_id === null ? { unbilled: '1' } : { statement: String(b.statement_id) },
  })
}

// 有缓存立刻渲染，同时后台校正。换页签时组件不重建、只换 prop，所以盯着 prop
// 失败在 store 的 lastError 里已经说过了，这儿只是别留一个没人接的 rejection
onMounted(() => {
  bills.ensure(props.viewKey).catch(() => {})
  bills.warm()                      // 预热另外一页，第一次切过去不用等
})
watch(
  () => props.viewKey,
  (key) => {
    bills.ensure(key).catch(() => {})
    // 换了一张单子就从头看：上一张翻到的位置，在这一张上是个说不清的半中腰
    window.scrollTo(0, 0)
  },
)

/**
 * 手机上走系统分享（直接挑 LINE 群），电脑上和不支持的地方退回复制。
 * navigator.share 只在 HTTPS 下有，局域网 http 打开的自动落到复制
 */
const canShare = typeof navigator.share === 'function' && window.matchMedia('(pointer: coarse)').matches
const shareLabel = computed(() => (canShare ? t('bill.share') : t('bill.copy')))

const showFallback = ref(false)
/** 手动复制那个框里摆的字：刚才要复制的那一张，不一定是屏幕上这张 */
const fallbackText = ref('')
const cutResult = ref<Bill | null>(null)
const showCutResult = computed({
  get: () => cutResult.value !== null,
  set: (v) => {
    if (!v) cutResult.value = null
  },
})

async function shareBill(of: Bill | null) {
  if (!of) return
  const text = textOf(of)
  if (canShare) {
    try {
      await navigator.share({ text })
      cutResult.value = null       // 出账完成那个弹窗：发出去它的事就办完了
      return
    } catch (e) {
      if (e instanceof DOMException && e.name === 'AbortError') return   // 人自己取消的
      // 别的失败（系统不让分享）：退回复制
    }
  }
  try {
    // 局域网 http 下没有 navigator.clipboard，Quasar 这个会退回 execCommand 那条老路
    await copyToClipboard(text)
    $q.notify({ type: 'positive', message: t('bill.copied'), timeout: 1500 })
    cutResult.value = null
  } catch {
    // 老路也走不通（浏览器不让）：退回手动复制
    fallbackText.value = text
    showFallback.value = true
  }
}

/** 固定费面板。出账之前要先让它把没存完的存掉 */
const fixedPanel = ref<InstanceType<typeof MonthlyFixed> | null>(null)

/**
 * 出账进行中。从点下「出账单」到整条流程走完（或者确认框被取消）都占着：
 * 连点两下按钮会叠出两个确认框，确认框里连点两下「确定」onOk 会跑两遍 ——
 * 第二发的「先按上期记上」落在第一张出完之后，后端把它当成新一期，
 * 又记一笔房租、再出一张只有房租的账单，弹出来的还是那张的转账方案
 */
const cutting = ref(false)

/**
 * 确认框开着时按返回：只关框，不离开账单页。去登录页的不拦（登录过期是被踢出去的，不是人按的返回）
 */
let closeCutDialog: (() => void) | null = null
onBeforeRouteLeave((to) => {
  if (!closeCutDialog || to.name === 'login') return true
  closeCutDialog()
  return false
})

/** 出账单：把这一刻之前记的账归到一张单子上。**不锁定任何东西** */
async function doCut() {
  if (cutting.value) return
  cutting.value = true
  // 固定费面板上刚填的那一格可能还没存完（点「出账单」那一下才失焦）。先等它存完 ——
  // 存不上的就别出账：那个数字会在出账之后被当成新的一笔记进**下一张**，
  // 而「先按上期记上」还可能替同一项再记一笔
  const panel = fixedPanel.value
  const unsaved = (await panel?.flush()) ?? 0
  if (unsaved) {
    $q.notify({ type: 'warning', timeout: 5000, message: t('bill.cutUnsaved', { n: unsaved }) })
    cutting.value = false
    return
  }
  // **弹框之前先重取。** 面板和账单都是缓存先上屏的：室友刚删了一项、刚记重了一笔、
  // 刚有人出过账，这边一概不知（切回前台才重取，还有 30 秒节流）。确认框是出账前
  // 最后一道人工核对，拿旧缓存拼出来的「还空着」「先按上期记上」等于替人看错了。
  // 一次 /api/monthly 加一次草稿账单，手机上一两百毫秒；按钮已经在转圈占着锁。
  // 取不到就别出账 —— 断网时出账本来也出不成
  try {
    bills.monthlyWritten()          // 别复用这之前发出去的那一发：它回来的可能是存之前的样子
    await Promise.all([bills.loadMonthly('draft'), load()])
  } catch (e) {
    $q.notify({ type: 'negative', message: errorText(e) })
    cutting.value = false
    return
  }
  // 等的时候走开过（去了别的页、切去「已出账」又切回来，面板都换了一个）：不再弹框，
  // 不然框盖在别的页上，或者拿旧单子的数拼；没存上的那几项也没人拦了
  if (fixedPanel.value !== panel || bills.tab !== 'draft') {
    cutting.value = false
    return
  }
  const b = bill.value
  if (!b?.entry_count) {
    // 重取之后草稿空了：刚被别人出掉了
    $q.notify({ type: 'warning', message: t('errors.nothing_to_cut') })
    cutting.value = false
    return
  }
  // 弹框这一刻看到的最近一张。「先按上期记上」和出账都带着它回去：两台手机同时出账时，
  // 后到的那台撞 409 bill_changed、什么都不动 —— 原来它会把房租再记一遍，多出一张只有房租的单子。
  // 老后端不给这个字段就不带，行为和原来一样（core/cutHints.cutParams）
  const after = cutParams(b.prev_statement_id)
  // 默认勾上＝这张单子把固定费也结了。不勾＝把固定费留在草稿里，只结日常那部分。
  // 刚出过账又出一张（后端按设置里的天数判定），固定费那轮还没到，默认就别带上 ——
  // 但得把理由写出来，不然框子自己跳成没勾会让人以为坏了。
  const withMonthlyByDefault = b.suggest_monthly !== false
  // 默认没勾上时才多说一句。Quasar 的对话框不认换行，要换行就得开 html。
  // 开 html 只为换行（和灰字那一段的颜色），每一段都先转义：固定费的名字是用户起的，
  // 带个 `<` 就会被当标签吞掉（见 src/html.ts）
  const gap = b.days_since_prev_cut ?? 0
  const hints: string[] = []
  const say = (text: string, cls?: string) =>
    hints.push(cls ? `<span class="${cls}">${escapeHtml(text)}</span>` : escapeHtml(text))
  // **这台手机上还有没补交的离线草稿**：出账之后补交，它们进的是下一张，群里那张就少了它们。
  // 只劝先补交，不替人交、不拦 —— 响应丢在路上的那种其实已经记上了，「会进下一张」对它不成立
  if (drafts.count) say(t('bill.cutPendingDrafts', { n: drafts.count }))
  if (!withMonthlyByDefault) {
    say(gap === 0 ? t('bill.monthlyOffHintToday') : t('bill.monthlyOffHint', { n: gap }))
  }
  // **哪几项固定费还空着，出账前说一声。**
  // 电、气、水在日本是三张分开寄的账单，到得不齐是常态；漏一项就是这张单子
  // 少收几千日元，而且要等发进 LINE 群之后才有人发现，三个人的转账方案得推倒重来。
  // 日常编辑时「空框＝0，不出声」是对的，但出账是不可逆的那一步，这儿不该继续沉默
  // 开了「和上期一样」、这期还没记的：出账这一步多给一个勾（默认勾上）替人按上期记上。
  // 这一步原来是打开账单页就自动做的，改成人点之后，忘了点就是房租按 0 出账 ——
  // 所以在出账这道门口再问一次，而不是只在上面列成一个空框
  const rows = bills.monthly.draft?.rows ?? []
  const { carryable, due, waiting, multi } = cutRows(rows)
  if (due.length) say(t('bill.cutBlankFixed', { names: due.map((r) => r.name).join('、') }))
  // 隔几期才来一次、这期还没轮到的（隔月的水费）：**照样列出来**，只是灰字、只陈述事实。
  // 节奏是从历史猜的，猜错了那笔真忘了的账单就按 0 出账 —— 所以不藏、也不说「这期本来没有」
  if (waiting.length) {
    const list = waiting.map((r) => t('bill.waitingItem', { name: r.name, n: r.typical_gap ?? 0 })).join('、')
    // 前面没有「还空着」那句时（最常见：别的都填了、只剩隔月的水费）就别说「也」「同样」—— 没有可接的前文
    say(due.length ? t('bill.cutBlankWaiting', { list }) : t('bill.cutBlankWaitingOnly', { list }), 'text-grey-7')
  }
  // 「别处可能记过」：草稿里记在日常分类、备注带着这一项名字的那几笔。只问「是不是它」——
  // 不算已填、不取消照上期的勾（证据弱，子串匹配会配错）
  for (const r of [...due, ...waiting, ...carryable]) {
    const hits = (r.maybe_elsewhere ?? []).map(
      (m) => `${m.category_name ?? t('kind.expense')}·${m.title} ${formatYen(m.amount)}`,
    )
    if (hits.length) say(t('bill.cutElsewhere', { name: r.name, list: hits.join('、') }))
  }
  // 本期同一项不止一笔：可能是两台手机各记了一遍，也可能真是两张账单 —— 只说一句
  if (multi.length) {
    say(t('bill.cutDupFixed', { list: multi.map((r) => t('bill.cutDupItem', { name: r.name, n: r.entry_count })).join('、') }))
  }
  // 账单页上那块「待核对」：出账前再提一句有几处（看不看由人）。数的和那块标题上的是同一个数
  const review = Object.values(b.review ?? {}).reduce((n, rows) => n + rows.length, 0)
  if (review) say(t('bill.cutReview', { n: review }))
  // 照上期会连分法一起抄。上期那次改动要是一次性的（谁帮谁垫了一把），抄进来就是几万円的错 ——
  // 只多说一句，勾照样默认勾着，不拦
  for (const r of carryable) {
    if (r.carry_rule_changed) {
      const list = carriedRuleText(r.carry_rule_changed, nameOf) || t('bill.evenSplit')
      say(t('bill.cutCarryRule', { name: r.name, list }))
    }
    if (r.last_two_differ) say(t('bill.cutCarryDiffer', { name: r.name }))
  }
  // 头一行说清这张单子有多大：点下去之前最该对一眼的就是它。**照此刻勾着的说**：
  // 「先按上期记上」默认勾着，不算进去的话，出来的单子比这儿写的多一整笔房租
  const fixed = bills.monthly.draft?.total ?? 0
  const carrySum = carryable.reduce((n, r) => n + (r.carry_amount ?? 0), 0)
  const daily = {
    n: b.entry_count - fixedEntries.value.length,
    total: b.total_expense - fixedEntries.value.reduce((n, e) => n + (e.kind === 'expense' ? e.amount_jpy : 0), 0),
  }
  const summaryOf = (picked: string[]) => {
    // 不含固定费：照上期记上的那几笔也留在草稿里，不进这张
    if (!picked.includes('monthly')) return [t('bill.cutSummary', { n: daily.n, total: formatYen(daily.total) })]
    const size = { n: b.entry_count, total: formatYen(b.total_expense) }
    const now = fixed ? t('bill.cutSummaryFixed', { ...size, fixed: formatYen(fixed) }) : t('bill.cutSummary', size)
    if (!picked.includes('carry')) return [now]
    return [now, t('bill.cutSummaryCarry', { carry: formatYen(carrySum), total: formatYen(b.total_expense + carrySum) })]
  }
  const messageOf = (picked: string[]) =>
    [
      `<span class="text-subtitle2 text-grey-9 num">${summaryOf(picked).map(escapeHtml).join('<br>')}</span><br>${escapeHtml(t('bill.cutConfirm'))}`,
      ...hints,
    ].join('<br><br>')
  // 「先按上期记上」跟着「包括固定费」的默认走：这张默认不结固定费（刚出过一张）时，
  // 替人记上的房租只会留在草稿里等下一张 —— 那就别默认勾
  const ticked = ref(withMonthlyByDefault ? ['monthly', ...(carryable.length ? ['carry'] : [])] : [])
  // 「先按上期记上」那个勾上写出**记成谁垫的**：一笔房租记给错的人就是十几万的错。
  // 照后端的 carry_payer_id 说（它就是照上期真会用的那个人），前端不自己推算
  const carryText = (r: MonthlyRow) => {
    const amount = formatYen(r.carry_amount ?? 0)
    const payer = r.carry_payer_id == null ? '' : nameOf(r.carry_payer_id)
    return payer ? t('monthly.carriedItem', { name: r.name, amount, payer }) : `${r.name} ${amount}`
  }
  const dialog = $q.dialog({
    title: t('bill.cut'),
    message: messageOf(ticked.value),
    html: true,
    ok: { label: t('bill.cut'), color: 'primary', unelevated: true, noCaps: true },
    cancel: { flat: true, noCaps: true, color: 'grey-7' },
    options: {
      type: 'checkbox',
      model: ticked.value,
      // Quasar 的对话框不报「勾选变了」，只有这个校验每变一次都带着新值问一遍：借它跟着改头一行
      isValid: (picked) => {
        ticked.value = picked as string[]
        return true
      },
      items: [
        { label: t('bill.includeMonthly'), value: 'monthly' },
        ...(carryable.length
          ? [{
              label: t('bill.cutCarry', { list: carryable.map(carryText).join('、') }),
              value: 'carry',
            }]
          : []),
      ],
    },
  })
  const stopFollowing = watch(ticked, (picked) => dialog.update({ message: messageOf(picked) }))
  let fired = false
  closeCutDialog = () => dialog.hide()
  dialog.onDismiss(() => {
    closeCutDialog = null
    stopFollowing()
  })
  dialog.onCancel(() => { cutting.value = false })
  dialog.onOk(async (picked: string[]) => {
    if (fired) return
    fired = true
    try {
      if (picked.includes('carry')) {
        // 先记上再出账。**没全记上就整个停下**：带着一个空的房租把账单出掉，比晚一步出账糟糕得多。
        // 原来只拦了异常：carry 回一句 failed（垫付人刚被标搬走、上期有好几笔）照样出账，
        // 房租按 0 冻结进一张已经发出去的单子。后端静默跳过的（刚被关掉「和上期一样」、
        // 刚归档）连 failed 都不进 —— 所以逐项对，不只看 failed（core/cutHints.shouldStopAfterCarry）
        const { created, failed } = await api.post<CarryResult>('/api/monthly/carry', {
          category_ids: carryable.map((r) => r.category_id),
          ...after.carry,
        })
        bills.monthlyWritten()
        const carried = shouldStopAfterCarry(carryable, created, failed)
        if (carried.stop) {
          stopAfterCarry(carried.skipped, created, failed)
          return
        }
      }
      const withMonthly = picked.includes('monthly')
      const st = await api.post<Statement>(`/api/statements?include_monthly=${withMonthly}${after.query}`)
      // 出账把所有缓存都变旧了（草稿清空、多出一张单子、固定费整批挪走），整体重取。
      // **固定费那份缓存以前不在这里面**，于是切回「未出账」会把刚出账的那批
      // 当本期草稿画出来，还可点可改。
      // **先作废、先切过去，再取方案**：取方案那一发断了网也不能把这两步跳过去
      bills.invalidate()
      bills.tab = 'current'         // 出完账就该看这张新单子；地址不动
      // **出成了就是出成了。** 下面这几次取数断了网，不许再冒一条「连不上服务器」——
      // 结果框就摆在那儿，配上一条红字，人会以为没出成。
      // 出完账立刻把「谁给谁多少」摆出来 —— 这是出账之后马上要做的事，
      // 不该让人再自己翻回去找；取不到就说一句去哪儿看
      const cut = await api.get<Bill>(`/api/statements/${st.id}/bill`).catch(() => null)
      if (cut) cutResult.value = cut
      else $q.notify({ type: 'warning', message: t('bill.cutDoneNoPlan') })
      await bills.ensure('current').catch(() => {})
      void bills.loadMonthly('draft').catch(() => {})   // 顺手补热，切回草稿不白闪
      // 记一笔那屏的「日期不许选回已出账范围」靠 ledger.prevCutAt，
      // 出完账不刷新的话它还是出账前的旧值，锁就形同虚设
      await ledger.refresh().catch(() => {})
    } catch (e) {
      // 409 bill_changed（刚有人在别的手机上出过账）也走这儿：什么都没动，重取之后
      // 草稿多半空了、按钮自己灰掉；还有新账的话人看过新的再点
      $q.notify({ type: 'negative', message: errorText(e) })
      // 半路失败时服务器那边可能已经动过了（「先按上期记上」记进去了、出账出了、
      // 只是后面那个取数断了）。不重取的话面板上房租还是空框，人再填一遍就是两笔
      void load().catch(() => {})
      void bills.loadMonthly('draft').catch(() => {})
      void ledger.refresh().catch(() => {})
    } finally {
      cutting.value = false
    }
  })
}

/**
 * 「先按上期记上」没全记上：停下、**不出账**，把面板和草稿重取一遍，让那一行自己说为什么
 * （「人变了，要重填」「上期有好几笔，要自己填」）。已经记上的那几笔留在草稿里，重取之后看得见；
 * 再点出账时后端认得它们已经处理过，不会再记一遍
 */
function stopAfterCarry(skipped: MonthlyRow[], created: CarryResult['created'], failed: CarryResult['failed']) {
  const lines: string[] = []
  const multi = failed.filter((f) => f.reason === 'last_multi')
  const other = failed.filter((f) => f.reason !== 'last_multi')
  if (other.length) lines.push(t('monthly.carryFailed', { list: other.map((f) => f.name).join('、') }))
  if (multi.length) lines.push(t('monthly.carryFailedMulti', { list: multi.map((f) => f.name).join('、') }))
  if (skipped.length) lines.push(t('bill.cutCarrySkipped', { list: skipped.map((r) => r.name).join('、') }))
  lines.push(t('bill.cutStopped'))
  $q.notify({
    type: 'warning',
    timeout: 10000,
    multiLine: true,
    html: true,
    message: lines.map(escapeHtml).join('<br>'),
  })
  void bills.loadMonthly('draft').catch(() => {})
  void load().catch(() => {})
  if (created.length) void ledger.refresh().catch(() => {})
}
</script>

<style scoped>
/* 头卡骨架：总高和 BillHead 里各行钉死的高度加起来一样（230） */
.skel-head { height: 230px; padding: 14px 16px 12px; }
.skel-row { height: var(--nagaya-fee-row-h); }
.skel-row + .skel-row { height: calc(var(--nagaya-fee-row-h) + 1px); border-top: 1px solid var(--nagaya-line); }

/* 主操作条：压在底部 Tab 之上 */
.actions :deep(.q-btn) { min-height: 48px; font-size: 15px; font-weight: 600; }
/* 日文「請求書をコピー」在 375 宽正好差几像素：图标收紧一点、不许折到字的上面 */
.actions :deep(.q-btn__content) { flex-wrap: nowrap; white-space: nowrap; }
.actions :deep(.q-btn .on-left) { margin-right: 6px; }
/* 两块严格各占一半。用 grid 而不是 flex：flex 下两边算出来的 flex 一样，
   实测仍然是 188/156，内容宽度还在暗中起作用；grid 的 1fr 1fr 是确定的 */
.actions > * { min-width: 0; }
/* 画在底栏里：不需要 fixed、不需要 z-index、也不用和底栏叠 1px 防缝 */
.actions {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  /* 页面收到 --nagaya-max-w 居中，这条压在它上面的操作栏也得跟着收，
     否则宽屏上按钮会跑到内容外面去 */
  padding: 8px max(16px, calc((100% - var(--nagaya-max-w)) / 2 + 16px)) 4px;
}
/* 出过的单子只有一件事可做：分享。整宽一颗 */
.actions.single { grid-template-columns: 1fr; }
/* 下边距不用自己留：操作条在底栏里，Quasar 会把底栏总高算进页面容器 */
.bill-text {
  white-space: pre-wrap;
  word-break: break-word;
  font-size: 12px;
  line-height: 1.6;
  margin: 0;
  user-select: all;
}
</style>
