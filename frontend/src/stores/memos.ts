/**
 * 备忘。
 *
 * 两样东西拼成一屏：
 *   * **固定费那几项**的常驻备忘 —— 写在 Category.note 上。它们本来就是一份
 *     现成的清单，不必再抄一遍；而且「水费隔月收」这种事每期都成立，
 *     写进某一笔账的备注里，下个月就找不着了
 *   * **清单之外的**条目 —— 备用钥匙放哪、垃圾袋买哪种、房东电话。这些没有
 *     天然的归属，才需要这张 memo 表
 *
 * 「记一笔」那屏上切到备忘的页签状态在 stores/nav.ts。
 */
import { defineStore } from 'pinia'
import { computed, reactive, ref, watch } from 'vue'

import { ApiError, api, errorText } from 'src/api/client'
import type { Category, Memo } from 'src/api/types'
import { useAuth } from 'src/stores/auth'
import { useMeta } from 'src/stores/meta'
import { holdReload } from 'src/unsaved'

/** 哪一格：固定费的备注 `cat:3`，自己加的 `memo:7:title` / `memo:7:body` */
export type MemoKey = `cat:${number}` | `memo:${number}:title` | `memo:${number}:body`

/**
 * text ＝ 框里的字；base ＝ 开始写的时候这一格存着什么；failed ＝ 存过一次、没存上；
 * sent ＝ 发出去、没等到回话的那几份（可能其实存上了，那就不是别人改的）
 */
interface Draft {
  text: string
  base: string
  failed: boolean
  sent: string[]
}

/** 别人删掉的那一条上我没存上的字。title / body 是照原样另加一条时用的 */
export interface LostMemo {
  name: string
  text: string
  title: string
  body: string
}

export const useMemos = defineStore('memos', () => {
  const items = ref<Memo[]>([])
  const loaded = ref(false)
  /** 在飞的取数、最近一次为什么失败：没取到之前不许说「还没写过备忘」 */
  const pending = ref(0)
  const lastError = ref<string | null>(null)
  /**
   * 防旧响应（和 ledger.refresh 同一个办法）。打开备忘那一下发出去的 GET 还在路上，
   * 这边已经加了一条「房东电话」—— 那发回来的是加之前的列表，照写的话新加的那条
   * 从界面上消失，人会再加一遍。seq 认「我是不是最新那一发」，writes 认「我出发之后本地写过没有」
   */
  let seq = 0
  let writes = 0

  async function load(): Promise<void> {
    const my = ++seq
    pending.value += 1
    try {
      await pull(my)
      if (my === seq) lastError.value = null
    } catch (e) {
      if (my === seq) lastError.value = errorText(e)
      throw e
    } finally {
      pending.value -= 1
    }
  }

  async function pull(my: number): Promise<void> {
    const w = writes
    const got = await api.get<Memo[]>('/api/memos')
    if (my !== seq) return                       // 后面还有更新的一发，交给它
    if (w !== writes) return load()              // 途中本地写过：这份里没有它，再取一次
    replace(got)
    loaded.value = true
  }

  /** 别人删掉的那几条上、我没存上的字。**交还给人**（MainLayout 弹一条不自己消失的），不许一声不响地扔 */
  const lost = ref<LostMemo[]>([])

  /** 换上新取回来的列表。没了的那几条：框没了，打着的字也没处存 */
  function replace(next: Memo[]): void {
    for (const m of items.value) {
      if (next.some((x) => x.id === m.id)) continue
      const title = drafts.get(`memo:${m.id}:title`)
      const body = drafts.get(`memo:${m.id}:body`)
      const typed = [title, body].filter((d) => d && d.text.trim() && d.text !== d.base).map((d) => d!.text)
      drafts.delete(`memo:${m.id}:title`)
      drafts.delete(`memo:${m.id}:body`)
      if (typed.length) {
        lost.value = [...lost.value, {
          name: m.title, text: typed.join('\n'), title: title?.text.trim() || m.title, body: body?.text ?? m.body,
        }]
      }
    }
    items.value = next
  }

  async function create(title: string, body = ''): Promise<Memo> {
    const saved = await api.post<Memo>('/api/memos', { title, body })
    writes += 1
    items.value = [...items.value.filter((m) => m.id !== saved.id), saved]    // 切回前台那次重取可能已经带上它了
    return saved
  }

  async function update(id: number, patch: Partial<Pick<Memo, 'title' | 'body'>> & { was?: string }) {
    const saved = await api.patch<Memo>(`/api/memos/${id}`, patch)
    writes += 1
    // 只取这次改的那一格：名字和内容可以同时在路上，回话晚到的那发带着的另一格还是旧的，整条换上就退回旧字
    const mine = Object.fromEntries(Object.keys(patch).filter((k) => k !== 'was').map((k) => [k, saved[k as 'title' | 'body']]))
    items.value = items.value.map((m) => (m.id === id ? { ...m, ...mine } : m))
    return saved
  }

  async function remove(id: number) {
    await api.del(`/api/memos/${id}`)
    writes += 1
    items.value = items.value.filter((m) => m.id !== id)
    drafts.delete(`memo:${id}:title`)
    drafts.delete(`memo:${id}:body`)
  }

  /**
   * 打了还没存上的字。
   *
   * 框显示的是「有草稿就显示草稿」：列表一重取、随便哪一格存成了，同一屏所有框都会被写回绑定值，
   * 正在打的、没存上还等着重试的字会全被冲掉。存成了、而且这期间没再改过，才把草稿放掉。
   *
   * **放在 store 里，不放在备忘那个组件里**：断网时写完直接切去「支出」，组件卸载，字就没了。
   * 只放内存，杀掉重开就没有了；换人登录就清（下面）
   */
  const drafts = reactive(new Map<MemoKey, Draft>())
  const saving = reactive(new Set<MemoKey>())
  const failed = computed(() => [...drafts.values()].filter((d) => d.failed).length)
  holdReload(() => drafts.size > 0)

  function dropDrafts(): void {
    drafts.clear()
    lost.value = []
  }
  // token 过期重新登录还是本人，字留着；换了个人就不能让他看到上一位打的，更不能拿他的身份存上去
  const auth = useAuth()
  let owner: number | null = null
  watch(
    () => auth.me?.id,
    (id) => {
      if (id === undefined) return
      if (owner !== null && owner !== id) dropDrafts()
      owner = id
    },
    { immediate: true, flush: 'sync' },
  )

  const meta = useMeta()
  /** 这一格现在存着什么。null ＝ 那一条已经被删掉了 */
  function stored(key: MemoKey): string | null {
    const [kind, id, field] = key.split(':')
    if (kind === 'cat') return meta.categoryById[Number(id)]?.note ?? null
    const m = items.value.find((x) => x.id === Number(id))
    return m ? m[field as 'title' | 'body'] : null
  }
  const text = (key: MemoKey): string => drafts.get(key)?.text ?? stored(key) ?? ''

  function type(key: MemoKey, value: string): void {
    const d = drafts.get(key)
    if (d) d.text = value
    else drafts.set(key, { text: value, base: stored(key) ?? '', failed: false, sent: [] })
  }

  /** 写的这会儿别人把这一格改成了什么（没改过、或者改得和我写的一样就是 null） */
  function theirs(key: MemoKey): string | null {
    const d = drafts.get(key)
    const now = stored(key)
    return d && !saving.has(key) && now !== null && now !== d.base && !d.sent.includes(now) && now !== d.text ? now : null
  }

  /** 服务器说这一格现在是 now：屏上那份跟着换 */
  function put(key: MemoKey, now: string): void {
    const [kind, id, field] = key.split(':')
    if (kind === 'cat') {
      meta.patch('categories', { ...meta.categoryById[Number(id)]!, note: now })
      return
    }
    writes += 1
    items.value = items.value.map((m) => (m.id === Number(id) ? { ...m, [field!]: now } : m))
  }

  /** 正在存的时候又来要存的那几格：存完接着看一眼，同一格不许两个请求同时在路上（先后一颠倒，旧字盖新字） */
  const again = new Set<MemoKey>()

  /**
   * 把这一格的草稿存上去。存不上就抛，草稿留着、记成 failed。
   *
   * **带着「我是从哪句改起的」（was）一起发**：这一屏可能是一小时前取的（app 挂在后台）、断网也可能断了半天，
   * 别人这期间改过同一条的话，服务器不收（text_changed），两份都摆出来由人来选（theirs）
   */
  async function save(key: MemoKey): Promise<void> {
    if (saving.has(key)) {
      again.add(key)
      return
    }
    saving.add(key)
    try {
      do {
        again.delete(key)
        await saveOnce(key)
      } while (again.has(key))
    } finally {
      again.delete(key)
      saving.delete(key)
    }
  }

  async function saveOnce(key: MemoKey): Promise<void> {
    const d = drafts.get(key)
    if (!d) return
    const [kind, id, field] = key.split(':')
    const now = stored(key)
    const sent = d.text
    const value = field === 'title' ? sent.trim() : sent
    if (now !== null && d.sent.includes(now)) Object.assign(d, { base: now, sent: [] })    // 上回其实存上了，只是回话没到
    if (now === null || (value === now && !d.sent.length)) {
      drafts.delete(key)
      return
    }
    if (now !== d.base) {
      d.failed = true
      return
    }
    const before = d.sent
    d.sent = [...before, value]
    try {
      if (kind === 'cat') {
        meta.patch('categories', await api.patch<Category>(`/api/categories/${id}`, { note: value, was: d.base }))
      } else await update(Number(id), { [field!]: value, was: d.base })
    } catch (e) {
      const code = e instanceof ApiError ? e.code : ''
      if (code === 'text_changed') {
        const theirs = String((e as ApiError).detail.now)
        d.sent = []
        put(key, theirs)
        if (!before.includes(theirs)) {
          d.failed = true
          return
        }
        d.base = theirs                            // 那是我自己前几回存的，不是别人改的
        return saveOnce(key)
      }
      if (code === 'not_found' && kind === 'memo') {
        writes += 1
        replace(items.value.filter((m) => m.id !== Number(id)))
        return
      }
      d.failed = true
      throw e
    }
    if (drafts.get(key) !== d) return              // 路上换人了、那条删了
    if (d.text === sent) drafts.delete(key)
    else Object.assign(d, { base: stored(key) ?? '', failed: false, sent: [] })      // 途中接着打了字：下次失焦再存
  }

  /** 把没存上的补存一遍（网回来了、切回备忘）。再失败就还留着，标题条上说着呢，不另弹 */
  async function retry(): Promise<void> {
    for (const [key, d] of [...drafts]) {
      // 名字清空了的不替人存：他可能正删了要重打
      if (!d.failed || (key.endsWith(':title') && !d.text.trim())) continue
      try {
        await save(key)
      } catch {
        /* 还是不行 */
      }
    }
  }

  /** 切回前台：屏上那份可能是几小时前的，先换成新的，没存上的再补 */
  async function sync(): Promise<void> {
    if (loaded.value) await load().catch(() => {})
    await retry()
  }

  /** 两份里选一份：用我写的 ＝ 知道别人改过了，照样存；不然就放掉我这份 */
  async function settle(key: MemoKey, mine: boolean): Promise<void> {
    const d = drafts.get(key)
    if (!d) return
    if (!mine) {
      drafts.delete(key)
      return
    }
    Object.assign(d, { base: stored(key) ?? '', sent: [] })
    await save(key)
  }

  return {
    items, loaded, pending, lastError, load, create, update, remove,
    drafts, saving, failed, text, type, theirs, save, retry, sync, settle, dropDrafts, lost,
  }
})
