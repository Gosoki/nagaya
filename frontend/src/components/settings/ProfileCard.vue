<!--
  「我」—— 只关自己的那几项。最上面一行是头像、昵称、登录名，点开才是改这些的地方：
  它们一年改不了一回，而颜色那一排摊开着要占半屏。
-->
<template>
  <div v-if="auth.me" class="card profile-card">
    <button class="set-row who" type="button" :aria-expanded="open" @click="toggleOpen">
      <MemberAvatar :member-id="auth.me.id" size="48px" />
      <span class="col">
        <span class="who-name ellipsis">{{ auth.me.display_name }}</span>
        <span class="set-note ellipsis">{{ t('profile.loginName') }} {{ auth.me.name }}</span>
      </span>
      <q-icon :name="open ? 'expand_less' : 'expand_more'" size="20px" class="text-grey-5" />
    </button>

    <div v-if="open" class="edit">
      <div class="set-row">
        <div class="col set-label">{{ t('profile.photo') }}</div>
        <button v-if="auth.me.avatar" class="set-link" type="button" @click="removePhoto">
          {{ t('profile.removePhoto') }}
        </button>
        <button class="avatar-btn" type="button" :aria-label="t('profile.pickPhoto')" @click="pickFile">
          <MemberAvatar :member-id="auth.me.id" size="44px" />
          <q-icon v-if="!uploading" name="photo_camera" size="12px" class="cam" />
          <q-spinner v-else size="12px" class="cam" color="white" />
        </button>
        <!-- 带个类名：这一页上不止一个文件输入（还有「应用名和图标」），
             靠「第几个」去指必然会在插卡片时错位 -->
        <input ref="fileEl" class="hidden avatar-file" type="file" accept="image/*" @change="onFile" />
      </div>
      <!-- 颜色那一排永远留着，它不只是「没照片时的替身」：
           「谁付的」那排按钮选中时用的就是这个颜色，换了照片照样在用 -->
      <div class="set-block">
        <div class="set-row">
          <div class="col set-label">{{ t('profile.color') }}</div>
        </div>
        <div class="swatches">
          <button
            v-for="(c, i) in MEMBER_COLORS"
            :key="c"
            class="swatch"
            type="button"
            :class="{ on: auth.me.color.toLowerCase() === c }"
            :style="{ '--c': c }"
            :aria-label="`${t('profile.color')} ${i + 1}`"
            :aria-pressed="auth.me.color.toLowerCase() === c"
            @click="save({ color: c })"
          />
        </div>
      </div>
      <label class="set-row">
        <span class="col set-label">{{ t('profile.displayName') }}</span>
        <input
          class="set-input"
          type="text"
          maxlength="20"
          enterkeyhint="done"
          :value="auth.me.display_name"
          @blur="saveName($event.target as HTMLInputElement)"
        />
      </label>
      <!-- 登录名和密码并一处改：两样都要先报出现在的密码 —— 手机搁桌上没锁屏，
           别人顺手就能改掉，本人就进不来了。所以这几格不是失焦即存，要点「保存」 -->
      <div class="set-row">
        <div class="col set-label">{{ t('profile.credentials') }}</div>
        <button class="set-link" type="button" @click="toggleCreds">
          {{ creds ? t('common.cancel') : t('profile.change') }}
        </button>
      </div>
      <form v-if="creds" class="creds" :data-typed="oldPw || newPw || renamed ? '' : undefined" @submit.prevent="saveCreds" @keydown.enter.stop>
        <label class="set-row">
          <span class="col set-label">{{ t('profile.loginName') }}</span>
          <input
            v-model="loginName"
            class="set-input"
            type="text"
            maxlength="20"
            autocapitalize="off"
            autocorrect="off"
            autocomplete="username"
          />
        </label>
        <label class="set-row">
          <span class="col set-label">{{ t('profile.newPassword') }}</span>
          <input
            v-model="newPw"
            class="set-input"
            type="password"
            autocomplete="new-password"
            :placeholder="t('profile.newPasswordHint')"
          />
        </label>
        <label class="set-row">
          <span class="col set-label">{{ t('profile.oldPassword') }}</span>
          <input
            v-model="oldPw"
            class="set-input"
            type="password"
            autocomplete="current-password"
            :placeholder="t('profile.oldPasswordHint')"
          />
        </label>
        <q-btn
          type="submit"
          class="creds-save"
          unelevated no-caps color="primary"
          :disable="!canSave"
          :loading="busy"
          :label="t('common.save')"
        />
      </form>
    </div>

    <!-- 出门前自己拨一下就行，不用去成员里找 -->
    <label class="set-row">
      <span class="col">
        <span class="set-label">{{ t('profile.away') }}</span>
        <span class="set-note">
          {{ awayCategory ? t('profile.awayHint', { category: awayCategory }) : t('profile.awayNoCategory') }}
        </span>
      </span>
      <q-toggle
        dense
        class="away-toggle"
        :aria-label="t('profile.away')"
        :model-value="auth.me.away"
        @update:model-value="(v: boolean) => save({ away: v })"
      />
    </label>

    <div class="set-row">
      <div class="col set-label">{{ t('profile.lang') }}</div>
      <q-btn-toggle
        :model-value="auth.me.lang"
        dense unelevated no-caps
        toggle-color="primary"
        class="mini-seg"
        :options="[{ label: '中文', value: 'zh' }, { label: '日本語', value: 'ja' }]"
        @update:model-value="(v: string) => save({ lang: v })"
      />
    </div>

    <!-- 下面三项跟着账号走，换台设备登录还是这一套（src/prefs.ts） -->
    <div class="set-row">
      <div class="col set-label">{{ t('profile.scheme') }}</div>
      <q-btn-toggle
        :model-value="scheme"
        dense unelevated no-caps
        toggle-color="primary"
        class="mini-seg scheme-toggle"
        :options="[
          { label: t('profile.schemeAuto'), value: 'auto' },
          { label: t('profile.schemeLight'), value: 'light' },
          { label: t('profile.schemeDark'), value: 'dark' },
        ]"
        @update:model-value="(v: string) => savePref('scheme', v)"
      />
    </div>

    <!-- 主题色：导航、按钮、链接、选中的颜色。三种账目的颜色不跟它走（src/themeColor.ts） -->
    <button class="set-row theme-row" type="button">
      <span class="col set-label">{{ t('profile.themeColor') }}</span>
      <span class="theme-now">{{ t(`profile.themeColors.${themeColor}`) }}</span>
      <span class="theme-dot" />
      <q-menu auto-close anchor="bottom right" self="top right">
        <div class="theme-menu">
          <button
            v-for="c in THEME_COLORS"
            :key="c.id"
            class="swatch theme-swatch"
            type="button"
            :class="{ on: themeColor === c.id }"
            :style="{ '--c': c.light }"
            :aria-label="t(`profile.themeColors.${c.id}`)"
            :aria-pressed="themeColor === c.id"
            @click="savePref('theme_color', c.id)"
          />
        </div>
      </q-menu>
    </button>

    <div class="set-row">
      <div class="col">
        <div class="set-label">{{ t('profile.defaultPayer') }}</div>
        <div class="set-note">{{ t('profile.defaultPayerHint') }}</div>
      </div>
      <PickMenu
        :name="t('profile.defaultPayer')"
        :model-value="payerNow"
        :options="payers"
        @pick="pickPayer"
      />
    </div>

    <button class="set-row logout" type="button" @click="signOut">{{ t('profile.logout') }}</button>
  </div>
</template>

<script setup lang="ts">
import { useQuasar } from 'quasar'
import { computed, onBeforeUnmount, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'

import { errorText } from 'src/api/client'
import { blurActive } from 'src/blurActive'
import { schemePref as scheme } from 'src/colorScheme'
import { THEME_COLORS, themeColor } from 'src/themeColor'
import { MEMBER_COLORS } from 'src/palette'
import { defaultPayer, setPref } from 'src/prefs'
import { shrinkSquare } from 'src/shrinkImage'
import MemberAvatar from 'src/components/MemberAvatar.vue'
import PickMenu from 'src/components/settings/PickMenu.vue'
import { useAuth } from 'src/stores/auth'
import { useMemos } from 'src/stores/memos'
import { useMeta } from 'src/stores/meta'
import { holdReload } from 'src/unsaved'

const { t } = useI18n()
const $q = useQuasar()
const router = useRouter()
const auth = useAuth()
const meta = useMeta()
const memos = useMemos()

const open = ref(false)
function toggleOpen() {
  blurActive()
  open.value = !open.value
}

/** 离家时不算的那一类叫什么（设置 away_category_id）。没设就是空串 */
const awayCategory = computed(() => {
  const id = meta.setting<number | null>('away_category_id', null)
  return id === null ? '' : (meta.categoryById[id]?.name ?? '')
})

const payers = computed(() =>
  meta.activeMembersSelfFirst.map((m) => ({
    value: m.id,
    label: m.id === auth.me?.id ? t('profile.payerSelf') : m.display_name,
  })),
)
/** 全家的「默认垫付人」（设置 default_payer_id），搬走了不算 */
const housePayer = computed(() => {
  const id = meta.setting<number | null>('default_payer_id', null)
  return meta.activeMembers.some((m) => m.id === id) ? id : null
})
/** 现在记一笔会先填谁：我自己设的 → 全家的 → 自己 */
const payerNow = computed(() => {
  const mine = meta.activeMembers.some((m) => m.id === defaultPayer.value) ? defaultPayer.value : null
  return mine ?? housePayer.value ?? auth.me!.id
})
/** 选「自己」＝清掉。全家另设了人时清掉会落回那个人，得把自己存下来才真是自己 */
function pickPayer(id: number) {
  savePref('default_payer', id === auth.me!.id && housePayer.value === null ? '' : String(id))
}

const fileEl = ref<HTMLInputElement | null>(null)
const uploading = ref(false)

function pickFile() {
  fileEl.value?.click()
}

async function onFile(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''              // 清掉，下次选同一张照片也能再触发 change
  if (!file) return
  uploading.value = true
  try {
    // 先在手机上裁方缩小（后端存的就是 192 的方图），传上去只有十几 KB。
    // 照片多大都行，不用再挡 —— 原来超过 5MB 就拒，而手机拍的动辄七八 MB
    let small: File
    try {
      small = await shrinkSquare(file, 192, 'image/jpeg')
    } catch {
      $q.notify({ type: 'negative', message: t('errors.avatar_not_image'), timeout: 4000 })
      return
    }
    const saved = await auth.uploadAvatar(small)
    meta.patch('members', saved)
  } catch (err) {
    $q.notify({ type: 'negative', message: errorText(err), timeout: 5000 })
  } finally {
    uploading.value = false
  }
}

async function removePhoto() {
  try {
    const saved = await auth.removeAvatar()
    meta.patch('members', saved)
  } catch (err) {
    $q.notify({ type: 'negative', message: errorText(err), timeout: 5000 })
  }
}

/** 点下去当场换上，再存进账号；存不上就换回去 */
function savePref(key: Parameters<typeof setPref>[0], value: string) {
  blurActive()
  setPref(key, value).catch((e) => {
    $q.notify({ type: 'negative', message: errorText(e), timeout: 5000 })
  })
}

async function save(patch: Record<string, unknown>): Promise<boolean> {
  blurActive()          // 昵称打到一半点了颜色块、开关：先存昵称，不然一重画就被旧的盖掉
  try {
    const saved = await auth.updateMe(patch)
    // 头像和名字全站到处在用（账单、账目、分摊面板），本地那份也得跟上
    meta.patch('members', saved)
    return true
  } catch (e) {
    $q.notify({ type: 'negative', message: errorText(e), timeout: 5000 })
    return false
  }
}

/**
 * 昵称失焦即存。**存不上就把框里的字改回服务器那一份**：非受控写法（`:value` + `@blur`），
 * 被拒时 auth.me 没变、Vue 不去碰 DOM，用户输的那串字会一直留着，看着像是存上了
 */
async function saveName(el: HTMLInputElement) {
  const value = el.value.trim()
  if (!value) $q.notify({ type: 'warning', message: t('errors.name_required'), timeout: 3000 })
  else if (value !== auth.me!.display_name) await save({ display_name: value })
  el.value = auth.me?.display_name ?? ''
}

/** 只退这一台。换人用、或者借别人手机看过账，得有地方下车 */
function signOut() {
  $q.dialog({
    title: t('profile.logout'),
    message: t('profile.logoutConfirm'),
    cancel: true,
    ok: { label: t('profile.logout'), color: 'negative', flat: true },
  }).onOk(() => {
    auth.logout()
    meta.forget()          // 上一位的成员/分类/设置别留给下一位
    memos.dropDrafts()     // 没存上的备忘也是
    void router.push({ name: 'login' })
  })
}

const creds = ref(false)
const loginName = ref('')
const oldPw = ref('')
const newPw = ref('')
const busy = ref(false)
/** 和后端 MIN_PASSWORD_LEN 同一条线 */
const MIN_PASSWORD = 6

function toggleCreds() {
  creds.value = !creds.value
  loginName.value = auth.me!.name
  oldPw.value = ''
  newPw.value = ''
}

const renamed = computed(() => loginName.value.trim() !== auth.me?.name)
onBeforeUnmount(holdReload(() => creds.value && Boolean(oldPw.value || newPw.value || renamed.value)))
const canSave = computed(
  () =>
    Boolean(oldPw.value && loginName.value.trim()) &&
    (newPw.value ? newPw.value.length >= MIN_PASSWORD : renamed.value),
)

/**
 * 改登录名、改密码。**改密码的两步必须分开报错** —— 它们的含义正好相反：
 *   第一步失败 ＝ 什么都**没改**（旧密码填错之类），原样报出来就行；
 *   第二步失败 ＝ 密码**已经改了**、手里这张 token 也作废了，只是没换到新的。
 * 原来两步共用一句 `e.text`，于是第二步失败时人看到的是一句错误提示，
 * 转身拿**旧密码**去重登 —— 而旧密码已经不作数了。
 */
async function saveCreds() {
  if (!canSave.value || busy.value) return
  busy.value = true
  const fresh = newPw.value
  const who = loginName.value.trim()
  try {
    const saved = await auth.updateMe({
      old_password: oldPw.value,
      ...(renamed.value ? { name: who } : {}),
      ...(fresh ? { password: fresh } : {}),
    })
    meta.patch('members', saved)
  } catch (e) {
    $q.notify({ type: 'negative', message: errorText(e), timeout: 5000 })
    busy.value = false
    return
  }
  try {
    // 改完密码手里这张 token 就作废了（后端按密码指纹认 session，
    // 改密码就是为了把别的设备踢下去）。用新密码当场换一张，别把自己也踢出去
    if (fresh) await auth.login(who, fresh)
    toggleCreds()
    $q.notify({
      type: 'positive',
      message: fresh ? t('profile.passwordChanged') : t('profile.loginNameChanged', { name: who }),
      timeout: 3000,
    })
  } catch {
    // 先 logout 再跳：路由守卫看到 localStorage 里还有那张死 token 会把 /login
    // 改道回首页，人就一直卡在一个假的已登录界面里
    auth.logout()
    $q.notify({
      type: 'warning',
      timeout: 0,
      multiLine: true,
      message: t('profile.passwordChangedRelogin'),
      actions: [{ label: t('common.confirm'), color: 'dark' }],
    })
    void router.push({ name: 'login' })
  } finally {
    busy.value = false
  }
}
</script>

<style scoped>
.who { width: 100%; min-height: 72px; }
.who-name { display: block; font-size: var(--nagaya-fs-title); font-weight: 600; line-height: 1.3; }
/* 展开出来的这几行垫一层浅底：看得出是上面那一行的里头 */
.edit { background: var(--nagaya-fill); border-top: 1px solid var(--nagaya-line); border-bottom: 1px solid var(--nagaya-line); }
.edit .set-input { background: var(--nagaya-surface); }
.edit + .set-row::before { display: none; }
/* 头像按钮：右下角压一个小相机，告诉人这儿点得动 */
.avatar-btn {
  position: relative;
  margin: 6px 4px 6px 0;
  border: none;
  background: none;
  padding: 0;
  cursor: pointer;
  line-height: 0;
}
.cam {
  position: absolute;
  right: -4px;
  bottom: -4px;
  background: var(--q-primary);
  color: var(--nagaya-on-fill);
  border-radius: 50%;
  padding: 3px;
  box-sizing: content-box;
}
/* 一排八个。圆只有 28，整格都点得到 */
.swatches { display: grid; grid-template-columns: repeat(8, 1fr); padding: 0 10px 8px; margin-top: -8px; }
.swatch {
  display: grid;
  place-items: center;
  height: 44px;
  border: none;
  background: none;
  padding: 0;
  cursor: pointer;
}
.swatch::before { content: ''; width: 28px; height: 28px; border-radius: 14px; background: var(--c); }
/* 选中的那个：外面隔一圈再套一个环，深色浅色上都看得见 */
.swatch.on::before { outline: 2px solid var(--nagaya-ink-2); outline-offset: 2px; }
.creds { margin: 0 16px 14px; border-radius: var(--nagaya-r-md); background: var(--nagaya-surface); overflow: hidden; }
.creds .set-row { padding: 4px 12px; }
.creds .set-input { width: 150px; background: var(--nagaya-fill); }
.creds-save { display: flex; min-height: 44px; margin: 8px 12px 12px; width: calc(100% - 24px); }
.theme-row { width: 100%; }
.theme-now { font-size: var(--nagaya-fs-body); color: var(--nagaya-ink-2); }
.theme-dot { width: 22px; height: 22px; border-radius: 11px; background: var(--q-primary); }
.theme-menu { display: grid; grid-template-columns: repeat(4, 52px); padding: 8px; }
.logout { width: 100%; justify-content: center; color: var(--nagaya-neg); font-size: var(--nagaya-fs-body); }
</style>
