<!-- 设置行右边的「几选一」：写着现在选的是哪个，点开从菜单里换 -->
<template>
  <q-btn dense flat no-caps icon-right="unfold_more" class="pick-menu" :class="{ danger }" :aria-label="`${name}: ${shown}`">
    <span class="ellipsis">{{ shown }}</span>
    <q-menu auto-close anchor="bottom right" self="top right">
      <q-list style="min-width: 180px">
        <q-item v-for="o in options" :key="String(o.value)" clickable @click="o.value !== modelValue && emit('pick', o.value)">
          <q-item-section>{{ o.label }}</q-item-section>
          <q-item-section side>
            <q-icon v-if="o.value === modelValue" name="check" size="18px" class="text-primary" />
          </q-item-section>
        </q-item>
      </q-list>
    </q-menu>
  </q-btn>
</template>

<script setup lang="ts" generic="T">
import { computed } from 'vue'

const props = defineProps<{
  /** 读屏念的名字：按钮上只写着选中的值 */
  name: string
  modelValue: T
  options: { value: T; label: string }[]
  /** 现在的值不在候选里时显示什么（指着已经搬走的人） */
  fallback?: string
  danger?: boolean
}>()
const emit = defineEmits<{ pick: [value: T] }>()
const shown = computed(() => props.options.find((o) => o.value === props.modelValue)?.label ?? props.fallback ?? '')
</script>

<style scoped>
.pick-menu { min-height: 44px; max-width: 60%; padding: 0 0 0 8px; color: var(--nagaya-ink-2); }
.pick-menu.danger { color: var(--nagaya-neg); }
.pick-menu :deep(.q-btn__content) { flex-wrap: nowrap; font-size: var(--nagaya-fs-body); font-weight: 400; }
.pick-menu :deep(.q-icon) { margin: 0 -3px 0 2px; font-size: 18px; color: var(--nagaya-ink-4); }
</style>
