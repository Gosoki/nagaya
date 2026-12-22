<!--
  分摊编辑器 —— SPEC §7.4 点名的「最难的一屏」。

  每人一行：头像 + 权重 + 调整额 + 实时金额。

  **只有「按比例」一种模式。** 原来还有个「固定金额」模式，但它是冗余的：
  权重全 1、调整额填「目标金额 − 均分额」就能表达任意一组金额（家賃
  45,000/40,000/35,000 ＝ 权重 1:1:1 加 +5,000/0/−5,000）。而且比例模式永远
  自动配平，压根出不了「合计对不上」那种不自洽的状态 —— 那道保护本来就是
  固定金额模式自己招来的。

  预览用前端的分摊引擎算（本地即时，不往返服务器）；**保存后以后端返回的
  shares 为准**，两边靠共享 fixture 锁住不漂（SPEC §7.3）。
-->
<template>
  <div ref="rootEl">
    <!-- 列头：比例 / 调整 / 应担 三件事摆在一排，一眼看得出它们的关系。
         调整额原来藏在下面一个折叠里，看不见它是加在比例结果之上的 -->
    <div class="head-row text-grey-6">
      <div />
      <!-- 比例那格是块居中的药丸，不是右对齐的数字，表头跟着它居中 -->
      <div class="text-center">{{ t('split.weight') }}</div>
      <div class="text-right">{{ t('split.adjustment') }}</div>
      <div class="text-right">{{ income ? t('split.shareIn') : t('split.share') }}</div>
    </div>

    <div
      v-for="m in members"
      :key="m.id"
      class="member-row"
      :class="{ out: isOut(m.id) }"
    >
      <!-- 点**头像**＝这个人这笔不参与（比例设 0），再点一下恢复。
           「谁没在」是改分摊时最常做的事，不该还要先点开比例再选一次。

           **名字不接这一下**：名字那块又宽又靠着屏幕左边，是拇指扶着手机时
           最容易蹭到的地方，而蹭一下改的是钱怎么分。头像是个有边界的圆，
           要点它得瞄一下 —— 这一点「要瞄一下」正是我们想要的 -->
      <div class="name-col row items-center no-wrap">
        <button
          class="avatar-btn"
          type="button"
          :aria-pressed="isOut(m.id)"
          :aria-label="`${m.display_name}：${t('split.excludeHint')}`"
          :title="t('split.excludeHint')"
          @click="toggleOut(m.id)"
        >
          <MemberAvatar :member-id="m.id" />
        </button>
        <div class="name ellipsis">{{ m.display_name }}</div>
      </div>

      <!--
        比例就在**原地左右拨**，不弹层。

        弹层的毛病是「盖住了你正在看的那一行」：拨的是比例，而要盯的是右边
        那个应担数字 —— 一个浮层正好压在它们中间。行内轮子拨的时候三行应担
        当场跟着变，看得见因果。

        不用输入框：真机 iOS 上 type=number 没有上下箭头，改个 0/1 得弹出
        数字键盘挡半屏。这样全程不碰键盘。
      -->
      <div class="weight-col">
        <!-- 中间那个凹槽。它标的是「哪一格算数」，画在轮子底下 -->
        <div class="wheel-slot" aria-hidden="true" />
        <div
          :ref="(el) => setTrack(m.id, el)"
          class="wheel"
          :class="{ live: armed === m.id, off: weightOf(m.id) === 0 }"
          tabindex="0"
          role="spinbutton"
          :aria-label="m.display_name"
          :aria-valuenow="weightOf(m.id)"
          :aria-valuemin="WEIGHT_CHOICES[0]"
          :aria-valuemax="WEIGHT_CHOICES[WEIGHT_CHOICES.length - 1]"
          @click="arm(m.id)"
          @focus="arm(m.id)"
          @keydown.left.prevent="step(m.id, -1)"
          @keydown.right.prevent="step(m.id, 1)"
          @keydown.down.prevent="step(m.id, -1)"
          @keydown.up.prevent="step(m.id, 1)"
          @keydown.home.prevent="step(m.id, -WEIGHT_CHOICES.length)"
          @keydown.end.prevent="step(m.id, WEIGHT_CHOICES.length)"
          @scroll="onRoll(m.id, $event)"
          @touchstart="armed === m.id && $event.stopPropagation()"
        >
          <button
            v-for="n in WEIGHT_CHOICES"
            :key="n"
            type="button"
            tabindex="-1"
            class="tick"
            :class="{ on: weightOf(m.id) === n }"
            @click.stop="pick(m.id, n)"
          >
            {{ n }}
          </button>
        </div>
      </div>
        <!--
          调整额要能填负数（「Zen 这顿少担 1,000」），而 **iOS 的数字键盘上
          没有减号** —— inputmode 的 numeric / decimal、以及 type=number，
          弹出来的都是纯 0-9；tel 那个有 + 没有 −。减号只在全键盘的「123」那一层。

          原来的办法是干脆用全键盘（inputmode="text"），代价是为了填一个数字
          要面对一整个字母键盘。现在改成：数字键盘 + 一个减号开关。

          **符号只由按钮表示，框里只放数值。** 两边都带符号的话屏幕上会出现
          「− -12,000」，一个减号说两遍；而按钮上印「±」等于什么都没说 ——
          它不告诉你现在是正是负。亮着的减号才说得出「这一格是减的」。
          键盘上打得出减号的（外接键盘、安卓）照样打，两条路都通。
        -->
        <div class="adj-col">
          <button
            class="sign"
            type="button"
            :class="{ on: adjNeg(m.id) }"
            :aria-pressed="adjNeg(m.id)"
            :aria-label="t('split.negative')"
            @click="flipAdj(m.id)"
          >
            <span />
          </button>
          <input
            class="num-input"
            :class="{ neg: adjNeg(m.id) }"
            :aria-label="`${m.display_name} ${t('split.adjustment')}`"
            type="text"
            inputmode="numeric"
            placeholder="0"
            :value="adjDisplay(m.id)"
            @input="onAdjInput(m.id, $event)"
            @compositionend="onAdjInput(m.id, $event)"
            @blur="tidyAdj(m.id)"
          />
        </div>

      <!-- 这一格问的是「他该出多少」，所以三种答案各说各的话：
             不参与  比例 0、也没有调整额 —— 答案不是 ¥0（那是个**看起来算过了**的数字），
                     是「这笔没他的份」。小字原来挂在名字底下，那一列窄，会折行
             —       还没填金额，根本没得算。固定费那一屏一排 ¥0 看着就像坏了
             ¥n      正常 -->
      <div
        class="share-col"
        :class="{
          'text-grey-5': !isOut(m.id) && (!amount || (preview?.[String(m.id)] ?? 0) === 0),
          excluded: isOut(m.id),
          long: shareText(m.id).length >= 8,
          longer: shareText(m.id).length >= 10,
        }"
      >
        {{ shareText(m.id) }}
      </div>
    </div>

    <!-- 合计只在对不上时说。对得上是常态，天天摆着「合计 ＝ 上面那个大数」没有人看 -->
    <div v-if="amount && !balanced" class="row items-center total-bar">
      <div class="text-grey-7">{{ t('split.total') }}</div>
      <q-space />
      <div class="text-negative text-weight-medium">
        {{ yen(previewTotal) }}
        <span>（{{ t('split.diff') }} {{ yen(amount - previewTotal) }}）</span>
      </div>
    </div>
    <div v-if="error" class="text-negative text-caption q-mt-xs">{{ error }}</div>
    <!-- 这一笔的 1 円归谁，这边算不出来（依据是保存之后才有的 entry.id）。
         不说的话屏幕上那个数字有三分之二的概率指错人，而它看起来和别的数字一样确定 -->
    <div v-if="rotateUnknown" class="text-caption text-grey-6 q-mt-xs">
      {{ t('split.rotateHint') }}
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import type { Member } from 'src/api/types'
import MemberAvatar from 'src/components/MemberAvatar.vue'
import { awaySeed, seedResets } from 'src/core/away'
import { SplitError, split } from 'src/core/split'
import { seedToRatio } from 'src/core/seed'
import { digitsOf, group, regroupInput, toHalfWidth } from 'src/digits'
import { formatYen } from 'src/i18n'
import { useMeta } from 'src/stores/meta'

const props = defineProps<{
  amount: number
  members: Member[]
  payerId: number | null
  /**
   * 初始规则（分类默认值或这笔账已有的规则）。
   * 不给的话就是全员等权。
   *
   * 没有它会出一个很阴的 bug：选了「家賃」（默认是固定金额 45000/40000/35000）
   * 展开分摊，看到的却是 1:1:1 —— 预览本身就是错的；更糟的是手一碰
   * touched 就置位，保存时把显式的 1:1:1 传上去，把分类的固定金额规则顶掉了。
   */
  seedRule?: Record<string, unknown> | null
  /**
   * 离家模式默认剔掉的人（id 字符串）。null / 不给 ＝ 离家规则不管这一笔（改旧账、不是支出、
   * 不是离家那一类、固定费面板）；数组（可以是空的）＝ 管着，起步时按 core/away.awaySeed 剔人。
   * **剔人放在这里面、不让外面先剔好再当 seedRule 传进来**：剔过的规则按在籍名单逐人展开，
   * 谁离家、谁在籍一变它的 JSON 就变，会被下面「换了分类」那条当成换分类，把人调好的比例冲掉
   */
  away?: string[] | null
  /**
   * 「余数归谁 ＝ 逐笔轮转」时这一笔的轮转种子，后端记账时挑好的（core/rotate）。改已有的账照它算，
   * 预览和落库指的是同一个人；**新记的还没有，不传** —— 那 1 円归谁只能以后端为准
   */
  rotateSeed?: number | null
  /**
   * 收入。库里存负数，屏上按正数说：每人的数、调整额的符号一起反过来显示和写入 ——
   * 「甘 +500」＝ 甘多分到 500。存的语义不变（还是加在他那份负数上的 −500）
   */
  income?: boolean
  /**
   * 上次调过的那份（切去转账又切回来、换页又回来）。给了就从它起步、当作已经动过。
   * 只在挂上来那一刻看
   */
  initial?: Record<string, unknown> | null
}>()
const emit = defineEmits<{
  /**
   * 用户动过分摊 → 往上抛显式规则；没动过则抛 null，交给后端用默认值。
   * 顺带抛出差额：合计/差额要在**固定操作栏**里常驻（SPEC §7.4），
   * 光放在这个面板底部的话，人多了就滚到屏幕外去了。
   * `shown` 是预览此刻用的那条，动没动过都给：改旧账照它存（所见即所存），离家提示也看它
   */
  change: [rule: Record<string, unknown> | null, valid: boolean, diff: number, shown: Record<string, unknown>]
}>()

const { t } = useI18n()
const meta = useMeta()

const weights = ref<Record<string, number>>({})
const adjustments = ref<Record<string, number>>({})
const touched = ref(false)

/**
 * 输入过程中**保留用户打的原文**，否则负号活不到下一个按键：
 * 光打一个「-」时数值还是 0，`:value` 会把框重绘成空，负号当场消失，
 * 于是「a 少担 1000」这种根本输不进去 —— 而它正是这个字段存在的理由。
 */
const typing = ref<Record<string, string>>({})

/** 设成 0 之前那个人是几，恢复时原样还回去（不是一律变回 1） */
const lastNonZero = ref<Record<string, number>>({})
/** 同上，调整额。「不参与」时收起来，恢复时还回去 */
const lastAdj = ref<Record<string, number>>({})

function resetWeights() {
  // 起步规则 → 比例 + 调整额。和「没碰过就存」用的是同一个函数（src/core/seed.ts）
  const keys = props.members.map((m) => String(m.id))
  const seeded = seedToRatio(awaySeed(props.seedRule ?? null, keys, props.away ?? []), keys)
  weights.value = seeded.weights
  adjustments.value = seeded.adjustments
  typing.value = {}
  // 「不参与」时收起来的那些是**上一笔**的，换了规则就不该再还回去
  lastNonZero.value = {}
  lastAdj.value = {}
}

/** 换上一套调过的比例和调整额：只留现在这几个人的，新来的人算 1 */
function adopt(w: Record<string, number>, adj: Record<string, number>) {
  const keys = props.members.map((m) => String(m.id))
  weights.value = Object.fromEntries(keys.map((k) => [k, w[k] ?? 1]))
  adjustments.value = Object.fromEntries(keys.filter((k) => adj[k]).map((k) => [k, adj[k]!]))
}

if (props.initial) {
  touched.value = true
  adopt(props.initial.weights as Record<string, number>, props.initial.adjustments as Record<string, number>)
} else resetWeights()
/**
 * 参与人变了。
 *
 * **已经调过的比例不能被抹掉。** 参与人这个列表会因为各种与用户无关的原因
 * 重新算一遍（成员刷新、自己那条记录晚到导致「自己排第一」的顺序变了……），
 * 每次都整体重置的话，用户刚调好的分摊会在某个说不清的时刻悄悄跳回默认 ——
 * 而屏幕上只是「数字自己变了一下」，没人看得出发生了什么。
 * 固定费面板那边早就是这个规矩（load() 保留还没保存的输入）。
 *
 * 所以：没动过的整体重来；动过的只补进新来的人、去掉走了的人。
 */
watch(
  () => props.members.map((m) => m.id).join(','),
  () => {
    if (!touched.value) {
      resetWeights()
      return
    }
    adopt(weights.value, adjustments.value)
  },
)
// 换了分类 → 换一套默认规则重来。touched 一并清掉，否则会把上一个分类的规则带过去。
// **只认真正换了内容的**：categoryById 重算一次就会给出一个内容相同的新对象，
// 按引用比的话，一次无关的成员刷新就能把用户调好的比例冲掉。
// 离家规则管不管这一笔、离家的是谁，也在这儿一起判：动过的什么时候保留见 core/away.seedResets
watch(
  [
    () => JSON.stringify(props.seedRule ?? null),
    () => (props.away ? `:${props.away.join(',')}` : null),
  ],
  ([rule, away], [oldRule, oldAway]) => {
    const names = (s: string | null) => (s === null ? null : s.slice(1).split(',').filter(Boolean))
    if (!seedResets({ rule: oldRule, away: names(oldAway) }, { rule, away: names(away) }, touched.value)) return
    touched.value = false
    resetWeights()
  },
)

const rule = computed<Record<string, unknown>>(() => ({
  mode: 'ratio',
  weights: weights.value,
  adjustments: adjustments.value,
  // 余数归谁是**设置项**，不是代码里写死的值。写死成 'payer' 的话，面板上
  // 改了不生效，而且这条死值还会随规则一起存进 split_rule_json，把设置永久钉住。
  // **起步规则自己带着的优先**：改一笔旧账时，后端沿用的是那笔存下的 remainder_to，
  // 预览却拿当前设置去算，除不尽的那 1 円就指到了别人头上
  remainder_to:
    (props.seedRule?.remainder_to as string | undefined) || meta.setting<string>('remainder_to', 'payer'),
}))

/**
 * 喂给分摊算法的成员顺序。**必须和后端一样（display_order）**，不能用
 * props.members 那个「自己排第一」的展示顺序 —— 最大余数法平局时是靠成员在
 * 这个数组里的下标决胜的，顺序一换，多出来的那 1 円就落到别人头上：
 * 三人等分、金额除以 3 余 2 时（日常账里约三分之一），换个人登录，
 * 预览里多担 1 円的就换一个人，而库里存的始终是后端那一份。
 */
const order = computed(() =>
  [...props.members]
    .sort((a, b) => a.display_order - b.display_order || a.id - b.id)
    .map((m) => String(m.id)),
)
const error = ref('')

const preview = computed<Record<string, number> | null>(() => {
  error.value = ''
  if (!props.amount) return null
  try {
    return split(rule.value as never, props.amount, {
      order: order.value,
      payer: props.payerId === null ? null : String(props.payerId),
      rotateSeed: props.rotateSeed ?? 0,
    })
  } catch (e) {
    // 权重全 0 时不另外红一行「没人参与分摊」：底下的合计已经把缺口报出来了，
    // 而且旁边就写着「权重 0 ＝ 不参与」，再说一遍是噪音
    // 按错误码查文案：e.message 是写给开发看的中文，原样摆出来的话日文界面上冒一句中文
    if (e instanceof SplitError && e.code !== 'weights_all_zero') {
      error.value = t(`errors.${e.code}`, e.detail)
    }
    return null
  }
})

/**
 * 这一笔的余数**这边算不出来**。
 *
 * 「余数归谁 ＝ 逐笔轮转」时，那 1 円给到现在零头担得最少的人，要看整本账才知道，
 * 由后端在存的那一刻挑 —— 新记的这一笔这边只能拿 0 去算，会指错人。改已有的账没这问题，种子传进来了。
 *
 * 判据不靠猜「除不尽没有」：换个 seed 再算一遍，结果变了就说明这一笔的余数
 * 确实取决于它 —— 有权重和调整额掺进来时，「除得尽除不尽」根本不是一句话说得清的。
 * **为 1 円去多取一趟不值，但也不能装作知道**：下面写一句。
 */
const rotateUnknown = computed(() => {
  if (props.rotateSeed != null || !props.amount) return false
  if ((rule.value as { remainder_to?: string }).remainder_to !== 'rotate') return false
  const opts = { order: order.value, payer: props.payerId === null ? null : String(props.payerId) }
  try {
    return (
      JSON.stringify(split(rule.value as never, props.amount, { ...opts, rotateSeed: 0 })) !==
      JSON.stringify(split(rule.value as never, props.amount, { ...opts, rotateSeed: 1 }))
    )
  } catch {
    return false
  }
})

const previewTotal = computed(() =>
  Object.values(preview.value ?? {}).reduce((s, v) => s + v, 0),
)

/**
 * 比例模式**几乎**永远配平 —— 调整额再怎么填都会从基数里扣回来。
 * 唯一的例外是三个人权重全填 0：那就没人担这笔钱，整笔悬空。
 * 这时候要把缺多少报出来，并且不许存。
 */
const balanced = computed(() => !props.amount || previewTotal.value === props.amount)

watch(
  [rule, () => props.amount, touched, balanced],
  () => {
    emit('change', touched.value ? rule.value : null, balanced.value, props.amount - previewTotal.value, rule.value)
  },
  { immediate: true, deep: true },
)

/** 收入在屏上按正数说（见 props.income）：库里的数和屏上的数差一个符号 */
const sign = props.income ? -1 : 1
const yen = (n: number) => formatYen(sign * n)

/** 应担那一格写什么。太长的靠字号缩（.long / .longer），金额不许截、不许折行 */
function shareText(id: number): string {
  if (isOut(id)) return t('split.excluded')
  return props.amount ? yen(preview.value?.[String(id)] ?? 0) : '—'
}

/**
 * 比例可选的档位。
 *
 * 原来只给到 3，理由是「一排按钮，多了挑花眼」—— 那是**按钮**的毛病。
 * 换成滚轮之后不用扫视，推过去就行，所以放宽到 9：房间大小差一倍、
 * 某人长住某人偶尔来，这些都可能落在 4、5 上。
 */
const WEIGHT_CHOICES = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]
/** 一格多宽。**必须和样式里的 .tick 一致** —— 停在第几格是拿它除出来的 */
const TICK_W = 32

/**
 * 现在在拨哪一行的轮子。**没点过就拨不动。**
 *
 * 一个永远可滑的横向滚动区摆在列表行里，手指想翻页却擦到它，比例就被改了 ——
 * 而改的是钱怎么分，还没有任何提示。所以默认它只是个显示当前值的格子：
 * 点一下才亮起来、露出两边的数、才开始接手势；点到别处就收回去。
 */
const armed = ref<number | null>(null)

function arm(id: number) {
  if (armed.value === id) return
  armed.value = id
  syncWheels()
  // 点到别处就收。挂在捕获阶段：行内别的东西（比如头像那个按钮）也能正常吃到这一下
  document.addEventListener('pointerdown', onOutside, true)
}

function onOutside(e: Event) {
  const el = armed.value === null ? null : tracks.get(armed.value)
  const cell = el?.parentElement
  if (cell && e.target instanceof Node && cell.contains(e.target)) return
  disarm()
}

function disarm() {
  armed.value = null
  document.removeEventListener('pointerdown', onOutside, true)
}
onBeforeUnmount(disarm)

/** 点某一格＝直接拨到它，拨完这一下就算选完了，收回去（模板里要拦冒泡：外层轮子的点击会又把它点亮） */
function pick(id: number, n: number) {
  setWeight(id, n)
  syncWheels()
  disarm()
}

/** 键盘上的左右键。轮子本身可聚焦，读屏和外接键盘都用得上 */
function step(id: number, by: number) {
  const i = WEIGHT_CHOICES.indexOf(weightOf(id))
  const next = WEIGHT_CHOICES[Math.min(WEIGHT_CHOICES.length - 1, Math.max(0, i + by))]
  if (next !== undefined) {
    setWeight(id, next)
    syncWheels()
  }
}

/** 每一行自己的轮子。行会重建（成员变动），所以用函数式 ref 存 */
const tracks = new Map<number, HTMLElement>()
function setTrack(id: number, el: unknown) {
  if (el instanceof HTMLElement) {
    tracks.set(id, el)
    syncWheels()          // 新挂上来的那一行也要对到当前值
  } else {
    tracks.delete(id)
  }
}

/**
 * 把轮子对到当前值上。
 *
 * 不只是首屏：`toggleOut`（点头像＝不参与）、换分类重置、参与人变动，
 * 都会从外面改掉这个值 —— 轮子不跟着走的话，屏幕上那一格显示的就是旧数。
 *
 * 和 onRoll 不会打架：只有「轮子停的位置」和「当前值」对不上时才写 scrollLeft，
 * 而 onRoll 也只有在对不上时才改值，两边各自收敛。
 */
function syncWheels() {
  void nextTick(() => {
    for (const m of props.members) {
      const el = tracks.get(m.id)
      if (!el) continue
      const want = Math.max(0, WEIGHT_CHOICES.indexOf(weightOf(m.id)))
      if (Math.round(el.scrollLeft / TICK_W) !== want) el.scrollLeft = want * TICK_W
    }
  })
}
watch([weights, () => props.members.length], syncWheels, { immediate: true, deep: true })

/**
 * **藏着的时候挂上来，轮子对不上。** 固定费那几行收着时这个面板已经挂载、但是 display:none，
 * 写 scrollLeft 不生效；展开时又没有人再对一次 —— 房租三个人的比例全显示成灰的 0，
 * 右边应担却是对的。所以盯着自己的宽度：从 0 变成有宽度的那一下，再对一次
 */
const rootEl = ref<HTMLElement | null>(null)
let sizeWatcher: ResizeObserver | null = null
onMounted(() => {
  if (!rootEl.value || typeof ResizeObserver === 'undefined') return
  let width = rootEl.value.offsetWidth
  sizeWatcher = new ResizeObserver(() => {
    const now = rootEl.value?.offsetWidth ?? 0
    if (now && !width) syncWheels()
    width = now
  })
  sizeWatcher.observe(rootEl.value)
})
onBeforeUnmount(() => sizeWatcher?.disconnect())

/** 拨到哪一格就是哪一格，松手之前也一路跟着变（和调时间一个手感） */
function onRoll(id: number, e: Event) {
  // **只有激活的那一个才认滚动。**
  // 没激活时轮子是 overflow:hidden，手指滚不动它 —— 但 scrollLeft 仍然能被
  // 程序改：浏览器把聚焦元素滚进可视区、自动化脚本的 scrollIntoView，
  // 都会悄悄把比例拨走一格。值只许从「拨了的那个轮子」或明确的点击/按键来
  if (armed.value !== id) return
  const el = e.target as HTMLElement
  const i = Math.min(WEIGHT_CHOICES.length - 1, Math.max(0, Math.round(el.scrollLeft / TICK_W)))
  const n = WEIGHT_CHOICES[i]
  if (n === undefined || n === weightOf(id)) return
  setWeight(id, n)
  navigator.vibrate?.(4)          // 一格一下。iOS 上没有这个 API，静静地跳过
}

const weightOf = (id: number) => weights.value[String(id)] ?? 0
/** 这笔没他的份。**比例 0 但有调整额的不算**：他实际要出那笔调整额，得如实写出来 */
const isOut = (id: number) => weightOf(id) === 0 && !adjustments.value[String(id)]

function setWeight(id: number, n: number) {
  touched.value = true
  weights.value = { ...weights.value, [String(id)]: n }
}


/**
 * 点头像：这个人这笔不参与 / 恢复。
 *
 * **调整额要一起收掉。** 原来只把比例设 0，调整额留着：这一行写着「不参与」，
 * 可他实际应担的是那笔调整额（+500 就是 ¥500），合计照样对得上、还是绿的 ——
 * 屏幕上说他不出钱，存下去却要他出。收起来存着，恢复时原样还回去
 */
function toggleOut(id: number) {
  const key = String(id)
  const now = weightOf(id)
  if (isOut(id)) {
    setWeight(id, lastNonZero.value[key] ?? 1)
    const back = lastAdj.value[key]
    if (back) write(id, String(sign * back))
  } else {
    lastNonZero.value = { ...lastNonZero.value, [key]: now }
    const adj = adjustments.value[key]
    lastAdj.value = { ...lastAdj.value, [key]: adj ?? 0 }
    setWeight(id, 0)
    if (adj) write(id, '')
  }
}

function normalize(raw: string): { text: string; value: number } {
  const neg = raw.startsWith('-')
  const n = Number(digitsOf(raw)) || 0
  return { text: (neg ? '-' : '') + group(digitsOf(raw)), value: neg ? -n : n }
}

function onAdjInput(id: number, e: Event) {
  // 框里打进来的没有符号（符号在旁边那个按钮上），所以要把当前的符号接回去。
  // 硬件键盘直接打了减号的也算 —— 那条路上的人不会去点按钮
  if ((e as InputEvent).isComposing) return      // 输入法拼字中，等 compositionend
  const neg = adjNeg(id) || toHalfWidth((e.target as HTMLInputElement).value).includes('-')
  write(id, (neg ? '-' : '') + regroupInput(e, adjDisplay(id)).text)
}

/** 离开这一格：删掉首位后留着的「000」「0,500」整理成标准写法 */
function tidyAdj(id: number) {
  const { text, value } = normalize(adjText(id))
  const tidy = (text.startsWith('-') ? '-' : '') + (value ? Math.abs(value).toLocaleString('en-US') : '')
  if (tidy !== text) typing.value = { ...typing.value, [`a${id}`]: tidy }
}

/** 把一串原文（**屏上的符号**，可能带前导减号）落进 typing 和 adjustments */
function write(id: number, raw: string) {
  touched.value = true
  const { text, value } = normalize(raw)
  typing.value = { ...typing.value, [`a${id}`]: text }
  const next = { ...adjustments.value }
  if (value === 0) delete next[String(id)]
  else next[String(id)] = sign * value
  adjustments.value = next
}

/**
 * 减号开关。**空着的时候也按得动** —— 按完框里仍然是空的（占位符 0 照旧），
 * 只有按钮亮着，接着打数字就是负的。这和在全键盘上先打一个减号是同一件事，
 * 只是那个减号现在存在按钮上，不占输入框的位置。
 */
function flipAdj(id: number) {
  const t = adjText(id)
  write(id, t.startsWith('-') ? t.slice(1) : `-${t}`)
}

/** 这一格的内部原文，可能带前导减号 */
function adjText(id: number): string {
  const held = typing.value[`a${id}`]
  if (held !== undefined) return held
  const v = adjustments.value[String(id)]
  return v ? (sign * v).toLocaleString('en-US') : ''
}

/** 框里显示的：**只有数值，没有符号** */
const adjDisplay = (id: number) => adjText(id).replace('-', '')
/** 这一格是不是负的。空着但按过减号的也算 —— 按钮得亮着，否则人不知道自己按过 */
const adjNeg = (id: number) => adjText(id).startsWith('-')

/** 父组件切完分类想恢复默认时调它 */
defineExpose({
  reset() {
    touched.value = false
    resetWeights()
  },
  /** 把这个人加回来，别人调好的不动。没动过的不用管（起步规则自己会重来），本来就不算他的分法也不动 */
  include(id: number) {
    if (!touched.value || !isOut(id)) return
    const keys = props.members.map((m) => String(m.id))
    const w = lastNonZero.value[String(id)] ?? seedToRatio(props.seedRule ?? null, keys).weights[String(id)]
    if (w) setWeight(id, w)
  },
})
</script>

<style scoped>

/* 列宽按内容的体量分，不是一刀切四等分：
     · 调整和应担都是钱，必须等宽 —— 数字对不齐一眼就看出来歪
     · 比例只装一位数，给 56px 刚好放下那颗药丸；等分的话是个大空框
     · 剩下的全给名字
   表头和下面的值共用同一套 grid 列，所以不可能错位。 */
.head-row,
.member-row {
  display: grid;
  /* 四列在 375 上是挤的，每一列都按它真正要装的东西给：
       · 比例 96 ＝ 三格 × 32：中间那格算数，左右各一整格 —— 点得到，不是两条边角料
       · 调整装得下**五位数**「12,345」（16px 实测约 51px；符号在旁边的按钮上，框里只放数）
         外加一个正负号按钮（24）。试过放到六位数，名字和应担两列就挤了 —— 你定的是五位
       · 应担最宽是「¥43,914」≈ 56，留一点余量就够
       · 名字那列只剩头像 + 两三个字，超了省略号 */
  grid-template-columns: minmax(0, 0.62fr) 96px minmax(0, 0.88fr) minmax(0, 0.70fr);
  align-items: center;
  column-gap: 2px;
}
.head-row {
  padding: 8px 0 2px;
  font-size: 12px;
  letter-spacing: 0.04em;
}
.name-col {
  min-width: 0;
  text-align: left;
  color: inherit;
}
/* 只有头像这一圈接「不参与」那一下。做成圆形、和头像同宽 ——
   点击区就是你看见的那个圆，边界在哪一眼就知道；
   拿名字当按钮的话，可点区会一路延到屏幕左边，扶手机就会蹭到 */
.avatar-btn {
  flex: 0 0 auto;
  width: 30px;
  height: 44px;               /* 竖向撑到拇指的底线；横向一寸不进名字那块 */
  margin-right: 8px;
  padding: 0;
  border: none;
  border-radius: 50%;
  background: transparent;
  display: grid;
  place-items: center;
  cursor: pointer;
}
/* 比例和调整之间留一道明显的空 —— 它们是两种不同的输入，不该挨在一起 */
/* 正负号按钮在左、数字靠右。比例和调整之间那道空留着 ——
   它们是两种不同的输入，挨在一起看着就乱 */
.adj-col {
  display: flex;
  align-items: center;
  padding-left: 2px;
}
/* 正负开关：手指点得到的是 28 × 44，看得见的是里面那颗 24 的圆（span）。
   往左借 4px，右边的数字框一点不让。默认是灰色的「＋」—— 不点它这一格就是加的，这是常态；
   点一下翻成一颗红圆点「−」，那一格是减的。
   两个状态各自印着**当前**是什么，不是印着「点我会变成什么」 */
.sign {
  flex: 0 0 28px;
  height: 44px;
  margin-left: -4px;
  padding: 0;
  border: none;
  background: transparent;
  display: grid;
  place-items: center;
  cursor: pointer;
}
.sign span {
  position: relative;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  color: var(--nagaya-ink-4);
  transition: background 0.12s, color 0.12s;
}
/* ＋ 和 − 是两道 CSS 画的杠，不是字 ——
   字体里的「−」挂在数学轴上，比圆心高一点点，套进圆里就是歪的；
   两道杠用 inset:0 + margin:auto 居中，是几何正中，换字体也不会跑 */
.sign span::before,
.sign span::after {
  content: '';
  position: absolute;
  inset: 0;
  margin: auto;
  border-radius: 1px;
  background: currentColor;
}
.sign span::before { width: 11px; height: 2px; }   /* 横杠：两个状态都在 */
.sign span::after { width: 2px; height: 11px; }    /* 竖杠：只有「＋」有 */
.sign.on span {
  background: var(--nagaya-neg);
  color: var(--nagaya-on-fill);
}
/* 深色下 --nagaya-neg 是给「字」提亮过的浅红，白杠压在上面发虚：杠改用卡片底色 */
html.dark .sign.on span { color: var(--nagaya-surface); }
.sign.on span::after { display: none; }
/* 金额一个字都不许截，也不许折行：放不下就缩一号 */
/* flex-end 不用 text-align：再长也是往左边的空里伸，不顶出卡片右边 */
.share-col { display: flex; justify-content: flex-end; padding-left: 4px; white-space: nowrap; font-variant-numeric: tabular-nums; font-size: 15px; }
.share-col.long { font-size: 14px; }
.share-col.longer { font-size: 12px; }

.member-row { min-height: 52px; }
/* 权重 0 ＝ 这个人这笔不参与。整行压灰，1:1:0 一眼就认得出来 */
.member-row.out .name { color: var(--nagaya-ink-4); }
.member-row.out .share-col { color: var(--nagaya-ink-3); }     /* 「不参与」是要读的字，淡不得 */
.member-row.out .name { text-decoration: line-through; }
.member-row.out .q-avatar { opacity: 0.4; }
/* 名字那列只剩 40 来像素，四个字就截了。比例轮子没激活时只露中间一格，左边空着 28px ——
   借给名字用；轮子亮起来要露出左右两格，那一刻收回来 */
.name {
  max-width: calc(100% - 38px + 28px);     /* 38 ＝ 头像和它右边的空 */
  flex: 0 0 auto;
  font-size: var(--nagaya-fs-body);
}
.member-row:has(.wheel.live) .name { max-width: calc(100% - 38px); }
/* 「不参与」占的是应担那一格：比数字小一号，一眼看得出它不是钱 */
.excluded {
  font-size: 12px;
  color: var(--nagaya-ink-3);
}
/* 数字框本身要够高：44px 说的是**可点区域**，输入框太矮拇指点不准 */
/* 比例那颗药丸：44px 是可点区域的底线，拇指点得准 */
.weight-col { position: relative; display: flex; justify-content: center; }
/* 行内的小轮子。窗口 96px ＝ 三格：中间那格算数，两边各露一格说明「还有」 */
.wheel {
  /* 不给 z-index：凹槽在 DOM 里排在它**前面**，本来就画在下面。
     给了反而会越过固定操作条画到「记入账」按钮上面去 */
  position: relative;
  display: flex;
  width: 96px;                  /* 三格：中间那格算数，左右各一格整整齐齐，点得到 */
  height: 44px;                 /* 拇指的底线 */
  /* **没激活就滚不动**：默认只是个显示当前值的格子，两边的数被遮住，
     手势也不接。点一下（.live）才露出来、才开始拨 */
  overflow-x: hidden;
  outline: none;
  /* 一格一停。没有 snap 它会停在两格之间，「到底算几」就说不清了 */
  scroll-snap-type: x mandatory;
  /* 首尾两格也要停得到中间：(96 − 32) / 2 */
  padding: 0 32px;
  scrollbar-width: none;
  -webkit-overflow-scrolling: touch;
  /* **横向归轮子、竖向归页面**，只去掉双击放大和捏合。原来写的是 pan-x ——
     那等于「竖着划在这儿不算数」：手指落在这一格上往上推，页面一动不动，
     而这一格正好在屏幕中间，最容易被当成滚动区（注释原来写反了） */
  touch-action: pan-x pan-y;
  /* 没激活时只露中间那一格 —— 看上去就是个安静的数字，不像个能滑的条 */
  -webkit-mask-image: linear-gradient(to right, transparent 33%, #000 33%, #000 67%, transparent 67%);
  mask-image: linear-gradient(to right, transparent 33%, #000 33%, #000 67%, transparent 67%);
  transition: -webkit-mask-image 0.15s;
}
.wheel.live {
  overflow-x: auto;
  /* 激活之后只在最外缘淡一点点：左右那两格要**看得清也点得到**，
     淡到 30%/70% 的话它们正好被吃掉，屏幕上还是只有一个数 */
  -webkit-mask-image: linear-gradient(to right, transparent 0, #000 13%, #000 87%, transparent 100%);
  mask-image: linear-gradient(to right, transparent 0, #000 13%, #000 87%, transparent 100%);
}
.wheel::-webkit-scrollbar { display: none; }
.tick {
  /* 没激活时整格不接点击 —— 那一下要落到轮子身上（＝激活它），
     而不是把旁边那个半露的数字选中 */
  pointer-events: none;
  /* **flex-shrink 必须是 0**：默认会被压扁成一格 3px，整条轮子就不滚了 */
  flex: 0 0 32px;              /* 和脚本里的 TICK_W 必须一致 */
  width: 32px;
  height: 44px;
  padding: 0;
  scroll-snap-align: center;
  border: none;
  background: transparent;
  color: var(--nagaya-ink-4);
  font-size: 16px;
  font-variant-numeric: tabular-nums;
  cursor: pointer;
}
.wheel.live .tick { pointer-events: auto; }

/* **小屏（iPhone SE 一代那种 320）先保钱。**
   那块屏连「12,000」加一个应担都排不下，三格的轮子只会把数字挤断 ——
   而被截断的是金额，轮子少露一格只是手感差一点。360 以下退回两格半 */
@media (max-width: 359px) {
  .member-row,
  .head-row {
    grid-template-columns: minmax(0, 0.62fr) 80px minmax(0, 0.88fr) minmax(0, 0.70fr);
  }
  .wheel {
    width: 80px;
    padding: 0 24px;            /* (80 − 32) / 2 */
  }
}
.tick.on { color: var(--nagaya-ink); font-weight: 600; }
/* 凹槽：中间那一格的底。轮子是透明的，它从底下透出来 */
.wheel-slot {
  position: absolute;
  top: 0;
  left: 50%;
  width: 32px;
  height: 44px;
  margin-left: -16px;
  border-radius: var(--nagaya-r-sm);
  background: var(--nagaya-fill);
  pointer-events: none;
  transition: box-shadow 0.15s;
}
/* 激活了就给凹槽描一圈 —— 「现在拨的是这一格」得看得见 */
.wheel.live + .wheel-slot,
.weight-col:has(.wheel.live) .wheel-slot {
  box-shadow: inset 0 0 0 2px var(--nagaya-accent);
}
/* 不参与那一行：凹槽收成一圈细线，别让一个空槽看着像还填着东西 */
.member-row.out .wheel-slot {
  background: transparent;
  box-shadow: inset 0 0 0 1px var(--nagaya-line);
}

.num-input {
  width: 100%;
  min-width: 0;
  border: none;
  border-radius: var(--nagaya-r-sm);
  outline: none;
  background: var(--nagaya-fill);
  text-align: right;
  font-family: inherit;
  font-size: 16px;           /* 16 是 iOS 的底线：再小一点，聚焦时整页会被放大 */
  /* 左边只留 3px：数字右对齐，左内边距只在填满（五位数）时才用得到 */
  padding: 0 6px 0 3px;
  height: 38px;              /* 行高 52，输入框占满大半 —— 拇指点得准 */
  font-variant-numeric: tabular-nums;
  color: inherit;
}
.num-input:focus { box-shadow: inset 0 0 0 1.5px var(--nagaya-accent); }
.num-input::placeholder { color: var(--nagaya-ink-4); }
/* 开关亮着时数字跟着变红 —— 红圆点加一个黑数字，是两个半句话；
   一整格都红了，「这一格是减的」才是一眼的事，不用回头去看那颗按钮 */
.num-input.neg {
  color: var(--nagaya-neg);
  background: color-mix(in srgb, var(--nagaya-neg) 10%, transparent);
}

.total-bar {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--nagaya-line);
  font-size: 15px;
}
</style>
