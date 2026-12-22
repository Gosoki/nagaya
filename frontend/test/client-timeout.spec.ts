/** 写请求的超时、身子没到的响应：都得报 network，好走「转成草稿」那条路（api/client.ts） */
import { afterEach, expect, it, vi } from 'vitest'

import { api } from '../src/api/client'

afterEach(() => vi.unstubAllGlobals())

/** 发出去就没有回音，直到被掐断 */
const hang = vi.fn((_: string, init: RequestInit) =>
  new Promise((_resolve, reject) => init.signal?.addEventListener('abort', () => reject(init.signal!.reason))))

it('给了 timeoutMs 的 POST 到点报 network；不给就没有超时', async () => {
  vi.stubGlobal('fetch', hang)
  await expect(api.post('/api/entries', {}, { timeoutMs: 20 })).rejects.toMatchObject({ code: 'network' })
  void api.post('/api/entries', {}).catch(() => {})
  void api.patch('/api/entries/1', {}).catch(() => {})
  expect(hang.mock.calls.slice(-2).map(([, init]) => init.signal)).toEqual([undefined, undefined])
})

it('头到了、读身子时断了：network，不是把 null 当成功交出去', async () => {
  const body = new ReadableStream({ start: (c) => c.error(new TypeError('network lost')) })
  vi.stubGlobal('fetch', async () => new Response(body, { status: 201 }))
  await expect(api.post('/api/entries', {})).rejects.toMatchObject({ code: 'network' })
})

it('反代的 HTML 报错页（不是 JSON）：照旧按状态码报，不算断网', async () => {
  vi.stubGlobal('fetch', async () => new Response('<h1>502</h1>', { status: 502, statusText: 'Bad Gateway' }))
  await expect(api.post('/api/entries', {})).rejects.toMatchObject({ code: 'unknown', status: 502 })
})
