/**
 * 个人偏好（深浅色、主题色、我记账时默认谁付）**跟着账号走**：换台手机登录，还是自己挑的那一套。
 *
 * 服务器上那份是准的（member_pref 表）。本机 localStorage 那份（颜色两项在 src/colorScheme.ts、
 * src/themeColor.ts，默认付款人在下面）只是缓存 —— 首帧要靠它在 JS 起来之前就上色
 * （index.html 那段小脚本），断网冷启动也靠它。
 *
 * 什么时候对表：
 *   * 登录那一下：整套换成这个人的。服务器上没有的项退回默认 ——
 *     这台设备上现有的可能是上一位留下的；
 *   * 冷启动、切回前台：服务器上有的就用服务器的（别的设备上改过）。
 *     颜色两项服务器上**还没有**、本机却挑过的，传上去 —— 它们原来只存在本机，
 *     升级后第一次对表别把人挑好的颜色冲掉。默认付款人不这么办：它从一开始就在服务器上，
 *     那边没有就是别的设备清掉了，传上去等于把清掉的又弄回来。
 */
import { ref } from 'vue'

import { api } from 'src/api/client'
import { schemePref, type SchemePref } from 'src/colorScheme'
import { THEME_COLORS, themeColor } from 'src/themeColor'

type Key = 'scheme' | 'theme_color' | 'default_payer'
type Prefs = Partial<Record<Key, string>>

const DEFAULTS: Record<Key, string> = { scheme: 'auto', theme_color: 'indigo', default_payer: '' }
const KEYS = Object.keys(DEFAULTS) as Key[]

const PAYER_KEY = 'nagaya.defaultPayer'
function readPayer(): number | null {
  try {
    return Number(localStorage.getItem(PAYER_KEY)) || null
  } catch {
    return null
  }
}
/** 我记支出时付款人先填谁（成员 id）；null ＝ 没设。人搬走了也照样留着，用的地方自己判在不在籍 */
export const defaultPayer = ref<number | null>(readPayer())

function current(key: Key): string {
  if (key === 'default_payer') return defaultPayer.value === null ? '' : String(defaultPayer.value)
  return key === 'scheme' ? schemePref.value : themeColor.value
}

/** 换上。认不出的值（比如以后删掉了某个颜色）退回默认 */
function put(key: Key, value: string | undefined) {
  if (key === 'default_payer') {
    defaultPayer.value = Number(value) || null
    try {
      localStorage.setItem(PAYER_KEY, value ?? '')
    } catch {
      /* 存不了只是断网冷启动时认不出来 */
    }
  } else if (key === 'scheme') {
    schemePref.value = (value === 'light' || value === 'dark' ? value : 'auto') as SchemePref
  } else {
    themeColor.value = THEME_COLORS.some((c) => c.id === value) ? value! : DEFAULTS.theme_color
  }
}

/**
 * 本机改了几次。对表的 GET 在路上时人点了一下「深色」：回来的是点之前的那份，
 * 照写就把人刚点的盖回去（服务器上其实已经是新的了），要等下一次切回前台才对
 */
let edits = 0
/** 服务器最后一次认过的值（对表拿到的、或者 PATCH 成功的）。存不上时退回它 */
const confirmed = Object.fromEntries(KEYS.map((k) => [k, current(k)])) as Record<Key, string>

/** 和服务器对一次表。`adopt` 见文件头：登录时 false，冷启动/切回前台时 true */
export async function syncPrefs(adopt: boolean): Promise<void> {
  const mine = edits
  const server = await api.get<Prefs>('/api/prefs')
  if (mine !== edits) return
  const up: Prefs = {}
  for (const key of KEYS) {
    if (server[key] !== undefined) put(key, server[key])
    else if (adopt && key !== 'default_payer' && current(key) !== DEFAULTS[key]) up[key] = current(key)
    else put(key, undefined)
    confirmed[key] = current(key)
  }
  if (Object.keys(up).length) await api.patch('/api/prefs', up)
}

/** 设置页上点了一下：先换上，再存进账号；存不上就换回去，让调用方报错 */
export async function setPref(key: Key, value: string): Promise<void> {
  const mine = ++edits
  put(key, value)
  try {
    await api.patch('/api/prefs', { [key]: value })
    confirmed[key] = value
  } catch (e) {
    // 换回服务器最后认过的那个值，而且只在「我是最后一次改动」时换：
    // 连点两下都失败的话，该回到第一次点之前，不是第二次点之前
    if (mine === edits) put(key, confirmed[key])
    throw e
  }
}

/** 换人登录、却没取到他的偏好：退回默认，别把上一位的颜色留给（再传进）下一位的账号 */
export function resetPrefs(): void {
  edits += 1
  for (const key of KEYS) {
    put(key, undefined)
    confirmed[key] = current(key)
  }
}
