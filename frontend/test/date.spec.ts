/**
 * 业务日期按日本时间算。
 *
 * 原来前端用 `new Date().toISOString().slice(0, 10)` —— 那是 UTC。
 * JST 比 UTC 早 9 小时，所以**日本时间 0 点到 9 点之间 UTC 还停在前一天**，
 * 这段时间记的账全会落到昨天。而半夜记账正是高频场景（聚餐散场）。
 *
 * 真踩过：0 点过几分跑 E2E，新记那笔的日期是昨天，于是按「日期倒序」排
 * 排到了当天出账那一批后面，测试红在一个跟日期毫无关系的断言上。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'

import { dayLabel, jstDateOf, monthLabel, shortDate, todayJst } from '../src/date'

afterEach(() => vi.useRealTimers())

describe('业务日期按日本时间算', () => {
  it('日本时间刚过零点：UTC 还在前一天，取的必须是日本那天', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-09-21T15:10:00Z')) // JST 2026-09-22 00:10
    expect(new Date().toISOString().slice(0, 10), '前提：UTC 确实还在前一天').toBe('2026-09-21')
    expect(todayJst()).toBe('2026-09-22')
  })

  it('日本时间白天，两者本来就一致', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-09-22T09:00:00Z')) // JST 18:00
    expect(todayJst()).toBe('2026-09-22')
  })

  it('后端的 UTC 时间戳也要按日本时间归日', () => {
    // 日本时间 2026-09-22 00:30 出的账，后端存的是 naive UTC 2026-09-21T15:30
    expect(jstDateOf('2026-09-21T15:30:00')).toBe('2026-09-22')
    expect('2026-09-21T15:30:00'.slice(0, 10), '前提：截字符串确实会退到前一天').toBe('2026-09-21')
    // 白天出的账两者一致
    expect(jstDateOf('2026-08-30T03:00:00')).toBe('2026-08-30')
    // 已经带 Z 的也不能被重复加
    expect(jstDateOf('2026-09-21T15:30:00Z')).toBe('2026-09-22')
  })

  it('跨年那一夜也不许错', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-12-31T15:00:00Z')) // JST 2027-01-01 00:00
    expect(todayJst()).toBe('2027-01-01')
  })
})

describe('屏幕上的三种日期写法', () => {
  const today = '2026-12-23'
  it('今天、昨天念出来，别的带星期', () => {
    expect(dayLabel('2026-12-23', 'zh', today)).toBe('今天')
    expect(dayLabel('2026-12-22', 'zh', today)).toBe('昨天')
    expect(dayLabel('2026-12-20', 'zh', today)).toBe('12月20日 周日')
    expect(dayLabel('2026-12-23', 'ja', today)).toBe('今日')
    expect(dayLabel('2026-12-22', 'ja', today)).toBe('昨日')
    expect(dayLabel('2026-12-20', 'ja', today)).toBe('12月20日(日)')
  })
  it('跨年：元旦那天，除夕还是「昨天」；再早的带年份', () => {
    expect(dayLabel('2026-12-31', 'zh', '2027-01-01')).toBe('昨天')
    expect(dayLabel('2026-12-30', 'zh', '2027-01-01')).toBe('2026年12月30日 周三')
    expect(shortDate('2026-12-30', '2027-01-01')).toBe('2026/12/30')
    expect(shortDate('2026-12-03', today)).toBe('12/03')
    expect(monthLabel('2026-11')).toBe('2026年11月')
  })
  it('日期记到了明天（时钟不准的手机）：照样写日子，不说成今天', () => {
    expect(dayLabel('2026-12-24', 'zh', today)).toBe('12月24日 周四')
  })
})
