<template>
  <div class="flex flex-col">
    <!-- Service header: icon + name + hairline rule -->
    <div
      v-if="depth === 0"
      class="flex items-center gap-2.5 border-b border-surface-200 pb-2.5 dark:border-surface-800"
    >
      <Icon
        v-if="group.icon"
        :name="group.icon"
        size="1.4em"
        class="text-surface-500 dark:text-surface-400"
      />
      <span class="text-lg font-bold">{{ group.label }}</span>
    </div>

    <!-- Class subtitle -->
    <div
      v-else-if="depth === 1"
      class="flex items-center gap-2"
    >
      <Icon
        v-if="group.icon"
        :name="group.icon"
        size="1.2em"
        class="text-surface-500 dark:text-surface-400"
      />
      <span class="text-base font-semibold text-surface-700 dark:text-surface-200">
        {{ group.label }}
      </span>
    </div>

    <!-- Instance subtitle -->
    <div
      v-else
      class="flex items-center gap-2 text-sm font-medium text-surface-600 dark:text-surface-300"
    >
      <span class="size-1.5 rounded-full bg-surface-300 dark:bg-surface-600" />
      {{ group.label }}
    </div>

    <!-- Capabilities -->
    <div
      class="flex flex-col gap-1"
      :class="depth === 0 ? 'mt-3' : 'mt-2'"
    >
      <label
        v-for="cap in group.capabilities ?? []"
        :key="cap.key"
        class="group/cap flex items-start gap-3 rounded-md py-1 pr-1"
        :class="isDisabled(cap) ? 'cursor-default' : 'cursor-pointer'"
      >
        <Checkbox
          :model-value="cap.granted"
          binary
          :disabled="isDisabled(cap)"
          size="small"
          class="mt-0.5"
          @update:model-value="(value) => onToggle(cap, value)"
        />
        <span class="flex min-w-0 flex-1 flex-col">
          <span class="flex items-center gap-1.5 text-sm leading-tight">
            {{ cap.label }}
            <template v-if="!readonly">
              <i
                v-if="cap.locked"
                v-tooltip.top="t('role.capability_locked')"
                class="pi pi-lock text-[10px] text-surface-400"
              />
              <i
                v-else-if="!cap.toggleable"
                v-tooltip.top="t('role.capability_readonly')"
                class="pi pi-eye text-[10px] text-surface-400"
              />
            </template>
          </span>
          <span class="mt-0.5 text-xs leading-snug text-surface-500 dark:text-surface-400">{{ cap.description }}</span>
        </span>
        <code
          v-if="cap.rule"
          v-tooltip.top="ruleTooltip(cap)"
          class="mt-0.5 min-w-0 max-w-[45%] truncate font-mono text-[11px] text-surface-300 transition-colors group-hover/cap:text-surface-500 dark:text-surface-600 dark:group-hover/cap:text-surface-400"
        >{{ ruleLabel(cap) }}</code>
      </label>
    </div>

    <!-- Nested groups (classes, then instances) -->
    <div
      v-if="group.groups?.length"
      class="mt-4 flex flex-col gap-6"
      :class="depth === 0 ? 'pl-1' : 'pl-4'"
    >
      <AccessCapabilityGroup
        v-for="sub in group.groups ?? []"
        :key="sub.key"
        :group="sub"
        :depth="depth + 1"
        :readonly="readonly"
        @add="(rules) => emit('add', rules)"
        @remove="(rules) => emit('remove', rules)"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n'

import type { Capability, CapabilityGroup } from '@core/sdk/client'

const { t } = useI18n()

const props = withDefaults(defineProps<{
  group: CapabilityGroup
  depth?: number
  readonly?: boolean
}>(), {
  depth: 0,
  readonly: false,
})

// Never disabled while the catalog is re-evaluated: a row's own box already shows its pending tick, so a click acts
// on the right state. Only `locked` can lag — a box a broad rule now covers stays tickable until the next evaluation
// lands, and ticking it merely writes a rule the broad one already grants.
const isDisabled = (cap: Capability) => props.readonly || !cap.toggleable || cap.locked

const emit = defineEmits<{
  add: [rules: string[]]
  remove: [rules: string[]]
}>()

// Two lists, two meanings. `companion_rules` is written and cleared with the row — a knowledge database
// owns its namespaces, and the grammar has no single form covering a node and its subtree, so that row
// needs both. `revoked_rules` is only ever cleared: an agent class does not own the profiles built from it,
// so ticking must never write `<class>.>`, while unticking still takes an old ceiling's copy of it. Each
// direction emits one payload because the parent writes them through a single `v-model`, which cannot
// absorb two writes in the same tick — the second would read a model value the first had not yet updated.
// The badge counts only what ticking grants; what unticking additionally takes is left to the tooltip,
// which also restates the badge in full because a long rule is truncated there.
const ruleLabel = (cap: Capability) =>
  cap.companion_rules?.length ? `${cap.rule} +${cap.companion_rules.length}` : cap.rule

const ruleTooltip = (cap: Capability) =>
  longTextTooltip([
    cap.rule,
    cap.companion_rules?.length ? t('role.capability_also_granted', { rules: cap.companion_rules.join(', ') }) : null,
    cap.revoked_rules?.length ? t('role.capability_also_cleared', { rules: cap.revoked_rules.join(', ') }) : null,
  ].filter(Boolean).join('\n'))

const onToggle = (cap: Capability, value: boolean) => {
  if (props.readonly || !cap.rule) return
  const granted = [cap.rule, ...(cap.companion_rules ?? [])]
  if (value) emit('add', granted)
  else emit('remove', [...granted, ...(cap.revoked_rules ?? [])])
}
</script>
