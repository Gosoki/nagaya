/**
 * meta.load 防重画：「没变就不换数组」要和**屏上那份**比，不和上次拉到的比。
 *
 * 各处保存设置后只就地换了本地数组（SettingsPanel、ProfileCard、MemoPanel……），没动「上次拉到的」。
 * 本机把 simplify_debts 从 true 改成 false，室友又改回 true：再 load 时服务器那份和上次拉到的
 * 一字不差，原来直接 return —— 本机一直显示自己改过的 false，要整页刷新才对。
 */
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, expect, it, vi } from 'vitest'

import { useMeta } from '../src/stores/meta'

let server: { simplify: boolean } = { simplify: true }
const member = { id: 1, name: 'go', display_name: 'Go', color: '#000', display_order: 1, joined_on: '2026-01-01', left_on: null, is_active: true }

vi.mock('src/api/client', () => ({
  api: {
    get: (url: string) => {
      if (url.startsWith('/api/members')) return Promise.resolve([{ ...member }])
      if (url.startsWith('/api/categories')) return Promise.resolve([])
      return Promise.resolve([{ key: 'simplify_debts', value: server.simplify }])
    },
  },
}))
vi.mock('src/stores/auth', () => ({ useAuth: () => ({ me: { id: 1 } }) }))

const cached = () => JSON.parse(localStorage.getItem('nagaya.meta')!).s[0].value as boolean

beforeEach(() => {
  setActivePinia(createPinia())
  localStorage.removeItem('nagaya.meta')
  server = { simplify: true }
})

it('本机改过、别人又改回原值：再 load 回到服务器那份，缓存也跟上', async () => {
  const meta = useMeta()
  await meta.load()
  // SettingsPanel.save 的写法：存成功后就地换那一行
  meta.patch('settings', { ...meta.settings[0]!, value: false })
  server = { simplify: true }   // 室友改回原值
  await meta.load()
  expect(meta.setting('simplify_debts', null)).toBe(true)
  expect(cached()).toBe(true)
})

it('什么都没变：不换数组（不触发整页重画）', async () => {
  const meta = useMeta()
  await meta.load()
  const { settings, members, categories } = meta
  await meta.load()
  expect(meta.settings).toBe(settings)
  expect(meta.members).toBe(members)
  expect(meta.categories).toBe(categories)
})

it('本机自己存成功（服务器也已是新值）：不换数组，缓存更新成新值', async () => {
  const meta = useMeta()
  await meta.load()
  meta.patch('settings', { ...meta.settings[0]!, value: false })
  server = { simplify: false }
  const settings = meta.settings
  await meta.load()
  expect(meta.settings).toBe(settings)
  expect(cached()).toBe(false)
})

it('load 还在路上时就地改了设置：旧响应回来不盖，重取一次拿到新值', async () => {
  const meta = useMeta()
  await meta.load()
  const slow = meta.load()                                      // 这一发读到的还是 true
  meta.patch('settings', { ...meta.settings[0]!, value: false })
  server = { simplify: false }
  await slow
  expect(meta.setting('simplify_debts', null)).toBe(false)
  expect(cached()).toBe(false)
})
