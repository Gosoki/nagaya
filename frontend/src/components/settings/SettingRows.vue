<!--
  几组设置项。**完全按后端的 settings_spec 渲染**：类型、取值范围、中日文说明、归哪一组
  都是接口给的，这里只负责把它们摆成控件。加一条新设置不用回来改这个文件。
-->
<template>
  <div v-for="s in rows" :key="s.key" class="set-block setting-row" :data-key="s.key">
    <div class="set-row">
      <div class="col set-label">{{ labelOf(s.key) }}</div>

      <q-toggle
        v-if="s.type === 'bool'"
        dense
        :aria-label="labelOf(s.key)"
        :model-value="s.value === true"
        @update:model-value="(v: boolean) => save(s, v)"
      />
      <PickMenu
        v-else-if="picks(s)"
        :name="labelOf(s.key)"
        :model-value="s.value"
        :options="picks(s)!"
        :fallback="missing(s)"
        :danger="gone(s.value) && s.type === 'member_id_or_null'"
        @pick="(v) => save(s, v)"
      />
      <template v-else-if="s.type === 'int' || s.type === 'int_or_null'">
        <input
          class="set-input num"
          type="text"
          inputmode="numeric"
          enterkeyhint="done"
          :aria-label="labelOf(s.key)"
          :value="s.value === null ? '' : String(s.value)"
          @blur="saveNumber(s, $event.target as HTMLInputElement)"
        />
        <span class="unit">{{ unitOf(s.key) }}</span>
      </template>
      <span v-else-if="s.type === 'string_list'" class="set-note">{{ t('settings.listHint') }}</span>
      <!-- 分摊规则：手机上编 JSON 太难用，先只读 -->
      <span v-else-if="s.type === 'json'" class="plain">{{ ruleText(s.value) }}</span>
    </div>

    <input
      v-if="s.type === 'str'"
      class="set-input wide"
      type="text"
      enterkeyhint="done"
      :aria-label="labelOf(s.key)"
      :value="String(s.value ?? '')"
      @blur="saveText(s, $event.target as HTMLInputElement)"
    />
    <textarea
      v-if="s.type === 'string_list'"
      class="set-input wide list"
      :rows="Math.max(2, (s.value as string[]).length)"
      :aria-label="labelOf(s.key)"
      :value="(s.value as string[]).join('\n')"
      @blur="saveList(s, $event.target as HTMLTextAreaElement)"
    />
    <!-- 备份目录在网页上换不走：给出能整行拷去服务器上跑的命令 -->
    <div v-if="s.key === 'backup_path' && command" class="command">
      <div class="set-note">{{ t('settings.pathLocked') }}</div>
      <code>{{ command }}</code>
      <button v-if="canCopy" class="set-link" type="button" @click="copyCommand">
        {{ copied ? t('settings.copied') : t('settings.copy') }}
      </button>
    </div>

    <div class="set-note">
      {{ ja ? s.note_ja : s.note_zh }}
      <button
        v-if="helpOf(s) && !helped.has(s.key)"
        class="set-link"
        type="button"
        :aria-label="`${labelOf(s.key)}: ${t('settings.more')}`"
        @click="helped.add(s.key)"
      >{{ t('settings.more') }}</button>
      <template v-if="helped.has(s.key)">{{ helpOf(s) }}</template>
    </div>
  </div>
</template>

<script setup lang="ts">
import { useQuasar } from 'quasar'
import { computed, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { ApiError, api, errorText } from 'src/api/client'
import type { Setting } from 'src/api/types'
import { blurActive } from 'src/blurActive'
import PickMenu from 'src/components/settings/PickMenu.vue'
import { toHalfWidth } from 'src/digits'
import { useMeta } from 'src/stores/meta'

const props = defineProps<{ groups: NonNullable<Setting['group']>[] }>()

const { t, te, locale } = useI18n()
const $q = useQuasar()
const meta = useMeta()
const ja = computed(() => locale.value === 'ja')

// hidden 的那几项有自己的卡片（App 名字和图标）：渲染了就等于同一个值有两个入口
const rows = computed(() => meta.settings.filter((s) => !s.hidden && s.group && props.groups.includes(s.group)))

/** 界面文案走 i18n；认不出的键就把键名本身显出来，总比空白强 */
const labelOf = (key: string) => (te(`settings.label.${key}`) ? t(`settings.label.${key}`) : key)
const optionLabel = (v: string) => (te(`settings.option.${v}`) ? t(`settings.option.${v}`) : v)
const unitOf = (key: string) => (te(`settings.unit.${key}`) ? t(`settings.unit.${key}`) : '')
/** 「更多」展开着的那几项 */
const helped = reactive(new Set<string>())
const helpOf = (s: Setting) => (ja.value ? s.help_ja : s.help_zh)

/** 几选一的候选；不是这一类就是 null */
function picks(s: Setting): { value: unknown; label: string }[] | null {
  if (s.type === 'enum') return (s.options ?? []).map((o) => ({ value: o, label: optionLabel(String(o)) }))
  if (s.type === 'member_id_or_null') {
    return [
      { value: null, label: t('settings.recorder') },
      ...meta.activeMembers.map((m) => ({ value: m.id, label: m.display_name })),
    ]
  }
  // 键名点明了它是分类，别当成普通数字
  if (s.key.endsWith('_category_id')) {
    return [
      { value: null, label: s.key === 'away_category_id' ? t('settings.awayNone') : t('settings.noneCategory') },
      ...meta.dailyCategories.map((c) => ({ value: c.id, label: c.name })),
    ]
  }
  return null
}
/** 指着的人已经搬走了：标红、写明。记账那边早就不再用他（退回自己），这里得说出来 */
const gone = (v: unknown) => typeof v === 'number' && meta.byId[v]?.is_active === false
function missing(s: Setting): string {
  const v = s.value as number
  if (s.type !== 'member_id_or_null') return meta.categoryById[v]?.name ?? String(v)
  return `${meta.byId[v]?.display_name ?? v}${gone(v) ? t('settings.memberLeft') : ''}`
}

function ruleText(v: unknown): string {
  const rule = v as { equal_weight?: number; weights?: Record<string, number> } | null
  if (rule?.equal_weight) return t('settings.equalSplit')
  if (rule?.weights) {
    return Object.entries(rule.weights)
      .map(([id, w]) => `${meta.byId[Number(id)]?.display_name ?? id} ${w}`)
      .join(' : ')
  }
  return JSON.stringify(v)
}

/** 备份目录换不走时，服务器给的那句命令 */
const command = ref('')
const copied = ref(false)
/** 局域网 http 下没有剪贴板接口：不摆一颗点了没用的按钮，命令点一下就整句选中 */
const canCopy = Boolean(navigator.clipboard)
async function copyCommand() {
  await navigator.clipboard.writeText(command.value)
  copied.value = true
}

async function save(s: Setting, value: unknown) {
  blurActive()
  if (JSON.stringify(value) === JSON.stringify(s.value)) return
  try {
    // 本地那份一起更新：meta.setting() 到处在用，不更新的话要等下次进 app 才生效
    meta.patch('settings', await api.put<Setting>(`/api/settings/${s.key}`, { value }))
    if (s.key === 'backup_path') command.value = ''
  } catch (e) {
    if (e instanceof ApiError && e.code === 'backup_path_locked') {
      command.value = String(e.detail.command)
      copied.value = false
      return
    }
    $q.notify({ type: 'negative', message: errorText(e), timeout: 5000 })
  }
}

/** 生效的那份。存完（成没成都一样）按它重画框里的字：被拒的值不许留在框里装作存上了 */
const current = (s: Setting) => meta.settings.find((x) => x.key === s.key)?.value ?? null

/**
 * 数字框失焦就存。**认不出是数就不存、框里退回原值** —— 原来全角数字或者
 * 一串字母会被 `replace(/[^\d-]/g, '')` 洗成空串，`Number('')` 是 0，
 * 于是「备份间隔」这种设置悄悄变成了 0
 */
async function saveNumber(s: Setting, el: HTMLInputElement) {
  const text = toHalfWidth(el.value).replace(/[,\s]/g, '')
  if (/^-?\d+$/.test(text)) await save(s, Number(text))
  else if (!text && s.type === 'int_or_null') await save(s, null)
  const now = current(s)
  el.value = now === null ? '' : String(now)
}

async function saveText(s: Setting, el: HTMLInputElement) {
  await save(s, el.value.trim())
  el.value = String(current(s) ?? '')
}

async function saveList(s: Setting, el: HTMLTextAreaElement) {
  await save(
    s,
    el.value.split('\n').map((x) => x.trim()).filter(Boolean),
  )
  el.value = ((current(s) as string[] | null) ?? []).join('\n')
}
</script>

<style scoped>
.num { width: 76px; }
.unit { min-width: 28px; margin-left: -4px; font-size: var(--nagaya-fs-label); color: var(--nagaya-ink-3); }
.plain { font-size: var(--nagaya-fs-body); color: var(--nagaya-ink-3); }
.list { height: auto; padding: 8px 10px; line-height: 1.5; resize: none; }
.command {
  margin: 0 16px 14px;
  padding: 10px 12px 12px;
  border-radius: var(--nagaya-r-sm);
  background: var(--nagaya-warn-bg);
}
.command code {
  display: block;
  margin: 4px 0 6px;
  font-size: var(--nagaya-fs-meta);
  line-height: 1.5;
  word-break: break-all;
  -webkit-user-select: all;
  user-select: all;
}
.command .set-link { padding: 0; font-size: var(--nagaya-fs-label); }
</style>
