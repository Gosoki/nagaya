/**
 * 文字色必须看得清。
 *
 * 这个 App 的内容 100% 是数字，「看不清」直接等于「读错钱」。改之前全站的
 * 次要灰字走的是 Quasar 的 text-grey-6（#9e9e9e），在白底上只有 2.85:1 ——
 * 而它印的恰恰是账单上「谁垫了多少、上期结转多少」那几行：白天在户外
 * 或者屏幕自动调暗时，只剩加粗的黑色总额看得清。
 *
 * 这条用例直接从 tokens.css 里把值读出来算，改坏了当场红。
 * WCAG AA：正文 4.5:1，18px 以上的大字 3:1。
 */
import { readFileSync } from 'node:fs'

import { describe, expect, it } from 'vitest'

const css = readFileSync(new URL('../src/css/tokens.css', import.meta.url), 'utf8')

function token(name: string): string {
  const m = css.match(new RegExp(`--nagaya-${name}:\\s*([^;]+);`))
  expect(m, `tokens.css 里没有 --nagaya-${name}`).not.toBeNull()
  return m![1]!.trim()
}

/** 相对亮度（WCAG 定义） */
function luminance(hex: string): number {
  const h = hex.replace('#', '')
  const full = h.length === 3 ? h.split('').map((c) => c + c).join('') : h
  const ch = [0, 2, 4].map((i) => parseInt(full.slice(i, i + 2), 16) / 255)
  const lin = (c: number) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)
  return 0.2126 * lin(ch[0]!) + 0.7152 * lin(ch[1]!) + 0.0722 * lin(ch[2]!)
}

const ratio = (a: string, b: string) => {
  const [x, y] = [luminance(a), luminance(b)].sort((m, n) => n - m)
  return (x! + 0.05) / (y! + 0.05)
}

describe('文字对比度', () => {
  const white = '#ffffff'

  it.each([
    ['ink', 4.5],
    ['ink-2', 4.5],
    ['ink-3', 4.5],
    // accent 现在是主题色（每个人自己挑），逐档在 theme-colors.spec.ts 里算
    ['pos', 4.5],
    ['neg', 4.5],
    ['warn', 4.5],
  ])('白底上的 --nagaya-%s 至少 %s:1', (name, min) => {
    const got = ratio(token(name as string), white)
    expect(Math.round(got * 100) / 100, `${name} 只有 ${got.toFixed(2)}:1`).toBeGreaterThanOrEqual(
      min as number,
    )
  })

  it('绿色提示条（type: positive）：白字压得住', () => {
    expect(ratio(token('pos-fill'), token('on-fill'))).toBeGreaterThanOrEqual(4.5)
  })

  it('中性提示条（type: info）：白字压得住', () => {
    const sass = readFileSync(new URL('../src/quasar-variables.sass', import.meta.url), 'utf8')
    const info = sass.match(/^\$info\s*:\s*(#[0-9a-f]{6})/m)
    expect(info, 'quasar-variables.sass 里没有 $info —— Quasar 默认的亮青色只有 1.9:1').not.toBeNull()
    expect(ratio(info![1]!, token('on-fill'))).toBeGreaterThanOrEqual(4.5)
  })

  it('橙色提示条（type: warning）上的按钮：用 dark，不用 warning 自己（同色压同色）、也不用白', () => {
    const sass = readFileSync(new URL('../src/quasar-variables.sass', import.meta.url), 'utf8')
    const warning = sass.match(/^\$warning\s*:\s*(#[0-9a-f]{6})/m)![1]!
    // Quasar 的 $dark，没改过
    expect(ratio('#1d1d1d', warning)).toBeGreaterThanOrEqual(4.5)
    expect(ratio(white, warning)).toBeLessThan(4.5)
    const seen: string[] = []
    for (const f of ['components/MonthlyFixed.vue', 'components/settings/MembersCard.vue', 'components/settings/ProfileCard.vue', 'router/index.ts']) {
      const src = readFileSync(new URL(`../src/${f}`, import.meta.url), 'utf8')
      // 分几行写的那种（带按钮的都是）：从 type 到这条提示收尾
      for (const m of src.matchAll(/\(\{\n *type: 'warning',[\s\S]*?\n *\}\)/g)) {
        seen.push(...[...m[0].matchAll(/color: '([\w-]+)'/g)].map((c) => `${f} ${c[1]}`))
      }
    }
    expect(seen.length, '一颗按钮都没找着：正则对不上了').toBeGreaterThanOrEqual(5)
    expect(seen.filter((c) => !c.endsWith(' dark'))).toEqual([])
  })

  it('占位符那一档可以低，但不许低到看不见（≥ 2:1）', () => {
    expect(ratio(token('ink-4'), white)).toBeGreaterThanOrEqual(2)
  })

  it('Quasar 的灰阶工具类被接管了 —— 它自己那几个值都不够 4.5:1', () => {
    for (const cls of ['text-grey-5', 'text-grey-6', 'text-grey-7']) {
      expect(css, `${cls} 没有被接管`).toContain(`.${cls} {`)
    }
    // 接管前后的差距：Quasar 的 $grey-6 是 #9e9e9e
    expect(ratio('#9e9e9e', white)).toBeLessThan(4.5)
    expect(ratio(token('ink-3'), white)).toBeGreaterThanOrEqual(4.5)
  })
})

/**
 * 深色那一套（html.dark 里那一块）。基准是深色的**卡片底**：数字都印在卡片上。
 * 深色下最容易出事的是「浅色值原样留着」—— 藏青的字印在近黑的底上只有 2:1。
 */
describe('深色模式的文字对比度', () => {
  const block = css.match(/html\.dark\s*\{([\s\S]*?)\n\}/)
  it('tokens.css 里有 html.dark 那一块', () => {
    expect(block, '没找到 html.dark { … }').not.toBeNull()
  })
  const dark = (name: string): string => {
    const m = block![1]!.match(new RegExp(`--nagaya-${name}:\\s*([^;]+);`))
    expect(m, `html.dark 里没有 --nagaya-${name}`).not.toBeNull()
    return m![1]!.trim()
  }

  it.each([
    ['ink', 4.5],
    ['ink-2', 4.5],
    ['ink-3', 4.5],
    ['pos', 4.5],
    ['neg', 4.5],
    ['warn', 4.5],
    ['kind-expense', 4.5],
    ['kind-income', 4.5],
    ['kind-settlement', 4.5],
  ])('深色卡片底上的 --nagaya-%s 至少 %s:1', (name, min) => {
    const got = ratio(dark(name as string), dark('surface'))
    expect(Math.round(got * 100) / 100, `${name} 只有 ${got.toFixed(2)}:1`).toBeGreaterThanOrEqual(
      min as number,
    )
  })

  it('分段控件：选中那块比槽亮得出来，字压得住', () => {
    // 槽是 fill-2（半透明白）叠在顶栏上，先混成实色再比。原来选中块比槽还暗，看着像没选中
    const alpha = Number(dark('fill-2').match(/([\d.]+)\)$/)![1])
    const bar = [1, 3, 5].map((i) => parseInt(dark('bar').slice(i, i + 2), 16))
    const slot = '#' + bar.map((c) => Math.round(c + alpha * (255 - c)).toString(16).padStart(2, '0')).join('')
    expect(luminance(dark('seg-thumb'))).toBeGreaterThan(luminance(slot))
    expect(ratio(dark('seg-thumb'), slot)).toBeGreaterThanOrEqual(1.8)
    expect(ratio(dark('ink'), dark('seg-thumb'))).toBeGreaterThanOrEqual(4.5)
  })

  it('占位符那一档可以低，但不许低到看不见（≥ 2:1）', () => {
    expect(ratio(dark('ink-4'), dark('surface'))).toBeGreaterThanOrEqual(2)
  })
})
