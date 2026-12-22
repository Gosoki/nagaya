<!-- 设置页的一行：点标题行展开 / 收起，内容在原地往下长。
     内容用 v-if：没展开就不挂载 —— 备份那块一挂上就要去问一遍服务器 -->
<template>
  <div class="fold">
    <button class="set-row fold-head" type="button" :aria-expanded="open" @click="toggle">
      <q-icon v-if="icon" :name="icon" size="22px" class="fold-icon" />
      <span class="col">
        <span class="set-label ellipsis">{{ title }}</span>
        <span v-if="caption" class="set-note ellipsis">{{ caption }}</span>
      </span>
      <span v-if="alert" class="fold-dot" />
      <span v-if="side" class="fold-side ellipsis">{{ side }}</span>
      <q-icon :name="open ? 'expand_less' : 'expand_more'" size="20px" class="fold-arrow" />
    </button>
    <div v-if="open" class="fold-body"><slot /></div>
  </div>
</template>

<script setup lang="ts">
import { blurActive } from 'src/blurActive'

defineProps<{ title: string; icon?: string; caption?: string; side?: string; alert?: boolean }>()
const open = defineModel<boolean>('open', { default: false })

function toggle() {
  blurActive()          // 收起会把里头的框直接卸掉：先让它存上
  open.value = !open.value
}
</script>

<style scoped>
.fold-head { width: 100%; min-height: 56px; }
.fold-icon { color: var(--nagaya-accent); }
.fold-side { max-width: 45%; font-size: var(--nagaya-fs-label); color: var(--nagaya-ink-3); }
.fold-arrow { color: var(--nagaya-ink-4); }
.fold-dot { width: 8px; height: 8px; border-radius: 4px; background: var(--nagaya-neg); }
.fold-head[aria-expanded='true'] .set-label { font-weight: 600; }
.fold-body { border-top: 1px solid var(--nagaya-line); }
</style>
