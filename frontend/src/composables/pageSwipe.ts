/**
 * 左右滑，在底栏那四格之间切。
 *
 * **松手才算，不用 Quasar 的 v-touch-swipe**：它手指动 6px 就触发，往下翻页时起手歪一点
 * 整页就被切走了；第一下动得小又会直接放弃，慢慢划的反而没反应。
 * 首尾相接（用户定）：「设置」再往左划回到「记一笔」，一直划得下去。
 */
export const SECTIONS = ['add', 'bill', 'entries', 'settings'] as const
type Section = (typeof SECTIONS)[number]

/** 横着走够这么远才算 */
const MIN_X = 60
/** 横的至少是竖的几倍：斜着划多半是在翻页 */
const SLOPE = 2
/** 按住半天再挪开的不算「划」 */
const MAX_MS = 800
/** 从屏幕左边缘起手的右滑是 iPhone 的「返回」，系统自己会接。这边再切一次就走了两步 */
const EDGE_PX = 24

/** 这一划到哪一格。不是横划、不在四格里，就是 null */
export function sectionAfter(from: string, g: { startX: number; dx: number; dy: number; ms: number }): Section | null {
  if (Math.abs(g.dx) < MIN_X || Math.abs(g.dx) < Math.abs(g.dy) * SLOPE || g.ms > MAX_MS) return null
  if (g.dx > 0 && g.startX <= EDGE_PX) return null
  const i = SECTIONS.indexOf(from as Section)
  // 改一笔账、固定费那屏不在四格里：手一滑就走的话，填到一半的就悬了
  return i < 0 ? null : SECTIONS[(i + (g.dx < 0 ? 1 : -1) + SECTIONS.length) % SECTIONS.length]!
}

/** 手指落在自己就能左右滑的东西上（流水的筛选条、比例轮子），或者正在打字的那个框里（挪光标）：那一划是给它的 */
function takesOwnSwipe(target: EventTarget | null, root: EventTarget | null): boolean {
  const el = target as HTMLElement | null
  if (el && el === document.activeElement && /^(INPUT|TEXTAREA)$/.test(el.tagName)) return true
  if (el?.closest('.wheel')) return true          // 没点亮时它滚不动，可人划它是想拨比例
  for (let p = el; p && p !== root; p = p.parentElement) {
    if (p.scrollWidth > p.clientWidth && /auto|scroll/.test(getComputedStyle(p).overflowX)) return true
  }
  return false
}

export function usePageSwipe(current: () => string, go: (name: Section) => void) {
  let from: { x: number; y: number; at: number } | null = null
  const drop = () => { from = null }
  return {
    drop,
    start(e: TouchEvent) {
      const p = e.touches[0]
      const ok = p && e.touches.length === 1                              // 两根手指是在放大
        && (window.visualViewport?.scale ?? 1) < 1.05                     // 放大着：一根手指是在挪画面
        && !takesOwnSwipe(e.target, e.currentTarget)
        // 打了字、要点按钮才存的那几格（加人、改密码、加一项）：离开就没了，手一滑不能算「要走」
        && !document.querySelector('[data-typed]')
      from = ok ? { x: p.clientX, y: p.clientY, at: e.timeStamp } : null
    },
    end(e: TouchEvent) {
      const p = e.changedTouches[0]
      if (!from || !p) return
      const to = sectionAfter(current(), { startX: from.x, dx: p.clientX - from.x, dy: p.clientY - from.y, ms: e.timeStamp - from.at })
      from = null
      if (to) go(to)
    },
  }
}
