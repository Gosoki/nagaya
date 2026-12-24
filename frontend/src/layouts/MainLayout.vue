<!-- 外壳：内容在上，导航在下。
     主操作一律放屏幕下半部的拇指区（SPEC §7.4），顶部只放不常点的东西。 -->
<template>
  <q-layout view="hHh lpR fFf">
    <!-- 顶栏固定在布局上，不放进页面里：账单两页之间切换时它不该跟着卸载重建，
         切页只换中间那块内容，上下两条都不动 -->
    <!-- **永远渲染，哪怕里头一样都没有。**
         viewport-fit=cover + black-translucent ＝ 内容铺到屏幕最顶、状态栏压在上面。
         得有一个东西替所有页面把 safe-area-inset-top 占掉，而这个东西必须是
         固定定位的顶栏本身（padding 加在 body/layout 上推不动 fixed 元素）。
         没内容时它的高度就是安全区本身：非刘海机上是 0，和以前一模一样；
         刘海机上是一条和顶栏同色的带子，正好垫在状态栏后面，字也才看得清。
         Quasar 会量它的实际高度去顶下面的内容，所以页面不用各自再算一遍 -->
    <q-header ref="headEl" class="app-bar">
      <DraftBanner v-if="drafts.count" />
      <!-- **断网时屏幕上的数字是旧的，这件事必须说出来。**
           账单页就是三个人掏手机转账前盯的那一屏；室友刚填了水费、刚点了
           「确认已完成」，这边一无所知，照着旧数字转钱，转错了才发现。
           一条细带子，不挡内容，但一眼看得见 -->
      <!-- 离家模式：只在**本人**屏幕上挂一条。功能照常用，只是说清楚「新记的伙食默认不算你」 -->
      <div v-if="auth.me?.away" class="top-bar away-bar row items-center no-wrap">
        <q-icon name="luggage" size="16px" class="q-mr-xs" />
        <div class="col ellipsis">
          {{ awayCategory ? t('common.awayBar', { category: awayCategory }) : t('common.awayBarNoCategory') }}
        </div>
      </div>
      <div v-if="stale" class="top-bar row items-center no-wrap">
        <q-icon :name="online ? 'sync_problem' : 'cloud_off'" size="16px" class="q-mr-xs" />
        <div class="col ellipsis">{{ online ? t('common.staleData') : t('common.offline') }}</div>
        <button class="top-bar-btn" type="button" @click="refetch">{{ t('common.retry') }}</button>
      </div>
      <!-- 四个分区顶上那一条**都由布局在这儿画**，页面自己不往顶栏里塞东西 ——
           原来记一笔那条是页面 Teleport 进来的，顶栏要等页面挂载那一拍才长高 -->
      <AddTabs v-if="route.name === 'add'" />
      <BillTabs v-if="onBillTabs" />
      <EntriesSearch v-if="route.name === 'entries'" />
      <div v-if="route.name === 'settings'" class="page-title">{{ t('nav.settings') }}</div>
    </q-header>

    <!-- **底栏排在页面容器前面。** 各页的固定操作条是 Teleport 到底栏里那个
         插槽的，而冷启动时（meta 命中本地缓存、不必等网络）页面会和布局在
         同一拍挂载 —— 底栏要是排在后面，那一刻插槽还不存在，Teleport 找不到
         目标，操作条整条渲染不出来。QLayout 算偏移看的是组件自己，不看 DOM 顺序。
         光靠顺序还不够：token 过期重新登录那条路，布局和页面同一拍挂载、整棵树还没进
         document，照样找不到 —— 所以各页写的是 <Teleport defer> -->
    <q-footer ref="footEl" class="app-bar footer-safe">
      <!-- 各页自己的固定操作条（「记入账」「出账单」）画在这儿 —— 见各页的 Teleport。
           **不再用「量底栏高度 + fixed 定位」那一套**：量早一拍（安全区还没生效、
           图标字体还没到）就会把操作条摆进底栏里，头一次进应用正好撞上这一拍。
           放进底栏之后位置由布局决定，一个数都不用量，Quasar 还会把底栏的总高
           （导航 + 这一条）算进页面的下边距，内容也不会被盖住 -->
      <div class="footer-slot" />
      <!-- 不用 q-route-tab：它的高亮跟着 vue-router 的 matched 链走，而编辑页、
           固定费那一屏这些路由不是分区的子路由，站在上面底栏一个 Tab 都不亮
           （账单曾经分三个平级路由时就踩过）。这里改成「路由 → 所属分区」自己算，点击自己导航。
           那个空的 update 不能去：没有人接的话 QTabs 点一下就自己换高亮 ——
           「改动还没保存」选了「继续改」，人没走成，亮的却是没去成的那一格 -->
      <q-tabs
        :model-value="navSection"
        @update:model-value="() => {}"
        dense
        no-caps
        indicator-color="transparent"
        active-color="primary"
        class="nav-tabs"
      >
        <q-tab name="add" icon="add_circle" :label="t('nav.add')" @click="go('add')" />
        <q-tab name="bill" icon="receipt" :label="t('nav.bill')" @click="go('bill')" />
        <!-- 不能再用 receipt_long：和旁边「账单」的 receipt 长得几乎一样，
             底栏里两格一个样，只能靠位置认 -->
        <q-tab name="entries" icon="format_list_bulleted" :label="t('nav.entries')" @click="go('entries')" />
        <!-- 红点 ＝ 备份出问题了（meta.backupAlert）。备份的状态只在「设置 → 备份」
             那一块看得见，平时没人会去看 -->
        <q-tab
          name="settings"
          icon="settings"
          :label="t('nav.settings')"
          :alert="meta.backupAlert ? 'negative' : false"
          @click="go('settings')"
        />
      </q-tabs>
    </q-footer>
    <!-- 布局诊断条：设置页版本号连点 5 下才会出现，平时不渲染 -->
    <LayoutProbe v-if="debugLayout" />
    <!-- 左右滑切底栏四格。只管内容这一块：顶栏的页签、底栏的按钮和小算盘上划不算 -->
    <q-page-container
      @touchstart.passive="swipe.start"
      @touchend.passive="swipe.end"
      @touchcancel.passive="swipe.drop"
    >
      <!-- 「记一笔」和「改一笔」是**同一个页面组件**两条路由：不给 key 的话，
           从编辑页点底栏「记一笔」，Vue 会复用那个实例 —— onMounted 不重跑，
           表单里还摆着刚才那笔旧账，按「记入账」就把它又记了一遍。
           只给编辑页单独的 key：账单那几条路由（/bill/:id 进来会被改写回 /bill）
           不能因为地址变了就整页重建 -->
      <router-view v-if="meta.members.length" v-slot="{ Component, route: r }">
        <component :is="Component" :key="r.name === 'entry-edit' ? `edit-${r.params.id}` : String(r.name)" />
      </router-view>
      <!-- 起不来就得说出来。原来只有一个转圈：拉不到基础数据时它会一直转下去，
           人只能看着一个永远不会停的动画 —— 而这恰好是断网时的默认下场 -->
      <div v-else-if="bootFailed" class="column flex-center q-pa-xl text-center" style="height: 60vh">
        <q-icon name="cloud_off" size="40px" color="grey-5" />
        <div class="text-grey-7 q-my-md">{{ t('common.offlineBoot') }}</div>
        <q-btn outline no-caps color="primary" :label="t('common.retry')" @click="boot" />
      </div>
      <div v-else class="column flex-center" style="height: 60vh">
        <q-spinner-dots size="40px" color="primary" />
      </div>
    </q-page-container>

  </q-layout>
</template>

<script setup lang="ts">
import { useQuasar } from 'quasar'
import { useI18n } from 'vue-i18n'

import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { errorText } from 'src/api/client'
import { applyAppearance } from 'src/appearance'
import { syncPrefs } from 'src/prefs'
import { warmPages } from 'src/router'
import { useOnline } from 'src/composables/online'
import { usePageSwipe } from 'src/composables/pageSwipe'
import AddTabs from 'src/components/AddTabs.vue'
import BillTabs from 'src/components/BillTabs.vue'
import LayoutProbe from 'src/components/LayoutProbe.vue'
import EntriesSearch from 'src/components/EntriesSearch.vue'
import DraftBanner from 'src/components/DraftBanner.vue'
import { useAuth } from 'src/stores/auth'
import { useBills } from 'src/stores/bills'
import { useDrafts } from 'src/stores/drafts'
import { useLedger } from 'src/stores/ledger'
import { useMemos } from 'src/stores/memos'
import { useMeta } from 'src/stores/meta'
import { useNav } from 'src/stores/nav'

const { t } = useI18n()
const $q = useQuasar()
const meta = useMeta()
const auth = useAuth()
/** 离家模式管的那一类叫什么（设置 away_category_id）。没设就是空串 */
const awayCategory = computed(() => {
  const id = meta.setting<number | null>('away_category_id', null)
  return id === null ? '' : (meta.categoryById[id]?.name ?? '')
})
const bills = useBills()
const ledger = useLedger()
const drafts = useDrafts()
const memos = useMemos()
const nav = useNav()
const route = useRoute()
const router = useRouter()

/**
 * 「账单」这一格代表的是一整个分区，不只是 /bill 那一页 —— 固定费那一屏
 * 只能从账单页进去，站在那儿底栏也该亮着「账单」。
 * 新加账单相关的路由时记得加进来 —— test/nav-section.spec.ts 会盯着。
 */
const BILL_SECTION = ['bill', 'monthly']

const navSection = computed(() => {
  const name = String(route.name ?? '')
  if (BILL_SECTION.includes(name)) return 'bill'
  // 改一笔账：从账单点进来的还亮着账单，其余算流水。从哪儿来问浏览器历史
  // （vue-router 把上一页的地址记在里头），刷新一下也还认得
  if (name === 'entry-edit') return cameFromBill() ? 'bill' : 'entries'
  return name
})
const cameFromBill = () => /^\/(bill|monthly)\b/.test(String(router.options.history.state.back ?? ''))

/** 底栏：不在那一页就过去，已经在了就回顶 */
function go(name: string) {
  // 账单那一节没有「首页路由」可回 —— 它两页共用一个地址。
  // 点底栏的账单＝回到最近那张，而不是停在上次翻开的某张旧账单上
  if (name === 'bill') bills.detail = null
  // 同理：点底栏的「记一笔」＝回到这一屏的起点 —— 表单那一面、类型是支出。
  // 不拨的话，人站在备忘上点这一格，路由没变、屏幕也没变（底栏成了死键），
  // 上次选的「转账」也会一直留着
  if (name === 'add') nav.goAddHome()
  if (route.name !== name) {
    void router.push({ name }).then((failure) => {
      // 从那一笔的编辑页点底栏「流水」＝看全部流水；按返回才是回到刚才搜的那几笔（router 的 afterEach）。
      // 走成了才清：半路选了「继续改」的，搜索词还得留着
      if (name === 'entries' && !failure) ledger.search = ''
    })
  }
  // 流水带着筛选、搜着东西时，再点一下是回到「全部流水」
  else if (name === 'entries' && (ledger.search || Object.keys(route.query).length)) {
    ledger.search = ''
    void router.replace({ name })
    window.scrollTo({ top: 0 })
  }
  else window.scrollTo({ top: 0, behavior: 'smooth' })
}

/** 左右滑和点底栏走同一条路：落在哪、清掉什么都一样 */
const swipe = usePageSwipe(() => String(route.name ?? ''), go)

/** 布局诊断条开着没有（设置页版本号连点 5 下切换，存在本机） */
const debugLayout = (() => {
  try {
    return localStorage.getItem('nagaya.debugLayout') === '1'
  } catch {
    return false
  }
})()

/** 账单那两页才显示页签 */
const onBillTabs = computed(() => route.name === 'bill')

const bootFailed = ref(false)

/**
 * 趁有网、趁空闲，把还没打开过的几页先取回来（怎么取见 router 的 warmPages）。
 *
 * 页面是点到才取的，断网时点一页没打开过的就打不开（局域网 http 部署没有 SW 兜底）。
 * 等账本取到了才开始 —— 那说明服务器够得着，首屏也已经画完了
 */
function prefetchPages() {
  const idle = window.requestIdleCallback ?? ((run: () => void) => setTimeout(run, 1500))     // iOS 没有前者
  idle(() => void warmPages())
}

async function boot() {
  bootFailed.value = false
  // 本机记着上次的身份和成员/分类/设置：**先照着它把界面画出来**，网络请求在后台一起发。
  // 原来要等 /auth/me 回来、再等成员三件回来才画 —— 两个来回的白转圈；服务器够不着
  // （手机流量下连家里的局域网地址）时一直转到系统放弃连接
  if (auth.useCached() && meta.useCached()) {
    void Promise.allSettled([auth.restore(), meta.load(), ledger.refresh().then(prefetchPages), syncPrefs(true), meta.loadBackupAlert()])
    return
  }
  try {
    if (!auth.me) await auth.restore()
    await meta.load()          // 失败时它自己会回退到本地缓存
  } catch {
    bootFailed.value = true
    return
  }
  // 深浅色、主题色：别的设备上可能改过。首帧已经按本机缓存上过色了，不用等它
  void syncPrefs(true).catch(() => {})
  void meta.loadBackupAlert()
  // 账本刷新失败**不该挡住界面**：离线时照样要能把这一笔填完存成草稿
  try {
    await ledger.refresh()
    prefetchPages()
  } catch {
    /* 离线。草稿那条路不依赖它 */
  }
}

/**
 * 备忘被别人删了、我写在上面的字没处存：原文交还给人，要的话另加一条。
 * 放在这儿：补存多半是网回来时在别的页上做的，备忘那一屏不在
 */
watch(() => memos.lost, (list) => {
  if (!list.length) return
  memos.lost = []
  for (const m of list) {
    $q.notify({
      type: 'warning', timeout: 0, message: t('memo.lost', { name: m.name, text: m.text }),
      actions: [
        {
          label: t('memo.readd'), color: 'dark',
          handler: () => void memos.create(m.title, m.body).then(() => {
            $q.notify({ type: 'positive', message: t('entry.saved'), timeout: 2000 })
          }, (e: unknown) => {
            memos.lost = [...memos.lost, m]                  // 没加上：字还在，再摆一次
            $q.notify({ type: 'negative', message: t('memo.failed', { reason: errorText(e) }), timeout: 5000 })
          }),
        },
        { icon: 'close', color: 'dark', round: true },
      ],
    })
  }
}, { immediate: true })

const online = useOnline()
/** 屏幕上的数字靠不靠得住：断网，或者这一屏的数最近一次没取到 */
const stale = computed(
  () => !online.value || Boolean(route.name === 'entries' ? ledger.lastError : bills.lastError),
)
function refetch() {
  lastSync = Date.now()
  // 重取**屏幕上正在显示的那一张**：翻着旧账单时原来刷的是最新那张 ——
  // 细带消失了，屏幕上那张却还是断网前的数
  if (bills.tab === 'draft') bills.reload('draft').catch(() => {})
  else if (bills.detail !== null) {
    bills.reload(`st:${bills.detail}`).catch(() => {})
    bills.reload('current').catch(() => {})
  } else bills.reload('current').catch(() => {})
  if (bills.monthly.draft) bills.loadMonthly('draft').catch(() => {})
  void meta.load().catch(() => {})
  void ledger.refresh().then(prefetchPages).catch(() => {})
  void memos.retry()
}
// 网回来了就自己重取，不用人去点「重试」
watch(online, (now, before) => {
  if (now && !before) refetch()
})

/** 底栏。只给 remeasure() 做冷启动那一下的重排用（操作条画在底栏里之后，它的高度已经没人读了） */
const footEl = ref<{ $el: HTMLElement } | null>(null)
const headEl = ref<{ $el: HTMLElement } | null>(null)
let headWatch: ResizeObserver | null = null

/**
 * 顶栏的真实高度（含刘海安全区）。它随页面变：编辑页只有安全区，
 * 四个分区各有一条 52 高的，断网、有草稿时再加细带。
 *
 * **拿来挡键盘。** iOS 弹键盘时会把聚焦的输入框滚进可视区，而它默认会一直
 * 滚到页面最顶 —— 也就是钻到这条固定顶栏底下，金额那个大数字被切掉一截。
 * 量出来写进 --nagaya-header-h，再由 scroll-padding-top 告诉浏览器
 * 「滚到这儿就够了」。用量的不用写死：写死的话记一笔那屏会多让出一截空白。
 */
function measureHeader() {
  const el = headEl.value?.$el
  if (!el) return
  document.documentElement.style.setProperty(
    '--nagaya-header-h',
    `${Math.ceil(el.getBoundingClientRect().height)}px`,
  )
}

/**
 * **键盘弹起时把顶栏拽回可视区。**
 *
 * iOS 的规矩：`position: fixed` 钉的是**布局视口**，而键盘并不改布局视口，
 * 它让**可视视口**在里面上下滑。于是键盘一起、手指一滑，顶栏（连同那条
 * 「支出/收入/转账/备忘」）就滑出屏幕不见了 —— sticky 也一样中招，因为
 * 两者都不知道可视视口挪了。
 *
 * offsetTop 就是「可视视口在布局视口里往下挪了多少」，照着它反向平移即可。
 *
 * **只动 transform，不动 top/bottom。** 之前给底部按钮条改 bottom 那一版，
 * iOS 的键盘动画会分帧抛 resize，按钮一格格挪，卡得难看；transform 走合成器，
 * 不触发重排。rAF 合并一下，一帧最多写一次。
 */
/**
 * **手指一滑就收键盘。**
 *
 * iOS 上键盘开着时，滑动手势进行中 fixed 元素是冻住的 —— 顶栏跟一段就卡住，
 * 松手才跳回来，而 offsetTop 还有个上限（＝键盘高度），到顶之后更跟不动。
 * 这是 WebKit 的行为，JS 赢不了。
 *
 * 那就绕开：要滑动，就说明这一刻他在看下面的东西，不在打字 —— 收掉键盘，
 * 顶栏、按钮条、底下那片空白当场全部回位。很多 iOS app 就是这么做的。
 *
 * 只认**真手势**，而且要划过 8px 才算：点按钮时手指难免蹭一两像素，
 * 那种不能算成「他要滚了」。在输入框自己身上划（选字）也不算。
 */
let touchY = 0
function onTouchStart(e: TouchEvent) {
  touchY = e.touches[0]?.clientY ?? 0
}
function onTouchMove(e: TouchEvent) {
  const el = document.activeElement as HTMLElement | null
  if (!el || (el.tagName !== 'INPUT' && el.tagName !== 'TEXTAREA')) return
  if (e.target === el) return
  if (Math.abs((e.touches[0]?.clientY ?? 0) - touchY) < 8) return
  el.blur()
}

let vvRaf = 0
function trackHeader() {
  const vv = window.visualViewport
  const el = headEl.value?.$el
  if (!vv || !el) return
  const keyboard = window.innerHeight - vv.height - vv.offsetTop
  // 键盘没起就把 transform 摘干净：桌面/安卓上这段等于不存在
  const y = keyboard > 40 ? Math.round(vv.offsetTop) : 0
  el.style.transform = y ? `translateY(${y}px)` : ''
  // 提示条在顶栏正下方，跟着一起挪（tokens.css 的 .q-notifications__list--top）
  document.documentElement.style.setProperty('--nagaya-vv-top', `${y}px`)
}
function onViewport() {
  if (vvRaf) return
  vvRaf = requestAnimationFrame(() => {
    vvRaf = 0
    trackHeader()
  })
}

/**
 * 上下两条一起重排、重量。
 *
 * **重排是为了主屏 app 冷启动那一下。** iOS 先按「网页」那会儿的视口高度排版
 * （比全屏矮一截），fixed 的顶栏/底栏照这个高度定了位；视口随后长到全屏，
 * WebKit 却不回头重新定位 —— 底栏悬在半空，要切一下页面（整页重排）才落回去。
 *
 * 所以替它做「切一下页面」那次重排：把两条的 position 临时改掉、强制一次布局、
 * 再改回来，WebKit 只能按**当前**视口重新摆。两步在同一个任务里完成，中间不会
 * 画出一帧；位置本来就对的设备上，这是一次看不见的空操作。
 */
function remeasure() {
  // Quasar 的 $q.screen.height 只在 visualViewport 抛 resize 时才重读，
  // 而冷启动时视口长到全屏那一下 iOS 不一定抛 —— 布局的 min-height 就按
  // 网页那会儿的矮高度钉住了。替它抛一次，让它重读 innerHeight
  window.visualViewport?.dispatchEvent(new Event('resize'))
  for (const el of [headEl.value?.$el, footEl.value?.$el]) {
    if (!el) continue
    el.style.position = 'absolute'
    void el.offsetHeight
    el.style.position = ''
  }
  measureHeader()
}

onMounted(() => {
  remeasure()
  // **多量几次。** 首帧量到的常常不是最终高度：字体（图标字体尤其）是异步到的，
  // 安全区在 standalone 下也可能晚一拍才生效 —— 量早了就把小一号的值写死在那儿。
  // ResizeObserver 只在元素自己变了才响，而「字体到了」这种变化它有时赶不上
  void (document as Document & { fonts?: FontFaceSet }).fonts?.ready.then(remeasure)
  window.addEventListener('load', remeasure)
  window.addEventListener('resize', remeasure)
  window.addEventListener('orientationchange', remeasure)
  // 冷启动时视口是分几拍长到全屏的，什么时候长完没有事件可等 —— 多敲几下
  for (const ms of [100, 300, 800, 1500]) setTimeout(remeasure, ms)
  window.addEventListener('pageshow', remeasure)

  window.visualViewport?.addEventListener('scroll', onViewport)
  window.visualViewport?.addEventListener('resize', onViewport)
  document.addEventListener('touchstart', onTouchStart, { passive: true })
  document.addEventListener('touchmove', onTouchMove, { passive: true })
  if (typeof ResizeObserver === 'undefined') return
  if (headEl.value?.$el) {
    headWatch = new ResizeObserver(measureHeader)
    headWatch.observe(headEl.value.$el)
  }
})
onBeforeUnmount(() => {
  headWatch?.disconnect()
  window.removeEventListener('load', remeasure)
  window.removeEventListener('resize', remeasure)
  window.removeEventListener('orientationchange', remeasure)
  window.removeEventListener('pageshow', remeasure)
  window.visualViewport?.removeEventListener('scroll', onViewport)
  window.visualViewport?.removeEventListener('resize', onViewport)
  document.removeEventListener('touchstart', onTouchStart)
  document.removeEventListener('touchmove', onTouchMove)
  if (vvRaf) cancelAnimationFrame(vvRaf)
})

// 只有流水那页要留着弹性滚动 —— 它的下拉刷新站在「拉到顶还能再拉一截」
// 这个动作上。别的页一律关掉：键盘弹起时拉过头会露出一条藏青带（见 tokens.css）
watch(
  () => route.name,
  (name) => document.documentElement.classList.toggle('bounce-ok', name === 'entries'),
  { immediate: true },
)

// 名字和图标是这屋自己设的，而页签标题/小图/主屏清单都不是 Vue 管的 DOM，
// meta 一到手就手动贴上去（见 src/appearance.ts）
watch(
  () => [meta.setting<string>('app_name', ''), meta.setting<number>('app_icon_version', 0)] as const,
  // 设置还没到手时别贴：先贴一份「没名字、没图标」、再贴真的，主屏清单会被取好几遍
  ([name, version]) => meta.settings.length && applyAppearance(name, version),
  { immediate: true },
)

/**
 * 切回前台就重新拉一次 meta。
 *
 * App 的名字和图标是**全屋共用**的一份（存在后端的设置里），但原来只有冷启动
 * 才会去拉 —— 室友在设置里改完，另外两个人的 app 还挂在后台，切回来看到的
 * 仍是旧名字旧图标，而且可能挂上好几天。成员、分类同理。
 *
 * 只在真的回到前台时拉，失败不打扰：这一下纯属「顺手对一下表」。
 */
/** 上一次整套对表是什么时候 */
let lastSync = Date.now()
/**
 * 切出去没多久就回来的（去 LINE 贴个账单、看一眼消息），不用整套重取一遍 ——
 * 一次对表是十来个请求，而这种来回一天能有几十次
 */
const RESYNC_AFTER_MS = 30_000

function onVisible() {
  if (document.visibilityState !== 'visible') return
  // 从后台切回来，iOS 同样可能按旧视口摆 fixed 元素 —— 这一条每次都要做
  remeasure()
  if (Date.now() - lastSync < RESYNC_AFTER_MS) return
  lastSync = Date.now()
  void meta.load().catch(() => {})
  // 自己的资料和偏好也对一下：语言、深浅色、主题色都跟着账号走，
  // 在另一台设备上改过的，切回来就该换上。顺带把「上次冷启动时没认出自己」补上
  void auth.restore()
  void syncPrefs(true).catch(() => {})
  // 挂在后台的这段时间，室友可能记了账、出了账 —— 流水和账单原来从不重取，
  // 一直要到整页刷新才看得到
  void ledger.refresh().catch(() => {})
  bills.refreshViews()
  void memos.sync()
  // 备份是挂在后台那几天里停的：切回来顺手再问一次，红点该亮就亮、修好了就灭
  void meta.loadBackupAlert()
}

onMounted(() => {
  void boot()
  document.addEventListener('visibilitychange', onVisible)
})
onBeforeUnmount(() => document.removeEventListener('visibilitychange', onVisible))
</script>

<!-- 非 scoped：全局 :root 布局变量，和几屏共用的布局类 -->
<style>
:root {
  /* 手机是主场。平板/电脑上不收一下的话，列表会被拉成「名字贴最左、
     数字贴最右」中间一片空白 —— 收到一个手机宽度居中，全站一致 */
  --nagaya-max-w: 480px;
  /* 顶栏统一高度：页签、返回条都用它，和底部 Tab（57px）呼应 */
  --nagaya-head-h: 52px;
  /* 顶栏真实高度（含安全区）。0 只是首帧兜底，挂载后 measureHeader() 写回来 */
  --nagaya-header-h: 0px;
  /* 「本期固定费」那一块的尺寸。同一块东西有两套实现 —— 未出账那页是可编辑面板，
     已出账那页是只读列表 —— 两边长得必须一样。数写在这儿一份，免得又各自走散 */
  /* 48 不是 40：这五个格子是每个月真要动手打字的地方，而输入框比行矮 4px。
     40 的时候框只有 34 高、上下两框之间只隔 7px，拇指往下偏一点就把水费
     打进了燃气那行 —— 而这一屏「改完自动保存」，没有确认也没有撤销 */
  --nagaya-fee-row-h: 48px;
  --nagaya-fee-amount-fs: 16px;
  /* 金额列离右边多远。未出账那页那儿站着展开箭头，已出账那页用内边距占出来 */
  --nagaya-fee-amount-gap: 50px;
  /* 「加一条 / 加一项」那种收尾行的高度。备忘和固定费设置两处共用 */
  --nagaya-add-row-h: 50px;
}
/* 顶上的细带：离线 / 没取到新数、有草稿没交、离家中。都是一行。
   颜色用 warning 一路：这不是错误，是「你看到的可能不是最新的」；离家那条只是告知，用主题色 */
.top-bar {
  min-height: 36px;
  padding: 0 8px 0 16px;
  background: var(--nagaya-warn-bg);
  color: var(--nagaya-warn);
  font-size: var(--nagaya-fs-label);
}
.top-bar.away-bar {
  background: var(--nagaya-accent-bg);
  color: var(--nagaya-accent);
}
/* 细带上点得动的字：看着 36 高，手指点得到的是 44 */
.top-bar-btn {
  position: relative;
  min-height: 36px;
  padding: 0 8px;
  border: none;
  background: none;
  color: inherit;
  font: inherit;
  font-weight: 600;
  cursor: pointer;
}
.top-bar-btn::after { content: ''; position: absolute; inset: -4px 0; }
/* 每一块的标题条。未出账和已出账两页、四个块共用这一份，免得又各写各的。
   高度写死 44：只有「本期固定费」那条右边带着 16px 的合计，撑出 44 高，
   别的标题条只有 14px 的字、自然高度 41 —— 不钉死的话同一页上四条不齐 */
.section-head {
  min-height: 44px;
  padding-top: 16px;
  padding-bottom: 4px;
}

/* 设置那屏顶上只有个标题，和另外三屏的页签条一样高 */
.page-title {
  height: var(--nagaya-head-h);
  line-height: var(--nagaya-head-h);
  text-align: center;
  font-size: var(--nagaya-fs-title);
  font-weight: 600;
}

/* 二级页面的返回条。原来三个页面各写各的，最矮的只有 42px，挤在一起显得小气 */
.page-head {
  display: flex;
  align-items: center;
  gap: 4px;
  min-height: var(--nagaya-head-h);
  padding: 0 4px;
  font-size: 17px;
  font-weight: 600;
}
.q-page {
  max-width: var(--nagaya-max-w);
  margin: 0 auto;
}
/* 刘海屏/灵动岛：顶栏往下让出安全区 */
.q-header { padding-top: env(safe-area-inset-top); }
/*
  **整个布局至少一屏高，由 CSS 说了算，不看 JS 量的数。**
  QLayout 把 min-height 写成行内的 `$q.screen.height px`，那个数是启动时量的
  innerHeight —— 主屏 app 冷启动时它还是网页那会儿的矮高度。记一笔那屏内容
  不满一屏，文档就比屏幕矮一截，底栏跟着文档底边悬在半空；账单页内容长，
  撑过了一屏，所以从来没事。100dvh 由 WebKit 自己按当前视口算
*/
.q-layout--standard { min-height: 100vh !important; min-height: 100dvh !important; }
/*
  **聚焦时滚到哪儿为止。** iOS 弹键盘会把聚焦的框滚进可视区，默认一直滚到
  页面最顶 —— 那儿正是固定顶栏和状态栏，金额那个大数字被切掉一截。
  scroll-padding 是给滚动容器（这里是整页）划的「别往这儿放」的边。
*/
html { scroll-padding-top: calc(var(--nagaya-header-h) + 8px); }
/*
  **聚焦时别被顶栏和状态栏盖住。** iOS 弹键盘时会把聚焦的输入框滚到布局视口
  最顶上，而那儿正是状态栏和固定顶栏所在 —— 金额框就是这么被吃掉的。
  scroll-margin-top 告诉浏览器「滚到这儿就够了」，Safari 14.5 起支持。
*/
/* **只管上面那头。** 下面那头原来也留了 147px（底栏 + 操作条），可它的意思是
   「滚进视野时下面得空出这么多」—— 于是一聚焦就多往上滚一截，内容底下吊出
   一大片空白。键盘本来就把下半屏占了，那块空白纯属白让 */
input,
textarea { scroll-margin-top: calc(var(--nagaya-header-h) + 8px); }
</style>

<style scoped>
/* 刘海屏/手势条：底栏内缩到安全区以内，否则最后一个 tab 会被手势条压住 */
.footer-safe {
  padding-bottom: env(safe-area-inset-bottom);
}
</style>
