<template>
  <div class="flex flex-wrap items-center gap-3 text-sm">
    <i class="pi pi-calendar-clock text-surface-500" />
    <span v-if="count">{{ t('schedules.agent_link.some', { count }, count) }}</span>
    <NuxtLink
      :to="tenantPath('/service/schedules')"
      class="text-primary hover:underline"
    >
      {{ t('schedules.agent_link.manage') }}
    </NuxtLink>
  </div>
</template>

<script setup lang="ts">
// Mounted only for users the Schedules app is offered to, since only they may list schedules.
const props = defineProps<{ agentClass: string, agentId: string }>()

const { t } = useI18n()
const tenantPath = useTenantPath()
const { schedules } = useSchedules()

const count = computed(
  () => (schedules.value ?? []).filter(s => s.agent_class === props.agentClass && s.agent_id === props.agentId).length,
)
</script>
