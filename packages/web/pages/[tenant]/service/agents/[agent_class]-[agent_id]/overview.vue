<template>
  <StructuralColumn
    :title="agentInstance?.agent_config.name"
    close-route="/service/agents"
    :loading="agentInstanceIsLoading"
    size="large"
  >
    <div
      v-if="agentInstance"
      class="flex flex-col gap-12"
    >
      <span class="mb-4 block text-sm text-surface-500 [overflow-wrap:anywhere] dark:text-surface-400">
        {{ agentInstance.agent_config.description }}
      </span>
      <ScheduleAgentLink
        v-if="agentInstance.is_schedulable && schedulesAreOffered"
        :agent-class="agentInstance.agent_class"
        :agent-id="agentInstance.agent_id"
        class="-mt-10"
      />
      <Panel
        class="panel pt-5"
      >
        <div class="grid grid-cols-2 gap-4 xl:grid-cols-4">
          <div class="flex min-w-0 flex-col items-start gap-2">
            <span class="font-semibold">
              {{ t('agent.overview.name') }}
            </span>
            <Tag
              :value="agentInstance.agent_config.name"
              severity="secondary"
              class="max-w-full [overflow-wrap:anywhere]"
            />
          </div>
          <div class="flex min-w-0 flex-col items-start gap-2">
            <span class="font-semibold">
              {{ t('agent.overview.class') }}
            </span>
            <Tag
              :value="agentInstance.agent_class"
              severity="secondary"
            />
          </div>
          <div class="flex min-w-0 flex-col items-start gap-2">
            <span class="font-semibold">
              {{ t('agent.overview.agentId') }}
            </span>
            <Tag
              :value="agentInstance.agent_id"
              severity="secondary"
            />
          </div>
          <div class="flex min-w-0 flex-col items-start gap-2">
            <span class="font-semibold">
              {{ t('agent.overview.status') }}
            </span>
            <Tag
              :value="agentInstance.is_online ? t('agent.overview.online') : t('agent.overview.offline')"
              :severity="agentInstance.is_online ? 'success' : 'error' "
            />
          </div>
        </div>
      </Panel>
      <EventStatistics
        v-model="timeRange"
        :charts="charts"
      />
    </div>
  </StructuralColumn>
</template>

<script setup lang="ts">
const { agentInstance, agentInstanceIsLoading } = useAgentInstance()
const { t } = useI18n()
const { timeRange, charts } = useBasicEventStatistics()
const { suite } = useSuite()

const schedulesAreOffered = computed(() => suite.value?.services.some(service => service.path === '/service/schedules') ?? false)
</script>

<style scoped>
.panel :deep(.p-panel-header) {
  padding: 0 !important;
}
</style>
