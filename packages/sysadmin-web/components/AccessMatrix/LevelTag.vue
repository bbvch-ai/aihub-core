<template>
  <div class="flex items-center gap-1.5">
    <Tag
      :value="t(`tenant_admin.access_matrix.levels.${cell.level}`)"
      :severity="appearance.severity"
      :icon="appearance.icon"
    />
    <i
      v-if="closedGates.length"
      v-tooltip.top="{ value: limitedTooltip, showDelay: 0 }"
      class="pi pi-lock text-xs text-surface-500"
      :aria-label="limitedTooltip"
    />
  </div>
</template>

<script setup lang="ts">
import type { AccessMatrixCell, AccessMatrixLevel } from '~/sdk/client'

const props = defineProps<{
  cell: AccessMatrixCell
  gateLabels: Record<string, string>
}>()

const { t } = useI18n()

const APPEARANCE: Record<AccessMatrixLevel, { icon: string, severity: string }> = {
  none: { icon: 'pi pi-minus', severity: 'secondary' },
  user: { icon: 'pi pi-user', severity: 'info' },
  admin: { icon: 'pi pi-crown', severity: 'success' },
}

const appearance = computed(() => APPEARANCE[props.cell.level])

const closedGates = computed(() => props.cell.closed_gates ?? [])

const limitedTooltip = computed(() => t('tenant_admin.access_matrix.cell.limited_by_service', {
  granted: t(`tenant_admin.access_matrix.levels.${props.cell.rule_level}`),
  services: closedGates.value.map(gate => props.gateLabels[gate] ?? gate).join(', '),
}))
</script>
