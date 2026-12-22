import { Notify } from 'quasar'
import { createRouter, createWebHistory } from 'vue-router'

import { getToken, pendingWrites, setUnauthorizedHandler } from 'src/api/client'
import { i18n } from 'src/i18n'
import { useLedger } from 'src/stores/ledger'
import { pendingUi } from 'src/unsaved'
import { applyUpdateIfReady, entryChanged } from 'src/update'

export const router = createRouter({
  history: createWebHistory(),
  // 前进后退回到原来那一行，点进新的一页从顶上看起。不写的话浏览器留着上一页的位置：
  // 流水翻到一半点账单，落在账单的中段
  scrollBehavior: (_to, _from, saved) => saved ?? { top: 0 },
  routes: [
    { path: '/login', name: 'login', component: () => import('src/pages/LoginPage.vue') },
    {
      path: '/',
      component: () => import('src/layouts/MainLayout.vue'),
      children: [
        // D16：PWA 打开的默认页就是「记一笔」，启动即光标就位
        { path: '', name: 'add', component: () => import('src/pages/AddEntryPage.vue') },
        { path: 'entries', name: 'entries', component: () => import('src/pages/EntriesPage.vue') },
        { path: 'settings', name: 'settings', component: () => import('src/pages/SettingsPage.vue') },
        // 改一笔账 —— 跟「记一笔」同一屏，只是带着 id 进去。
        // 已出账的也能改：钱是全局累计的，差额自己进下一张的「上期结转」
        { path: 'entry/:id', name: 'entry-edit', component: () => import('src/pages/AddEntryPage.vue') },
        // 固定费独立一屏：账单来了随时填，不用等到出账单
        { path: 'monthly/:statementId?', name: 'monthly', component: () => import('src/pages/MonthlyPage.vue') },
        // 账单就是第二个 Tab。它已经包含了每人的应担/已垫付/应收应付和转账方案，
        // 原来的「余额」页是它的子集，留着只会让人问「这两个有什么区别」
        // 账单两页（未出账/已出账）**共用这一个地址**，点页签只换状态不换 URL。
        // :statementId 只是个入口：从账目或固定费屏点进某一张时带着它进来，
        // 页面收下之后会把地址 replace 回 /bill
        { path: 'bill/:statementId?', name: 'bill', component: () => import('src/pages/BillPage.vue') },
      ],
    },
    // 对不上的地址（手打错了、早就撤掉的旧页面）回首页。后端对所有不带后缀的路径都回 index.html，
    // 不兜的话这里什么都不渲染 —— 主屏模式下没有地址栏，整页空白、连底栏都没有，只能杀掉重开
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

router.beforeEach((to) => {
  // 没登录就去登录页，**记着本来要去哪**：群里贴的账单链接点开是登录页，
  // 登录完应该回到那张账单，而不是落在记一笔
  if (to.name !== 'login' && !getToken()) {
    return to.fullPath === '/' ? { name: 'login' } : { name: 'login', query: { next: to.fullPath } }
  }
  if (to.name === 'login' && getToken()) return { name: 'add' }
  return true
})

setUnauthorizedHandler(() => {
  // 已经在登录页（输错密码也是 401）就别再跳：跳一次会把 ?next= 冲掉，
  // 群里贴的账单链接点开、输错一次密码，登录完就回不到那张账单了
  const here = router.currentRoute.value
  if (here.name === 'login') return
  // **记着本来在哪**（和上面守卫同一个做法）：token 过期、改密码被踢下线，这条路常走 ——
  // 人多半正点开群里那张账单，登录完却落在记一笔，那张单子就找不回来了
  void router.push(here.fullPath === '/' ? { name: 'login' } : { name: 'login', query: { next: here.fullPath } })
})

/**
 * 页面是懒加载的：新版发布后，还开着的旧页面点 Tab 会去取一个已经被删掉的 chunk，
 * 动态 import 抛错、导航被 reject —— 界面上就是**点了没反应**，没有任何提示。
 *
 * 这时唯一正确的动作是重新加载：index.html 是 no-cache 的，刷一下就拿到新版。
 * 加个标记防止「刷了还是失败」时无限循环。
 */
const RELOADED = 'nagaya.reloadedForChunk'
// 「Unable to preload CSS」是 Vite 先等页面的 CSS 那一步失败时抛的 —— 每个页面都带 CSS，
// 第一下失败的总是它。原来认不出，于是发版后第一次点页签照样没反应
const CHUNK_FAILED = /dynamically imported module|Importing a module script failed|Failed to fetch|Unable to preload CSS/i
/**
 * 整页重载之前最多等写请求落地、等固定费面板存完（或等人答完它的询问框）多久。
 * 写请求没有超时（client.ts：超时了它可能已经落库），卡住的那一个不能把整页导航永远挂着；
 * 存失败、还 dirty 的那几行要人自己处理，也等不来 —— 等不到就不刷，说一句，下一次点页签再试
 */
const WRITE_WAIT_MS = 10_000

/** 等在路上的都落地。到点还没有就说一句，返回 false */
async function settled(): Promise<boolean> {
  const deadline = Date.now() + WRITE_WAIT_MS
  while (pendingWrites() + pendingUi() > 0) {
    if (Date.now() > deadline) {
      Notify.create({ type: 'warning', message: i18n.global.t('common.waitingWrite') })
      return false
    }
    await new Promise((r) => setTimeout(r, 100))
  }
  return true
}

/** 各页文件的地址。入口脚本里写着所有分包的名字，从那儿抠 */
async function pageFiles(): Promise<URL[]> {
  const entry = document.querySelector<HTMLScriptElement>('script[type="module"][src]')!.src
  const names = (await (await fetch(entry)).text()).match(/[\w-]+\.(?:js|css)/g) ?? []
  return [...new Set(names)].map((n) => new URL(n, entry))
}

/** 已经取进缓存的那几个。断网回来、点「重试」都会再调一次 warmPages，别从头再取 */
const warmed = new Set<string>()

/**
 * 趁有网把各页的文件先取进 HTTP 缓存（带哈希的 assets 是一年不变的缓存，见后端 spa.py），
 * 断网时点没打开过的页也打得开。
 *
 * **只 fetch，不 import()。** 浏览器会记住一次失败的动态 import，之后怎么点都直接失败，只有整页重开才好 ——
 * 拿它来预取的话，预取那一下正好断网，人碰都没碰过的那一页就坏了。fetch 失败什么都不留下，
 * 点到时照常再取；取不到就停，下次再接着取
 */
export async function warmPages(): Promise<void> {
  try {
    for (const url of await pageFiles()) {
      if (warmed.has(url.href)) continue
      const r = await fetch(url)
      await r.text()          // 读完才算进了缓存
      if (r.ok) warmed.add(url.href)
    }
  } catch {
    /* 断网了 */
  }
}

/**
 * 整页重开之前，**先把各页的文件绕过缓存重取一遍**。
 *
 * WebKit 把取失败的那个文件也记在缓存里，刷新、换地址都还是拿到那次失败 —— 直接重开的话，
 * 这回连底栏都没有，整个 app 一片白。用 fetch 重取一次才顶得掉。是哪个文件坏的它不说
 * （报错里没有地址），一共几百 KB，全取一遍。
 * 取不到＝又断网了，那就别重开：刷出来是浏览器的断网页
 */
async function reopen(path: string): Promise<void> {
  try {
    await Promise.all((await pageFiles()).map((url) => fetch(url, { cache: 'reload' })))
  } catch {
    Notify.create({ type: 'negative', message: i18n.global.t('errors.network') })
    return
  }
  location.replace(path)
}

/** 这一页打不开，要整页重开才行：说清楚，由人来点 */
function offerReopen(path: string): void {
  Notify.create({
    type: 'warning',
    timeout: 10_000,
    multiLine: true,
    message: i18n.global.t('common.pageFailed'),
    actions: [
      {
        label: i18n.global.t('common.reopen'),
        color: 'dark',
        handler: () => void settled().then((ok) => (ok ? reopen(path) : undefined)),
      },
    ],
  })
}

router.onError((err, to) => {
  if (!CHUNK_FAILED.test(String(err))) return
  void (async () => {
    // **断网和「版本旧了」报的是同一句错**，先问服务器一声：
    //   取不到 → 断网。别刷新：局域网 http 下没有 SW 兜底，刷出来就是浏览器的断网页，
    //            屏幕上没存的输入全丢，「断了网照样能存草稿」那条路也就断了。说一句就好
    //   入口没变 → 断网时点过这一页（浏览器记住了那次失败，网回来再点也直接失败，只有整页
    //            重开才好）。**不替人刷**：当前页没卸载，记到一半的那笔还在屏幕上，一刷就没了
    //   入口变了 → 这一页真是旧版，旧 chunk 已经没了，刷
    const changed = await entryChanged()
    if (changed === null) {
      Notify.create({ type: 'negative', message: i18n.global.t('errors.network') })
      return
    }
    if (!changed) return offerReopen(to.fullPath)
    // **先等还在路上的写请求落地。** 导航失败时当前页不会卸载：刚点了「记入账」紧接着点底栏，
    // POST 还在路上就整页重载，账多半已经记上了（后端不因断开而回滚），可「已记下 · 撤销」
    // 那条提示跟着丢了 —— 人以为没记上再记一遍，就是两笔。
    // **也等固定费面板**（src/unsaved）：失焦存一行撞上 409，写请求落地了、询问框才弹出来，
    // 只等写请求的话正好在框底下整页重载，框和填的数一起没了，整页卸载也不跑「这几项没存上」。
    // 还挂着没存上的行就一直不刷，到点说一句。
    // 人已经要离开这一页了，多等这几百毫秒不打断什么（和 update.ts 换新版那条是同一个规矩）
    if (!(await settled())) return
    try {
      // 已经刷过一次还不行，别再自动刷
      if (sessionStorage.getItem(RELOADED)) return offerReopen(to.fullPath)
      sessionStorage.setItem(RELOADED, '1')
    } catch {
      // 存不了就没法防「刷了还是失败」的死循环 —— 那就干脆不自动刷
      return offerReopen(to.fullPath)
    }
    // 按**点的那一页**整页打开，不是 reload 当前地址：点了「账单」却落回记一笔，
    // 人得再点一次（applyUpdateIfReady 也是这么换的）
    location.replace(to.fullPath)
  })()
})
/** 流水的搜索词跟着去得了的那几页：点进一笔（或固定费那屏）看看再返回，还是刚才搜的那几笔 */
const KEEPS_SEARCH = ['entries', 'entry-edit', 'monthly']

router.afterEach((to, _from, failure) => {
  // 没走成（「改动还没保存」选了「继续改」）：人还在原来那页。往下走的话，
  // 有新版等着时会照着没去成的地址整页打开，刚说要继续改的就没了
  if (failure) return
  // 去了别处、退出登录：再进流水该是全的，换个人登录更不该看到上一位搜的
  if (!KEEPS_SEARCH.includes(String(to.name))) useLedger().search = ''
  try {
    sessionStorage.removeItem(RELOADED)             // 成功导航过就把标记清掉
  } catch {
    /* ignore */
  }
  // 有新版等着就趁这次切页换上（切页本来就丢当前页的状态，不额外丢东西）
  applyUpdateIfReady(to.fullPath)
})
