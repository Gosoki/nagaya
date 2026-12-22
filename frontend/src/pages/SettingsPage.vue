<!--
  设置。「我」和「这个家」摊开 —— 天天要来的是它们；后面四组定一次就很少再动，
  收成一行一组，点标题行展开。

  所有的框都是**失焦即存**：键盘上点「完成」、点别处、直接点底栏离开，都算改完。
-->
<template>
  <q-page @keydown.enter="onEnter">
    <template v-if="auth.me">
      <div class="group-title">{{ t('settings.group.me') }}</div>
      <ProfileCard />
    </template>

    <div class="group-title">{{ t('settings.group.home') }}</div>
    <div class="card">
      <FoldRow
        icon="group"
        :title="t('members.title')"
        :side="t('members.count', { n: meta.activeMembers.length })"
      >
        <MembersCard />
      </FoldRow>
      <FoldRow
        icon="home"
        :title="t('monthly.settingsTitle')"
        :side="t('settings.count', { n: meta.monthlyCategories.length })"
      >
        <FixedCostSettings />
      </FoldRow>
      <FoldRow
        icon="apps"
        :title="t('appearance.title')"
        :side="meta.setting('app_name', '') || t('appearance.namePlaceholder')"
      >
        <AppearanceCard />
      </FoldRow>
    </div>

    <div class="card more">
      <FoldRow icon="tune" :title="t('settings.group.rules')" :caption="t('settings.caption.rules')">
        <SettingRows :groups="['entry', 'split']" />
      </FoldRow>
      <FoldRow icon="notifications_none" :title="t('settings.group.check')" :caption="t('settings.caption.check')">
        <SettingRows :groups="['check']" />
      </FoldRow>
      <!-- 底栏「设置」亮着红点进来的：这儿也亮，一眼看到是哪一组 -->
      <FoldRow
        icon="save"
        :title="t('settings.group.backup')"
        :caption="t('settings.caption.backup')"
        :alert="meta.backupAlert !== null"
      >
        <BackupCard />
        <SettingRows :groups="['backup']" />
      </FoldRow>
      <FoldRow icon="smartphone" :title="t('settings.group.device')" :caption="t('settings.caption.device')">
        <InstallCard />
        <!-- 装的是哪一版。手机上的 PWA 换包要等 service worker 轮换，
             「改了怎么没生效」十次有九次是这儿对不上 —— 印出来就不用猜了 -->
        <div class="set-row build" @click="tapBuild">
          <span class="col set-label">{{ t('settings.version') }}</span>
          <span class="num text-grey-6">{{ build }}</span>
        </div>
      </FoldRow>
    </div>
  </q-page>
</template>

<script setup lang="ts">
import { useQuasar } from 'quasar'
import { onMounted } from 'vue'
import { useI18n } from 'vue-i18n'
import { onBeforeRouteLeave } from 'vue-router'

import { blurActive } from 'src/blurActive'
import AppearanceCard from 'src/components/settings/AppearanceCard.vue'
import BackupCard from 'src/components/settings/BackupCard.vue'
import FixedCostSettings from 'src/components/settings/FixedCostSettings.vue'
import FoldRow from 'src/components/settings/FoldRow.vue'
import InstallCard from 'src/components/settings/InstallCard.vue'
import MembersCard from 'src/components/settings/MembersCard.vue'
import ProfileCard from 'src/components/settings/ProfileCard.vue'
import SettingRows from 'src/components/settings/SettingRows.vue'
import { isSubmitEnter } from 'src/html'
import { useAuth } from 'src/stores/auth'
import { useMeta } from 'src/stores/meta'

const { t } = useI18n()
const $q = useQuasar()
const meta = useMeta()
const auth = useAuth()

onMounted(() => {
  // meta 里已经有一份，但设置面板要的是最新的（别的手机可能刚改过）
  void meta.load().catch(() => {})
})

/** 键盘上的「完成」＝ 改完了。一行一条的列表（textarea）里回车是换行 */
function onEnter(e: KeyboardEvent) {
  if (e.target instanceof HTMLInputElement && isSubmitEnter(e)) e.target.blur()
}
/** 改完直接点底栏：iOS 上点别处不会让输入框失焦，页面一卸载这个改动就没了 */
onBeforeRouteLeave(() => blurActive())

/** 打包时刻（日本时间）。vite.config.ts 写在 index.html 的 <meta> 里 */
const build = document.querySelector('meta[name="nagaya-build"]')?.getAttribute('content') ?? ''

/**
 * 版本号连点 5 下：开/关布局诊断条（见 LayoutProbe）。
 * 藏得深是故意的 —— 那是给排查手机上布局问题用的，不是给人日常看的。
 * 切完整页刷新：要复现的正是「刚启动那一下」
 */
let taps = 0
let tapTimer = 0
function tapBuild() {
  taps++
  clearTimeout(tapTimer)
  tapTimer = window.setTimeout(() => (taps = 0), 1500)
  if (taps < 5) return
  taps = 0
  let on = false
  try {
    on = localStorage.getItem('nagaya.debugLayout') !== '1'
    if (on) localStorage.setItem('nagaya.debugLayout', '1')
    else localStorage.removeItem('nagaya.debugLayout')
  } catch {
    return
  }
  $q.notify({ message: on ? t('settings.debugOn') : t('settings.debugOff'), timeout: 1000 })
  setTimeout(() => location.reload(), 800)
}
</script>

<style scoped>
.group-title {
  padding: 18px 28px 6px;
  font-size: var(--nagaya-fs-meta);
  font-weight: 500;
  color: var(--nagaya-ink-3);
}
.group-title + .card,
.group-title + :deep(.card) { margin-top: 0; }
.more { margin-top: 20px; }
.build { border-top: 1px solid var(--nagaya-line); }
.build .num { font-size: var(--nagaya-fs-label); }
</style>
