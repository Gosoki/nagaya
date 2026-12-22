<!--
  这屋的 App 叫什么、图标长什么样。

  **为什么值得有这一屏**：这东西是自托管的，一户一个实例。加到手机主屏之后，
  图标和名字就是「这是哪个屋的账本」的全部标识 —— 默认那个红屋顶是長屋
  自己的，对别人不合适，而改它本来要去改代码再重新打包一次。

  名字和「有没有自定义图标」两项走的是普通设置（跟着备份一起走）；
  图标本体存在后端库里，也跟着备份走。
-->
<template>
  <div class="set-row">
    <div class="col">
      <div class="set-label">{{ t('appearance.icon') }}</div>
      <div class="set-note">{{ t('appearance.iconHint') }}</div>
    </div>
    <button v-if="iconUrl" class="set-link" type="button" @click="removeIcon">{{ t('appearance.removeIcon') }}</button>
    <!-- 点它换图。和换头像一个手势，这一页上两处别是两套 -->
    <button class="icon-btn" type="button" :aria-label="t('appearance.pick')" @click="pickFile">
      <img v-if="iconUrl" :src="iconUrl" class="icon-img" alt="" />
      <q-icon v-else name="apps" size="26px" class="text-grey-6" />
      <q-icon v-if="!busy" name="photo_camera" size="12px" class="cam" />
      <q-spinner v-else size="12px" class="cam" color="white" />
    </button>
    <input ref="fileEl" class="hidden icon-file" type="file" accept="image/*" @change="onFile" />
  </div>
  <label class="set-row">
    <span class="col set-label">{{ t('appearance.name') }}</span>
    <input
      class="set-input"
      type="text"
      maxlength="20"
      enterkeyhint="done"
      :value="name"
      :placeholder="t('appearance.namePlaceholder')"
      @blur="saveName($event.target as HTMLInputElement)"
    />
  </label>
</template>

<script setup lang="ts">
import { useQuasar } from 'quasar'
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'

import { api, errorText, pendingWrites } from 'src/api/client'
import { applyAppearance, iconSrc } from 'src/appearance'
import { hasForm } from 'src/core/keptForm'
import { shrinkSquare } from 'src/shrinkImage'
import { useMeta } from 'src/stores/meta'
import { pendingUi } from 'src/unsaved'

const { t } = useI18n()
const $q = useQuasar()
const meta = useMeta()
const router = useRouter()

const fileEl = ref<HTMLInputElement | null>(null)
const busy = ref(false)

const name = computed(() => meta.setting<string>('app_name', ''))
const iconVersion = computed(() => meta.setting<number>('app_icon_version', 0))
const iconUrl = computed(() => (iconVersion.value ? iconSrc(180, iconVersion.value) : ''))

function pickFile() {
  fileEl.value?.click()
}

async function onFile(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''            // 同一张图再选一次也要能触发 change
  if (!file) return
  busy.value = true
  try {
    // 先在手机上缩成 512 的方图（后端的母版就是这么大），PNG 留着透明
    let small: File
    try {
      small = await shrinkSquare(file, 512, 'image/png')
    } catch {
      $q.notify({ type: 'negative', message: t('errors.icon_not_image'), timeout: 4000 })
      return
    }
    await after('app_icon_version', (await api.upload<{ version: number }>('/api/appearance/icon', small)).version)
  } catch (err) {
    $q.notify({ type: 'negative', message: errorText(err), timeout: 5000 })
  } finally {
    busy.value = false
  }
}

async function removeIcon() {
  busy.value = true
  try {
    await api.del('/api/appearance/icon')
    await after('app_icon_version', 0)
  } catch (err) {
    $q.notify({ type: 'negative', message: errorText(err), timeout: 5000 })
  } finally {
    busy.value = false
  }
}

async function saveName(el: HTMLInputElement) {
  const value = el.value.trim()
  if (value === name.value) return
  try {
    await api.put('/api/settings/app_name', { value })
    await after('app_name', value)
  } catch (err) {
    // 存不上就把框里的字改回服务器那一份 —— 非受控输入，不写回的话
    // 屏幕上留着一个服务器从没接受过的名字
    el.value = name.value
    $q.notify({ type: 'negative', message: errorText(err), timeout: 5000 })
  }
}

/**
 * 改完之后收尾。
 *
 * 前半截是**当场生效**的部分：页签标题、页签小图、清单的指向 —— 这些是
 * Vue 管不到的 DOM，得手动贴。
 *
 * 后半截是一次**整页重载**，为的是「加到主屏」那条路：iOS 读 App 名字和图标
 * 的时机是**页面加载那一刻**，之后我们再怎么改 meta、怎么换 link 元素，
 * 它都不回头看（实测 WebKit 连那份新清单都不去拉）。所以改完名字不刷新，
 * 加到主屏拿到的仍是旧名字 —— 那就替人把这一下刷了。
 *
 * **只在人还站在设置里、没有别的东西会被刷掉时才刷**：改完名字直接点底栏走了的，
 * 记一笔那边可能正打着字；记到一半的那笔只在内存里（core/keptForm）；写请求在路上的更不能掐；
 * 设置页自己也有：正打着的昵称，填到一半的新室友、改密码、新固定费（src/unsaved）。
 * 不刷也不要紧 —— 当场生效的部分已经生效了，下次打开 app 自然是新名字。
 */
async function after(key: 'app_name' | 'app_icon_version', value: unknown) {
  // 先只换这一项，再整份对一遍：屏上那份已经和服务器一样，load 就不换数组 ——
  // 换了整页跟着重画，慢网下这期间接着打的昵称会被盖回旧的
  const row = meta.settings.find((s) => s.key === key)
  if (row) meta.patch('settings', { ...row, value })
  await meta.load()
  applyAppearance(meta.setting<string>('app_name', ''), meta.setting<number>('app_icon_version', 0))
  $q.notify({ type: 'positive', message: t('appearance.applied'), timeout: 1200 })
  setTimeout(() => {
    const typing = document.activeElement?.matches('input, textarea') ?? false
    if (router.currentRoute.value.name !== 'settings' || typing) return
    if (!hasForm() && pendingWrites() + pendingUi() === 0) location.reload()
  }, 700)
}
</script>

<style scoped>
.icon-btn {
  flex: none;
  margin: 6px 4px 6px 0;
  position: relative;
  width: 44px;
  height: 44px;
  padding: 0;                 /* <button> 自带 2px 6px 3px：不清掉，44px 的图会被挤出内容盒，整块偏右下 */
  border: none;
  border-radius: var(--nagaya-r-md);
  background: var(--nagaya-fill);
  display: grid;
  place-items: center;
  cursor: pointer;
  overflow: visible;
}
.icon-img {
  width: 44px;
  height: 44px;
  border-radius: var(--nagaya-r-md);
  object-fit: cover;
}
/* 相机角标压在右下角，和换头像那个一模一样 */
.cam {
  position: absolute;
  right: -4px;
  bottom: -4px;
  padding: 3px;
  border-radius: 50%;
  /* 铺底用 --q-primary，不用 --nagaya-accent：后者在深色下是给「字」提亮过的
     浅紫，白色相机图标压在上面发虚（和个人设置那颗一样） */
  background: var(--q-primary);
  color: var(--nagaya-on-fill);
}
</style>
