<template>
  <span
    class="flex items-center gap-2 text-sm font-medium lg:whitespace-nowrap"
    :class="muted ? 'text-surface-500 dark:text-surface-400' : look.color"
  >
    <i
      :class="look.icon"
      aria-hidden="true"
    />
    {{ t(`tenant_admin.access_rules_transfer.presence.${state}`) }}
  </span>
</template>

<script setup lang="ts">
export type AccessRulesPresenceState = 'present' | 'missing' | 'not_in_file'

const LOOKS: Record<AccessRulesPresenceState, { icon: string, color: string }> = {
  present: { icon: 'pi pi-check-circle', color: 'text-green-700 dark:text-green-300' },
  missing: { icon: 'pi pi-minus-circle', color: 'text-orange-700 dark:text-orange-300' },
  not_in_file: { icon: 'pi pi-minus-circle', color: 'text-surface-500 dark:text-surface-400' },
}

const props = defineProps<{ state: AccessRulesPresenceState, muted?: boolean }>()

const { t } = useI18n()
const look = computed(() => LOOKS[props.state])
</script>
