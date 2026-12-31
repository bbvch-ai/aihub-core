<template>
  <!-- contain:inline-size keeps a long label from widening the frozen column past its fixed width. No <button>
       in here: TreeTable's arrow keys toggle the first button of the row, which must be the expander. -->
  <div class="flex min-w-0 flex-1 items-center gap-2 py-0.5 [contain:inline-size]">
    <Icon
      v-if="row.icon && (kind === 'section' || kind === 'group')"
      :name="row.icon"
      :size="kind === 'section' ? '1.25em' : '1.1em'"
      class="shrink-0 text-surface-500 dark:text-surface-400"
    />
    <span
      v-if="kind === 'item'"
      class="size-1.5 shrink-0 rounded-full bg-surface-300 dark:bg-surface-600"
    />
    <span class="flex min-w-0 flex-1 flex-col">
      <span class="flex min-w-0 items-center gap-1.5">
        <span
          v-tooltip.top="labelTooltip"
          class="truncate"
          :class="LABEL_CLASSES[kind]"
        >{{ row.label }}</span>
        <span
          v-if="kind === 'group' && childCount"
          class="shrink-0 text-xs font-normal text-surface-500 dark:text-surface-400"
        >{{ childCount }}</span>
        <i
          v-if="row.unaddressable"
          v-tooltip.top="t('tenant_admin.access_matrix.row.unaddressable_tooltip')"
          class="pi pi-exclamation-triangle shrink-0 !text-[10px] text-orange-500 dark:text-orange-400"
        />
        <span
          v-if="row.unaddressable"
          class="sr-only"
        >{{ t('tenant_admin.access_matrix.row.unaddressable_label') }}</span>
      </span>
      <span
        v-if="row.description"
        class="mt-0.5 text-xs leading-snug text-surface-500 dark:text-surface-400"
      >{{ row.description }}</span>
    </span>
    <!-- Right to left, so a long rule is cut at its start and keeps the resource name it ends with. -->
    <code
      v-if="row.rule"
      v-tooltip.top="longTextTooltip(ruleTooltip)"
      class="ml-auto min-w-0 max-w-[45%] shrink-0 truncate pl-2 text-left font-mono text-[11px] text-surface-300 transition-colors [direction:rtl] group-hover/row:text-surface-500 dark:text-surface-600 dark:group-hover/row:text-surface-400"
    ><bdi>{{ shortRule(row.rule) }}</bdi></code>
  </div>
</template>

<script setup lang="ts">
import type { AccessMatrixRow } from '~/sdk/client'

import { type AccessMatrixRowKind, shortRule } from '~/composables/access-matrix/useAccessMatrixTree'

const props = defineProps<{
  row: AccessMatrixRow
  kind: AccessMatrixRowKind
  childCount: number
}>()

const LABEL_CLASSES: Record<AccessMatrixRowKind, string> = {
  section: 'text-base font-semibold',
  group: 'text-base font-semibold text-surface-700 dark:text-surface-200',
  capability: 'text-sm leading-tight',
  item: 'text-sm font-medium text-surface-600 dark:text-surface-300',
}

const { t } = useI18n()

const ruleTooltip = computed(() => [
  props.row.rule,
  props.row.visibility_rule
    ? t('tenant_admin.access_matrix.row.visibility_rule', { rule: props.row.visibility_rule })
    : null,
].filter(Boolean).join('\n'))

const labelTooltip = computed(() => {
  const { row, kind } = props
  const lines: string[] = [row.label]
  if (row.technical_name !== row.label && row.technical_name !== row.rule) lines.push(row.technical_name)
  if (row.type === 'process' && kind === 'group' && !row.unaddressable) {
    lines.push(t('tenant_admin.access_matrix.row.no_class_rule'))
  }
  if (row.type === 'knowledge' && kind === 'group' && row.rule) {
    lines.push(t('tenant_admin.access_matrix.row.database_rule'))
  }
  return { value: lines.join('\n'), showDelay: 300 }
})
</script>
