import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import { api } from 'src/api/client'
import type { BackupAlert, Category, Member, Setting } from 'src/api/types'
import { forgetAvatars } from 'src/avatars'
import { useAuth } from 'src/stores/auth'

/** 成员、分类、配置 —— 变得少，登录后拉一次就够。 */
export const useMeta = defineStore('meta', () => {
  const auth = useAuth()
  const members = ref<Member[]>([])
  const categories = ref<Category[]>([])
  const settings = ref<Setting[]>([])

  const activeMembers = computed(() => members.value.filter((m) => m.is_active))

  /**
   * 自己排第一位。记账的人十有八九记的是自己付的那笔，也最常在分摊里找自己 ——
   * 让它总在最左边/最上面，眼睛不用每次重新找。
   */
  const activeMembersSelfFirst = computed(() => {
    const me = auth.me?.id
    const mine = activeMembers.value.filter((m) => m.id === me)
    return [...mine, ...activeMembers.value.filter((m) => m.id !== me)]
  })
  const byId = computed(() => Object.fromEntries(members.value.map((m) => [m.id, m])))

  /**
   * **某一天**在籍的人，自己排第一。
   *
   * 记一笔可以把日期往回调（调到上次出账那天为止），而后端是按**这笔账的日期**
   * 挑参与人的（ledger.active_members(on)）。前端要是拿「今天在籍」去算预览，
   * 日期一旦跨过谁的入住日/退出日，预览和落库就分到了不同的人头上 —— 差的是
   * 整整一份钱，界面上一声不吭。
   */
  function membersOn(date: string): Member[] {
    const on = members.value.filter((m) => date >= m.joined_on && (!m.left_on || date <= m.left_on))
    const me = auth.me?.id
    return [...on.filter((m) => m.id === me), ...on.filter((m) => m.id !== me)]
  }

  /** 日常记账那屏的分类：不含每月一次的固定项，也不含归档的 */
  const dailyCategories = computed(() =>
    categories.value.filter((c) => !c.monthly && !c.archived),
  )
  /** 出账单时顺手填的固定项 */
  const monthlyCategories = computed(() =>
    categories.value.filter((c) => c.monthly && !c.archived),
  )
  /**
   * 按 id 反查分类，**含归档的**。
   * 历史账目要靠它显示名字和图标 —— 只拿未归档列表去反查的话，
   * 归档掉一个分类，它名下所有历史账目当场掉成「支出」两个字加默认图标。
   */
  const categoryById = computed(() =>
    Object.fromEntries(categories.value.map((c) => [c.id, c])),
  )

  function setting<T>(key: string, fallback: T): T {
    const row = settings.value.find((s) => s.key === key)
    return row === undefined || row.value === null ? fallback : (row.value as T)
  }

  /**
   * 这三样是整个界面的地基（布局要等 members 到齐才渲染），所以**存一份在本地**。
   *
   * 离线冷启动原来是死的：meta.load() 一抛，布局那句 v-if="meta.members.length"
   * 永远不成立，整个 app 停在转圈上 —— 而「断网也能填完、回来补交」（D15）
   * 正是这个 App 的卖点之一，偏偏在最需要它的时候用不了。
   */
  const CACHE_KEY = 'nagaya.meta'

  /** 换人用之前把本地这份忘掉 —— 上一位的成员/分类/设置不该留给下一位 */
  function forget(): void {
    members.value = []
    categories.value = []
    settings.value = []
    backupAlert.value = null
    last = ''
    forgetAvatars()
    try {
      localStorage.removeItem(CACHE_KEY)
    } catch {
      /* 隐私模式下删不了就算了 */
    }
  }

  /**
   * 上一次落进本机缓存的那份服务器原样（JSON 串），只用来判断要不要再写一遍 localStorage。
   * 「要不要换数组」不看它，看屏上那份（见 load）
   */
  let last = ''

  /** 先用本机那份把界面撑起来（冷启动不等网络）。有就返回 true */
  function useCached(): boolean {
    try {
      const raw = localStorage.getItem(CACHE_KEY)
      if (!raw) return false
      const cached = JSON.parse(raw) as { m: Member[]; c: Category[]; s: Setting[] }
      if (!cached.m?.length) return false
      if (raw !== last) {
        members.value = cached.m
        categories.value = cached.c ?? []
        settings.value = cached.s ?? []
        last = raw
      }
      return true
    } catch {
      return false
    }
  }

  /**
   * 第几发。切回前台那一发和「删掉这一项」之后那一发交错时，先发的晚回来
   * 会把刚归档的分类、刚存的备注盖回旧的 —— 只认最后发出的那一发（和 ledger.refresh 同一个办法）
   */
  let seq = 0
  /** 就地换过几次（见 patch）。load 的 GET 在路上时换过，回来的那份就是改之前的 */
  let edits = 0

  /**
   * 存成功之后，把后端返回的那一行就地换进来，不必整份重取。
   *
   * **都走这儿，别自己 map 数组。** 在途的 load 回来时要知道「这期间换过」：
   * 不然慢网下刚关掉的「算最少转账」，被一秒前发出去的旧响应又弹回开着 ——
   * 库里是对的，人看着以为没存上，再点一次就真改错了
   */
  function patch(what: 'members', saved: Member): void
  function patch(what: 'categories', saved: Category): void
  function patch(what: 'settings', saved: Setting): void
  function patch(what: 'members' | 'categories' | 'settings', saved: Member | Category | Setting): void {
    edits += 1
    if (what === 'members') members.value = members.value.map((x) => (x.id === (saved as Member).id ? (saved as Member) : x))
    else if (what === 'categories') {
      categories.value = categories.value.map((x) => (x.id === (saved as Category).id ? (saved as Category) : x))
    } else settings.value = settings.value.map((x) => (x.key === (saved as Setting).key ? (saved as Setting) : x))
  }

  async function load(): Promise<void> {
    const my = ++seq
    const mine = edits
    try {
      const [m, c, s] = await Promise.all([
        api.get<Member[]>('/api/members'),
        // 拉全量（含归档）：展示用的列表自己过滤，反查名字要用全量，
        // 否则归档一个分类会让它名下的历史账目失名
        api.get<Category[]>('/api/categories?include_archived=true'),
        api.get<Setting[]>('/api/settings'),
      ])
      if (my !== seq) return
      // 路上就地换过：这份是改之前的，扔掉重取一次。不能只扔不取 ——
      // 等着它的可能是「刚加了一个人」之后那一发，扔了新加的就不出现
      if (mine !== edits) return load()
      const json = JSON.stringify({ m, c, s })
      // 服务器那份变了才写缓存
      if (json !== last) {
        last = json
        try {
          localStorage.setItem(CACHE_KEY, json)
        } catch {
          /* 隐私模式下存不了就算了，只是下次离线启动没得回退 */
        }
      }
      // 切回前台、改完设置都会重拉一遍，而十有八九什么都没变 —— 没变就**不换数组**：
      // 换了的话 byId、在籍名单这些 computed 全部作废，账目页几百行跟着整个重画一遍。
      // **和屏上那份比，不和上次拉到的比**：各处保存后只就地换了本地数组、没动 last，
      // 别人再把值改回原样时，服务器那份和 last 一字不差，却和屏上不一样
      if (json === JSON.stringify({ m: members.value, c: categories.value, s: settings.value })) return
      members.value = m
      categories.value = c
      settings.value = s
    } catch (e) {
      // 有缓存就照常开门；一次都没成功过（新装的 PWA 首次就离线）才认输
      if (my === seq && !useCached()) throw e
    }
  }

  /**
   * 记新账时默认算谁付的：设置里的「默认垫付人」—— **前提是他那天还住在这儿**。
   * 人搬走之后这条设置往往没人记得去改，照用的话，新记的日用品都算成已经不住
   * 这儿的人垫的，账单反过来叫留下的人给他转账。不在籍就退回自己
   */
  function defaultPayerOn(date: string): number | null {
    const set = setting<number | null>('default_payer_id', null)
    if (set !== null && membersOn(date).some((m) => m.id === set)) return set
    return auth.me?.id ?? null
  }

  /**
   * 备份出问题了没有（GET /api/backup/alert 给的码，null ＝ 没事）。
   *
   * 备份失败、停摆原来只在「更多 → 设置 → 备份」那一块看得见，而平时没人会去看 ——
   * 这屋没有邮件也没有推送，盘满了、目录没了，备份就一声不吭地停着。底栏「更多」和
   * 「设置」页签上亮一个红点，人顺手点进去就看到那一块。**每次现场问，不存结论**：
   * 开 App 一次、切回前台一次。哪些情况算「出问题」是后端判的（同盘、刚改完目录、
   * 自己关了自动备份都不算，否则红点常亮，到真出事那天没人当回事）
   */
  const backupAlert = ref<string | null>(null)
  async function loadBackupAlert(): Promise<void> {
    try {
      backupAlert.value = (await api.get<BackupAlert>('/api/backup/alert')).alert ?? null
    } catch {
      /* 问不到（断网、老后端没有这个接口）就当这次没消息：不亮红点，也不报错 */
    }
  }

  return {
    members, categories, settings,
    activeMembers, activeMembersSelfFirst, membersOn, byId, defaultPayerOn,
    dailyCategories, monthlyCategories, categoryById,
    setting, load, patch, useCached, forget,
    backupAlert, loadBackupAlert,
  }
})
