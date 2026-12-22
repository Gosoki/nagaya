/**
 * 登录证快到期时自己换一张：一张管 90 天，原来满 90 天全员被踢，天天在用的人也不例外。
 * 要紧的是「换」不能反过来害人：路上退出登录了，回来的新证不许把人又登回去。
 */
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, expect, it, vi } from 'vitest'

import { getToken, setToken } from '../src/api/client'
import { needsRenew, useAuth } from '../src/stores/auth'

const DAY = 86_400_000
/** 真 token 的样子：base64url、不补等号，中间那段带着后端写的几个字段 */
const jwt = (daysLeft: number) => {
  const body = { sub: '1', pw: '~~??>>', exp: Math.floor((Date.now() + daysLeft * DAY) / 1000) }
  return `h.${Buffer.from(JSON.stringify(body)).toString('base64url')}.s`
}
const me = { id: 1, name: 'go', display_name: 'Go', lang: 'zh' }
const calls: string[] = []
let renew: () => Promise<Response>

beforeEach(() => {
  setActivePinia(createPinia())
  calls.length = 0
  renew = async () => Response.json({ token: 'fresh' })
  vi.stubGlobal('document', { documentElement: {} })
  vi.stubGlobal('fetch', (path: string) => {
    calls.push(path)
    return path.endsWith('/renew') ? renew() : Promise.resolve(Response.json(me))
  })
})

it('剩 60 天以上不换，不足就换，认不出的不碰', () => {
  expect(needsRenew(jwt(61))).toBe(false)
  expect(needsRenew(jwt(59))).toBe(true)
  expect(needsRenew('不是 token')).toBe(false)
})

it('开 app 时换上新的；还早的那张不去打扰服务器', async () => {
  setToken(jwt(80))
  await useAuth().restore()
  expect(calls).not.toContain('/api/auth/renew')

  setToken(jwt(10))
  await useAuth().restore()
  await vi.waitFor(() => expect(getToken()).toBe('fresh'))
})

it('换的路上退出登录了：新证丢掉，不把人又登回去', async () => {
  let answer!: (r: Response) => void
  renew = () => new Promise((r) => (answer = r))
  setToken(jwt(10))
  const auth = useAuth()
  await auth.restore()
  auth.logout()
  answer(Response.json({ token: 'fresh' }))
  await new Promise((r) => setTimeout(r, 10))
  expect(getToken()).toBeNull()
})
