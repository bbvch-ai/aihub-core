<template>
  <StructuralScreen>
    <StructuralColumn
      v-if="!isTemplatesRoute"
      :title="t('agent.title')"
      :loading="isLoading"
      size="large"
    >
      <div class="flex justify-between">
        <SelectButton
          :model-value="activeNavItem"
          :options="navItems"
          data-key="key"
          option-label="name"
          size="small"
          @update:model-value="toNavItem"
        />
        <div class="flex items-center gap-4">
          <Button
            icon="pi pi-file-import"
            severity="secondary"
            :label="t('agent.import.button')"
            @click="triggerImport"
          />
          <Select
            v-model="agentClass"
            :options="agentClassOptions"
            option-label="label"
            option-value="value"
            :aria-label="t('agent.list.filter.type_placeholder')"
            :placeholder="t('agent.list.filter.type_placeholder')"
            show-clear
            class="w-52"
          />
          <Select
            v-model="status"
            :options="statusOptions"
            option-label="label"
            option-value="value"
            :aria-label="t('agent.list.filter.status_placeholder')"
            :placeholder="t('agent.list.filter.status_placeholder')"
            show-clear
            class="w-52"
          />
          <InputText
            v-model="searchQuery"
            :placeholder="t('agent.list.search_placeholder')"
            class="w-80"
          />
          <input
            ref="fileInput"
            type="file"
            accept="application/json,.json"
            :aria-label="t('agent.import.button')"
            class="hidden"
            @change="handleFileSelected"
          >
        </div>
      </div>
      <div class="flex flex-col gap-8 pt-4">
        <div
          v-for="group in groupedAgents"
          :key="group.agentClass"
        >
          <div
            v-if="(group.instances.length > 0 || (group.isAvailable && !hasActiveFilters)) && !showNoResults"
            class="pb-4"
          >
            <div class="flex items-center gap-2 pb-2">
              <Icon
                :name="group.icon"
                size="2em"
                class="text-surface-500"
              />
              <span class="text-lg font-medium">{{ group.name }}</span>
              <Button
                v-if="group.networkGraph"
                v-tooltip.top="t('agent.workflow.view_tooltip')"
                severity="secondary"
                text
                rounded
                size="small"
                @click="openWorkflowModal(group)"
              >
                <Icon
                  name="mage:arrows-all-direction-2"
                  size="1.25em"
                />
              </Button>
            </div>
            <span
              v-if="group.description"
              class="pb-2 text-xs text-surface-500"
            >
              {{ group.description }}
            </span>
          </div>
          <div class="grid grid-cols-3 gap-4">
            <AgentCard
              v-for="agent in group.instances"
              :key="`${agent.agent_class}-${agent.agent_id}`"
              :agent="agent"
              @click="() => toAgent(agent)"
              @clone="handleClone"
            />
            <AgentEmptyCard
              v-if="group.isAvailable && !hasActiveFilters"
              @add="openCreateModal(group.agentClass)"
            />
          </div>
        </div>
        <div
          v-if="showNoResults"
          class="mb-28 flex items-center justify-center text-surface-500"
        >
          <span class="text-xl">{{ t('agent.list.no_results') }}</span>
        </div>
      </div>
      <Paginator
        v-if="totalAgentInstances > 0"
        class="mt-4"
        :rows="pageSize"
        :total-records="totalAgentInstances"
        :rows-per-page-options="[10, 20, 50, 100]"
        :first="(currentPage - 1) * pageSize"
        template="FirstPageLink PrevPageLink CurrentPageReport NextPageLink LastPageLink RowsPerPageDropdown"
        current-page-report-template="Showing {first} to {last} of {totalRecords}"
        @page="onPageChange"
      />
      <AgentCreateModal
        v-model="createModalOpen"
        :initial-class="selectedClassForCreate"
        :initial-data="initialDataForCreate"
        @success="handleCreateSuccess"
      />
      <WorkflowModal
        v-model="workflowModalOpen"
        :graph-data="selectedGroupForWorkflow?.networkGraph"
        :header="selectedGroupForWorkflow ? `${t('agent.workflow.title')} — ${selectedGroupForWorkflow.name}` : undefined"
      />
    </StructuralColumn>

    <NuxtPage />
  </StructuralScreen>
</template>

<script setup lang="ts">
import { AgentConfigImportError } from '@core/composables/agent/useImportAgentInstance'
import { type AgentInstanceListItemDto, getAgentInstance, type WorkflowGraph } from '@core/sdk/client'

// Nuxt collects middleware from every matched record, so this guards the whole /service/agents subtree.
definePageMeta({ middleware: 'suite-app', suiteAppPath: '/service/agents' })

type AgentGroup = {
  agentClass: string
  name: string
  description: string
  icon: string
  instances: AgentInstanceListItemDto[]
  isAvailable: boolean
  networkGraph: WorkflowGraph | null
}

const router = useRouter()
const route = useRoute()
const tenantPath = useTenantPath()
const { tenantId } = useTenant()
const { t, locale } = useI18n()

const toast = useToast()

const {
  agentInstances,
  agentInstancesAreLoading,
  instanceCounts,
  totalAgentInstances,
  currentPage,
  pageSize,
  setPage,
  searchQuery,
  agentClass,
  status,
} = useAgentInstances()
const { agentClasses, agentClassesAreLoading } = useAgentClasses()
const { navItems, activeNavItem, toNavItem } = useAgentNavigation()
const { readAgentConfigFile } = useImportAgentInstance()

const isLoading = computed(() => agentInstancesAreLoading.value || agentClassesAreLoading.value)
const isTemplatesRoute = computed(() => route.path.includes('/service/agents/templates'))

const createModalOpen = ref(false)
const selectedClassForCreate = ref('')
const initialDataForCreate = ref<Record<string, unknown> | null>(null)

const fileInput = ref<HTMLInputElement | null>(null)

const workflowModalOpen = ref(false)
const selectedGroupForWorkflow = ref<AgentGroup | null>(null)

const agentClassOptions = computed(() => {
  if (!agentClasses.value) return []

  return agentClasses.value.map(c => ({
    label: c.name?.[locale.value] ?? c.agent_class,
    value: c.agent_class,
  }))
},
)

const statusOptions = computed(() => [
  { label: t('agent.list.filter.enabled'), value: 'enabled' },
  { label: t('agent.list.filter.disabled'), value: 'disabled' },
])

const hasActiveFilters = computed(() =>
  !!searchQuery.value || !!agentClass.value || !!status.value,
)

const hasVisibleInstances = computed(() =>
  groupedAgents.value.some(group => group.instances.length > 0),
)

const showNoResults = computed(() =>
  !hasVisibleInstances.value && hasActiveFilters.value,
)

const openWorkflowModal = (group: AgentGroup) => {
  selectedGroupForWorkflow.value = group
  workflowModalOpen.value = true
}

const openCreateModal = (agentClass: string) => {
  selectedClassForCreate.value = agentClass
  initialDataForCreate.value = null
  createModalOpen.value = true
}

// A stored secret reaches the client only as a mask bound to the profile it came from, so it cannot carry over
// into a new profile: clear it and ask for it again.
const withStoredSecretsCleared = (configuration: Record<string, unknown>): Record<string, unknown> => {
  const { configuration: cleared, clearedPaths } = withoutStoredSecrets(configuration)
  if (clearedPaths.length > 0) {
    toast.add({
      severity: 'warn',
      summary: t('agent.storedSecrets.title'),
      detail: t('agent.storedSecrets.detail', { fields: clearedPaths.join(', ') }),
      life: 10000,
    })
  }
  return cleared
}

// List items carry no configuration, so cloning loads the full instance first.
const handleClone = async (listed: AgentInstanceListItemDto) => {
  const agent = await getAgentInstance({
    composable: '$fetch',
    path: { tenant_id: tenantId.value!, agent_class: listed.agent_class, agent_id: listed.agent_id },
  })
  selectedClassForCreate.value = agent.agent_class
  initialDataForCreate.value = agent.configuration ? withStoredSecretsCleared(agent.configuration) : null
  createModalOpen.value = true
}

const onPageChange = (event: { first: number, rows: number }) =>
  setPage(Math.floor(event.first / event.rows) + 1, event.rows)

const triggerImport = () => fileInput.value?.click()

const handleFileSelected = async () => {
  const input = fileInput.value
  const file = input?.files?.[0]
  if (input) input.value = ''
  if (!file) return

  try {
    const exported = await readAgentConfigFile(file)

    const blueprintExists = agentClasses.value?.find(c => c.agent_class === exported.agentClass)
    if (!blueprintExists) {
      toast.add({
        severity: 'error',
        summary: t('agent.import.error.title'),
        detail: { reason: t('agent.import.error.blueprintNotFound', { agentClass: exported.agentClass }) },
        life: 5000,
      })
      return
    }

    const configuration: Record<string, unknown> = { ...exported.configuration, tenant_id: tenantId.value }

    const orgMemory = configuration.org_memory
    if (orgMemory && typeof orgMemory === 'object' && !Array.isArray(orgMemory)) {
      configuration.org_memory = { ...orgMemory, tenant_id: tenantId.value }
    }

    selectedClassForCreate.value = exported.agentClass
    initialDataForCreate.value = withStoredSecretsCleared(configuration)
    createModalOpen.value = true
  }
  catch (error) {
    const reason = error instanceof AgentConfigImportError ? error.reason : 'invalidStructure'
    toast.add({
      severity: 'error',
      summary: t('agent.import.error.title'),
      detail: { reason: t(`agent.import.error.${reason}`) },
      life: 5000,
    })
  }
}

const groupedAgents = computed<AgentGroup[]>(() => {
  const groups = new Map<string, AgentGroup>()

  const localeKey = locale.value as 'de' | 'en' | 'fr' | 'it'

  // First, add all available agent classes (even those without instances)
  if (agentClasses.value) {
    for (const classInfo of agentClasses.value) {
      groups.set(classInfo.agent_class, {
        agentClass: classInfo.agent_class,
        name: classInfo.name?.[localeKey] ?? classInfo.agent_class,
        description: classInfo.description?.[localeKey] ?? '',
        icon: classInfo.icon ?? 'meteor-icons:robot',
        instances: [],
        isAvailable: true,
        networkGraph: classInfo.network_graph ?? null,
      })
    }
  }

  // Then, add instances to their groups (or create groups for unavailable classes)
  if (agentInstances.value) {
    for (const agent of agentInstances.value) {
      const existing = groups.get(agent.agent_class)
      if (existing) {
        existing.instances.push(agent)
      }
      else {
        groups.set(agent.agent_class, {
          agentClass: agent.agent_class,
          name: agent.agent_class,
          description: '',
          icon: 'meteor-icons:robot',
          instances: [agent],
          isAvailable: false,
          networkGraph: null,
        })
      }
    }
  }

  // A class shows on the pages that hold its instances; one without any shows its create card on the first page.
  return Array.from(groups.values())
    .filter(group => group.instances.length > 0 || (currentPage.value === 1 && !instanceCounts.value[group.agentClass]))
    .sort((a, b) => a.agentClass.localeCompare(b.agentClass))
})

const toAgent = (agent: AgentInstanceListItemDto) => {
  router.push(tenantPath(`/service/agents/${agent.agent_class}-${agent.agent_id}/overview`))
}

const handleCreateSuccess = (agentClass: string, agentId: string) => {
  router.push(tenantPath(`/service/agents/${agentClass}-${agentId}/overview`))
}
</script>
