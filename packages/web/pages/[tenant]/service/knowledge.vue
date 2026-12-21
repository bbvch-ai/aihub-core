<template>
  <StructuralScreen>
    <StructuralColumn
      :title="t('knowledge.title')"
      :loading="databasesAreLoading"
    >
      <div class="flex flex-col gap-12">
        <KnowledgeDatabaseEmptyCard @add="openNewDatabaseModal" />
        <div
          v-for="database in databases"
          :key="database.name"
        >
          <div class="flex items-center gap-2 pb-2 pl-2">
            <span class="text-sm font-medium">{{ database.display_name || capitalCase(database.name) }}</span>
            <i
              v-if="database.source"
              class="pi pi-sync text-surface-400 dark:text-surface-500"
              :title="t('knowledge.source.description', { name: sourceDisplayName(database.source) })"
            />
            <i
              v-else
              class="pi pi-lock-open text-surface-400 dark:text-surface-500"
              :title="t('knowledge.manual_management.description')"
            />
            <span class="text-xs text-surface-500 dark:text-surface-400">
              {{ t('knowledge.pipeline', { name: capitalCase(database.ingestor) }) }}
            </span>
            <Button
              v-if="database.deletable"
              v-tooltip.top="t('knowledge.source.edit')"
              icon="pi pi-cloud-download"
              rounded
              text
              size="small"
              severity="secondary"
              @click="openSourceModal(database)"
            />
            <i
              v-if="database.deletable && database.classification_requested_at"
              class="pi pi-clock text-surface-400 dark:text-surface-500"
              :title="t('knowledge.classification.pending', { date: formatRequestedAt(database.classification_requested_at) })"
            />
            <i
              v-if="database.deletable && !database.classification_requested_at && database.classification_failed_at"
              class="pi pi-exclamation-triangle text-orange-500"
              :title="t('knowledge.classification.failed', { date: formatRequestedAt(database.classification_failed_at) })"
            />
            <Button
              v-if="database.deletable && database.classification_available && !database.classification_requested_at"
              v-tooltip.top="t('knowledge.classification.request')"
              icon="pi pi-tags"
              rounded
              text
              size="small"
              severity="secondary"
              :disabled="isRequestingClassification"
              @click="confirmClassification(database)"
            />
            <Button
              v-if="database.deletable"
              v-tooltip.top="t('knowledge.delete_database')"
              icon="pi pi-trash"
              rounded
              text
              size="small"
              severity="danger"
              @click="openDeleteDatabaseModal(database)"
            />
          </div>
          <div class="grid grid-cols-2 gap-4 2xl:grid-cols-2">
            <KnowledgeNamespaceCard
              v-for="namespace in database.namespaces"
              :key="namespace.name"
              :namespace="namespace"
              :sourced="!!database.source"
              @click="toNamespace(database.name, namespace)"
              @upload="openUploadModal(database, namespace)"
              @edit="openEditNamespaceModal(database, namespace)"
              @delete="openDeleteNamespaceModal(database, namespace)"
            />
            <KnowledgeNamespaceEmptyCard
              v-if="!database.source"
              @add="openNewNamespaceModal(database.name)"
            />
            <!-- A source fills its database only on its daily scheduled sync, so a new one stays empty until then. -->
            <KnowledgeDatabaseAwaitingSyncCard
              v-else-if="!database.namespaces?.length"
              class="col-span-2"
            />
          </div>
        </div>
      </div>
    </StructuralColumn>
    <NuxtPage />

    <KnowledgeDocumentUploadModal
      v-model:visible="uploadModalVisible"
      :database="selectedDatabaseForUpload"
      :namespace="selectedNamespaceForUpload"
      :database-display-name="selectedDatabaseDisplayNameForUpload"
      :namespace-display-name="selectedNamespaceDisplayNameForUpload"
      @success="handleUploadSuccess"
    />

    <KnowledgeNamespaceCreateModal
      v-model="newNamespaceModalVisible"
      :databases="databases || []"
      :initial-database="selectedDatabaseForNewNamespace"
      @success="handleCreationSuccess"
    />

    <KnowledgeNamespaceEditModal
      v-model="editNamespaceModalVisible"
      :database="editingDatabase"
      :namespace="editingNamespace"
      @success="handleUpdateSuccess"
    />

    <KnowledgeDatabaseCreateModal
      v-model="newDatabaseModalVisible"
      @success="handleDatabaseCreationSuccess"
    />

    <KnowledgeDatabaseSourceModal
      v-model="sourceModalVisible"
      :database="selectedDatabaseForSource"
    />

    <KnowledgeDeleteConfirmModal
      v-model:visible="deleteModalVisible"
      :title="deleteTitle"
      :warning="deleteWarning"
      :expected-name="deleteExpectedName"
      :is-deleting="isDeleting"
      @confirm="handleConfirmDelete"
    />
  </StructuralScreen>
</template>

<script setup lang="ts">
import { capitalCase } from 'change-case'

import type { DatabaseDto, NamespaceDto } from '@core/sdk/client'

// Nuxt collects middleware from every matched record, so this guards the whole /service/knowledge subtree.
definePageMeta({ middleware: 'suite-app', suiteAppPath: '/service/knowledge' })

const route = useRoute()
const router = useRouter()
const tenantPath = useTenantPath()
const { t } = useI18n()
const toast = useToast()
const { tenantId } = useTenant()

const { databases, databasesAreLoading } = useDatabases()
const { sourcePipelines } = useSourcePipelines()

// The token is only a fallback, for a source whose pipeline is not announced (anymore).
const sourceDisplayName = (source: string) =>
  sourcePipelines.value?.find(pipeline => pipeline.name === source)?.display_name || capitalCase(source)

const { deleteDatabase, isDeleting: isDeletingDatabase } = useDeleteDatabase()
const { deleteNamespace, isDeleting: isDeletingNamespace } = useDeleteNamespace()

const uploadModalVisible = ref(false)
const selectedDatabaseForUpload = ref('')
const selectedNamespaceForUpload = ref('')
const selectedDatabaseDisplayNameForUpload = ref('')
const selectedNamespaceDisplayNameForUpload = ref('')

const newNamespaceModalVisible = ref(false)
const selectedDatabaseForNewNamespace = ref('')

const editNamespaceModalVisible = ref(false)
const editingDatabase = ref('')
const editingNamespace = ref<NamespaceDto | null>(null)

const newDatabaseModalVisible = ref(false)

const sourceModalVisible = ref(false)
const selectedDatabaseForSource = ref<DatabaseDto | null>(null)

const openSourceModal = (database: DatabaseDto) => {
  selectedDatabaseForSource.value = database
  sourceModalVisible.value = true
}

const confirm = useConfirm()
const { mutateAsync: requestDatabaseClassification, isLoading: isRequestingClassification }
  = useRequestClassification()

const formatRequestedAt = (requestedAt: Date) => useDateFormat(requestedAt, 'DD.MM.YYYY HH:mm').value

const confirmClassification = (database: DatabaseDto) => {
  confirm.require({
    header: t('knowledge.classification.confirm.header'),
    message: t('knowledge.classification.confirm.message', {
      name: database.display_name || capitalCase(database.name),
    }),
    icon: 'pi pi-tags',
    rejectLabel: t('common.actions.cancel'),
    acceptLabel: t('knowledge.classification.confirm.accept'),
    accept: () => requestClassificationOf(database.name),
  })
}

const requestClassificationOf = async (database: string) => {
  try {
    await requestDatabaseClassification({ database, tenantId: tenantId.value })
    toast.add({
      severity: 'success',
      summary: t('knowledge.classification.requested.summary'),
      detail: t('knowledge.classification.requested.detail'),
      life: 3000,
    })
  }
  catch {
    toast.add({
      severity: 'error',
      summary: t('knowledge.classification.error.summary'),
      detail: { reason: t('knowledge.classification.error.detail') },
      life: 5000,
    })
  }
}

const toNamespace = (database_name: string, namespace: NamespaceDto) => {
  router.push(tenantPath(`/service/knowledge/${database_name}/${namespace.name}`))
}

const openUploadModal = (database: DatabaseDto, namespace: NamespaceDto) => {
  selectedDatabaseForUpload.value = database.name
  selectedNamespaceForUpload.value = namespace.name
  selectedDatabaseDisplayNameForUpload.value = database.display_name || capitalCase(database.name)
  selectedNamespaceDisplayNameForUpload.value = namespace.display_name || capitalCase(namespace.name)
  uploadModalVisible.value = true
}

const handleUploadSuccess = (data: { files: File[], namespace: string, database: string }) => {
  uploadModalVisible.value = false
  router.push(tenantPath(`/service/knowledge/${data.database}/${data.namespace}`))
}

const openNewNamespaceModal = (databaseName: string) => {
  selectedDatabaseForNewNamespace.value = databaseName
  newNamespaceModalVisible.value = true
}

const handleCreationSuccess = (data: { database: string, namespace: string }) => {
  router.push(tenantPath(`/service/knowledge/${data.database}/${data.namespace}`))
}

const openEditNamespaceModal = (database: DatabaseDto, namespace: NamespaceDto) => {
  editingDatabase.value = database.name
  editingNamespace.value = namespace
  editNamespaceModalVisible.value = true
}

const handleUpdateSuccess = () => {
  editingNamespace.value = null
}

const openNewDatabaseModal = () => {
  newDatabaseModalVisible.value = true
}

const handleDatabaseCreationSuccess = () => {
  newDatabaseModalVisible.value = false
}

type PendingDeletion
  = | { type: 'database', database: string, name: string, count: number }
    | { type: 'namespace', database: string, namespace: string, name: string, count: number }

const deleteModalVisible = ref(false)
const pendingDeletion = ref<PendingDeletion | null>(null)

const isDeleting = computed(() => isDeletingDatabase.value || isDeletingNamespace.value)

const deleteExpectedName = computed(() => pendingDeletion.value?.name ?? '')

const deleteTitle = computed(() =>
  pendingDeletion.value?.type === 'database'
    ? t('knowledge.delete.database.title')
    : t('knowledge.delete.namespace.title'),
)

const deleteWarning = computed(() => {
  const pending = pendingDeletion.value
  if (!pending) return ''
  const params = { name: pending.name, count: pending.count }
  return pending.type === 'database'
    ? t('knowledge.delete.database.warning', params)
    : t('knowledge.delete.namespace.warning', params)
})

const documentCountFor = (database: DatabaseDto) =>
  (database.namespaces ?? []).reduce((sum, namespace) => sum + (namespace.number_of_documents ?? 0), 0)

const openDeleteDatabaseModal = (database: DatabaseDto) => {
  pendingDeletion.value = {
    type: 'database',
    database: database.name,
    name: database.name,
    count: documentCountFor(database),
  }
  deleteModalVisible.value = true
}

const openDeleteNamespaceModal = (database: DatabaseDto, namespace: NamespaceDto) => {
  pendingDeletion.value = {
    type: 'namespace',
    database: database.name,
    namespace: namespace.name,
    name: namespace.name,
    count: namespace.number_of_documents ?? 0,
  }
  deleteModalVisible.value = true
}

// The nested document route renders inside this page, so deleting what it points at leaves it mounted on a
// dead URL. Leave for the nearest surviving ancestor first: navigating deactivates the child's queries, so the
// delete's invalidation only marks them stale instead of refetching a resource the teardown job is purging.
// Both cases land on the database list — there is no /service/knowledge/[db] route.
const isViewingPendingDeletion = (pending: PendingDeletion) => {
  if (route.params.db !== pending.database) return false
  return pending.type === 'database' || route.params.namespace === pending.namespace
}

const handleConfirmDelete = async () => {
  const pending = pendingDeletion.value
  if (!pending) return

  try {
    if (isViewingPendingDeletion(pending)) {
      await router.push(tenantPath('/service/knowledge'))
    }

    if (pending.type === 'database') {
      await deleteDatabase({ tenantId: tenantId.value!, database: pending.database })
    }
    else {
      await deleteNamespace({ tenantId: tenantId.value!, database: pending.database, namespace: pending.namespace })
    }
    toast.add({
      severity: 'success',
      summary: t('knowledge.delete.scheduled.summary'),
      detail: t('knowledge.delete.scheduled.detail'),
      life: 4000,
    })
    deleteModalVisible.value = false
    pendingDeletion.value = null
  }
  catch {
    toast.add({
      severity: 'error',
      summary: t('knowledge.delete.error.summary'),
      detail: { reason: t('knowledge.delete.error.detail') },
      life: 4000,
    })
  }
}
</script>
