<template>
  <div
    class="flex cursor-pointer flex-col gap-3 rounded-xl border border-surface-200 p-4 hover:bg-surface-100 dark:border-surface-800 hover:dark:bg-surface-800"
    :class="{ 'bg-surface-100 dark:bg-surface-800': isActive }"
    @click="emit('click', agent)"
  >
    <div class="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
      <div class="flex min-w-0 flex-1 basis-48 items-center justify-start gap-2">
        <div class="flex shrink-0 items-center justify-center rounded-full bg-white p-3 dark:bg-surface-900">
          <Icon
            :name="agent.agent_config.icon"
            size="1.5em"
          />
        </div>
        <div class="min-w-0">
          <h3
            v-tooltip.top="agent?.agent_config.name"
            class="truncate font-semibold opacity-80"
          >
            {{ agent?.agent_config.name }}
          </h3>
          <p class="truncate text-xs font-light opacity-70">
            {{ agent.agent_class }} / {{ agent.agent_id }}
          </p>
        </div>
      </div>
      <div class="flex shrink-0 items-center gap-2">
        <Tag
          v-if="agent.is_online"
          severity="success"
          :value="t('agent.list.online')"
        />
        <Tag
          v-else
          severity="danger"
          :value="t('agent.list.offline')"
        />
        <Button
          v-tooltip.top="t('agent.list.clone')"
          icon="pi pi-clone"
          severity="secondary"
          text
          rounded
          size="small"
          @click.stop="emit('clone', agent)"
        />
        <Button
          v-tooltip.top="t('agent.export.button')"
          icon="pi pi-file-export"
          severity="secondary"
          text
          rounded
          size="small"
          @click.stop="exportAgentInstance(agent)"
        />
        <Button
          v-if="showDelete"
          icon="pi pi-trash"
          severity="secondary"
          text
          rounded
          size="small"
          :loading="isDeleting"
          @click.stop="confirmDelete"
        />
      </div>
    </div>
    <div>
      <span class="line-clamp-3 text-xs [overflow-wrap:anywhere]">
        {{ agent.agent_config.description }}
      </span>
      <div class="pt-2">
        <Tag
          v-if="agent.is_conversational"
          :value="t('agent.can_chat')"
          severity="secondary"
          icon="pi pi-comments"
        />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { AgentInstanceListItemDto } from '@core/sdk/client'

const props = withDefaults(defineProps<{
  agent: AgentInstanceListItemDto
  showDelete?: boolean
}>(), {
  showDelete: true,
})

const emit = defineEmits<{
  deleted: [agentClass: string, agentId: string]
  click: [agent: AgentInstanceListItemDto]
  clone: [agent: AgentInstanceListItemDto]
}>()

const route = useRoute()
const { t } = useI18n()
const toast = useToast()
const confirm = useConfirm()
const tenantPath = useTenantPath()
const { tenantId } = useTenant()
const { deleteAgentInstance, isDeleting } = useDeleteAgentInstance()
const { exportAgentInstance } = useExportAgentInstance()

const isActive = computed(() => {
  return route.params.agent_id === props.agent.agent_id && route.params.agent_class === props.agent.agent_class
})

function confirmDelete() {
  confirm.require({
    message: t('agent.delete.confirmMessage'),
    header: t('agent.delete.title'),
    icon: 'pi pi-exclamation-triangle',
    rejectLabel: t('agent.create.cancel'),
    acceptLabel: t('agent.delete.button'),
    acceptClass: 'p-button-danger',
    accept: handleDelete,
  })
}

async function handleDelete() {
  try {
    // When the deleted agent's own detail page is open, leave it first: the delete invalidates the
    // instance query, and a still-mounted detail page would refetch the now-missing agent and raise
    // a 404 error toast. Navigating away deactivates that query so it is only marked stale, not refetched.
    if (isActive.value) {
      await navigateTo(tenantPath('/service/agents'))
    }

    await deleteAgentInstance({
      agentClass: props.agent.agent_class,
      agentId: props.agent.agent_id,
      tenantId: tenantId.value!,
    })

    toast.add({
      severity: 'success',
      summary: t('agent.delete.success'),
      life: 3000,
    })

    emit('deleted', props.agent.agent_class, props.agent.agent_id)
  }
  catch (error) {
    console.error('Failed to delete agent:', error)
    toast.add({
      severity: 'error',
      summary: t('agent.delete.error'),
      detail: error instanceof Error ? error.message : String(error),
      life: 5000,
    })
  }
}
</script>
