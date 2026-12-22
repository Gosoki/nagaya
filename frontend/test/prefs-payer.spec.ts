/**
 * 「我记账时默认谁付」和颜色两项对表的规矩不一样：
 * 颜色原来只存在本机，服务器没有就把本机的传上去；默认付款人从一开始就在服务器上，
 * 那边没有 ＝ 在别的设备上清掉了 —— 照颜色那样传，清掉的又活过来，之后每笔都记成别人付的。
 */
import { beforeEach, expect, it, vi } from 'vitest'

const server: { prefs: Record<string, string>; sent: Record<string, string>[]; fail: boolean } = { prefs: {}, sent: [], fail: false }
vi.mock('src/api/client', () => ({
  api: {
    get: async () => ({ ...server.prefs }),
    patch: async (_: string, body: Record<string, string>) => {
      if (server.fail) throw new Error('断网')
      server.sent.push(body)
    },
  },
}))
vi.mock('src/colorScheme', () => ({ schemePref: { value: 'dark' } }))

const { defaultPayer, setPref, syncPrefs } = await import('../src/prefs')

beforeEach(() => {
  Object.assign(server, { prefs: {}, sent: [], fail: false })
  defaultPayer.value = null
})

it('别的设备清掉了：本机跟着清，不把旧的传回去', async () => {
  defaultPayer.value = 3
  await syncPrefs(true)
  expect(defaultPayer.value).toBeNull()
  expect(server.sent.every((b) => !('default_payer' in b))).toBe(true)
  // 对照：颜色那项还是要传的（本机挑过深色、服务器没有）
  expect(server.sent).toContainEqual({ scheme: 'dark' })
})

it('服务器上有就用服务器的；选「自己」发空串', async () => {
  server.prefs = { scheme: 'dark', default_payer: '2' }
  await syncPrefs(true)
  expect(defaultPayer.value).toBe(2)
  await setPref('default_payer', '')
  expect(defaultPayer.value).toBeNull()
  expect(server.sent).toEqual([{ default_payer: '' }])
})

it('存不上就换回服务器认过的那个人', async () => {
  server.prefs = { default_payer: '2' }
  await syncPrefs(true)
  server.fail = true
  await expect(setPref('default_payer', '3')).rejects.toThrow()
  expect(defaultPayer.value).toBe(2)
})
