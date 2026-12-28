<template>
  <div class="flex flex-col gap-2">
    <p class="text-xs text-surface-500 dark:text-surface-400">
      {{ t('tenant_admin.access_rules_transfer.title') }}
    </p>
    <div class="flex flex-wrap gap-2">
      <Button
        :label="t('tenant_admin.access_rules_transfer.export')"
        icon="pi pi-download"
        severity="secondary"
        :loading="isExporting"
        data-testid="access-rules-export"
        @click="exportFile"
      />
      <Button
        :label="t('tenant_admin.access_rules_transfer.import')"
        icon="pi pi-upload"
        severity="secondary"
        data-testid="access-rules-import"
        @click="fileInput?.click()"
      />
      <input
        ref="fileInput"
        type="file"
        accept=".yaml,.yml,.txt,text/plain,application/yaml"
        class="hidden"
        :aria-label="t('tenant_admin.access_rules_transfer.import')"
        @change="readFile"
      >
    </div>

    <Dialog
      v-model:visible="dialogOpen"
      modal
      :header="t('tenant_admin.access_rules_transfer.import')"
      class="w-full max-w-5xl"
      content-class="flex flex-col"
      :closable="!isImporting"
      :close-on-escape="!isImporting"
      @hide="reset"
    >
      <div class="flex flex-col gap-5 lg:min-h-0">
        <div class="grid shrink-0 gap-2 md:grid-cols-[minmax(0,1fr)_2.5rem_minmax(0,1fr)]">
          <div class="flex min-w-0 items-center gap-3 rounded-lg border border-surface-200 px-4 py-3 dark:border-surface-700">
            <i
              class="pi pi-file"
              aria-hidden="true"
            />
            <div class="min-w-0">
              <p class="text-xs text-surface-500 dark:text-surface-400">
                {{ t('tenant_admin.access_rules_transfer.source') }}
              </p>
              <p class="break-words font-semibold">
                {{ sourceName }}
              </p>
            </div>
          </div>
          <i
            class="pi pi-arrow-down place-self-center md:!hidden"
            aria-hidden="true"
          />
          <i
            class="pi pi-arrow-right !hidden place-self-center md:!block"
            aria-hidden="true"
          />
          <div class="flex min-w-0 items-center gap-3 rounded-lg border border-surface-300 bg-surface-100 px-4 py-3 dark:border-surface-600 dark:bg-surface-800">
            <i
              class="pi pi-building"
              aria-hidden="true"
            />
            <div class="min-w-0">
              <p class="text-xs text-surface-500 dark:text-surface-400">
                {{ t('tenant_admin.access_rules_transfer.destination') }}
              </p>
              <p class="break-words font-semibold">
                {{ tenantName }}
              </p>
            </div>
          </div>
        </div>

        <Message
          v-if="errorMessage"
          severity="error"
          :closable="false"
          data-testid="access-rules-error"
        >
          {{ errorMessage }}
        </Message>

        <div
          v-if="notice"
          class="flex flex-col items-center gap-1 py-12 text-center"
          role="status"
          data-testid="access-rules-notice"
        >
          <p class="font-semibold">
            {{ notice.title }}
          </p>
          <p class="text-sm text-surface-500 dark:text-surface-400">
            {{ notice.text }}
          </p>
        </div>
        <template v-else-if="records.length">
          <Message
            v-if="!hasDifferences"
            severity="secondary"
            :closable="false"
          >
            {{ t('tenant_admin.access_rules_transfer.already_matches', { tenant: tenantName }) }}
          </Message>
          <TenantAdminAccessRulesReview
            :key="previewFingerprint ?? ''"
            :records="records"
            :draft="draft"
            :source-name="sourceName"
            :destination-name="tenantName"
            @pick="(key, picked) => picks[key] = picked"
          />
        </template>
      </div>

      <template #footer>
        <Button
          :label="importedTotals ? t('tenant_admin.access_rules_transfer.close') : t('tenant_admin.access_rules_transfer.cancel')"
          severity="secondary"
          text
          :disabled="isImporting"
          data-testid="access-rules-cancel"
          @click="dialogOpen = false"
        />
        <Button
          v-if="needsAnotherFile"
          :label="t('tenant_admin.access_rules_transfer.choose_another')"
          data-testid="access-rules-choose-another"
          @click="fileInput?.click()"
        />
        <Button
          v-else-if="!importedTotals"
          :label="t('tenant_admin.access_rules_transfer.apply')"
          :loading="isImporting"
          :disabled="!draft.changesAnything || isPreviewing"
          data-testid="access-rules-apply"
          @click="applyImport"
        />
      </template>
    </Dialog>
  </div>
</template>

<script setup lang="ts">
import type { AccessRulesRecord } from '~/sdk/client'

import { AccessRulesImportDraft, type AccessRulesImportTotals, type AccessRulesPicks } from '~/utils/accessRulesImportDraft'

const props = defineProps<{ tenantId: string, tenantName: string }>()

const { t } = useI18n()
const toast = useToast()
const describeError = useOpenwebuiModError()
const { exportAccessRules, isExporting } = useExportAccessRules()
const { previewAccessRulesImport, isPreviewing } = usePreviewAccessRulesImport()
const { importAccessRules, isImporting } = useImportAccessRules()

const fileInput = ref<HTMLInputElement | null>(null)
const dialogOpen = ref(false)
const fileName = ref('')
const content = ref('')
const sourceTenantName = ref<string | null>(null)
const records = ref<AccessRulesRecord[]>([])
const previewFingerprint = ref<string | null>(null)
const picks = ref<AccessRulesPicks>({})
const importedTotals = ref<AccessRulesImportTotals | null>(null)
const errorMessage = ref<string | null>(null)

const draft = computed(() => new AccessRulesImportDraft(records.value, picks.value))
const sourceName = computed(() => sourceTenantName.value ?? fileName.value)
const hasDifferences = computed(() => records.value.some(record => record.status === 'new' || record.status === 'differs'))
const fileIsEmpty = computed(() => records.value.length > 0 && records.value.every(record => record.status === 'not_in_file'))
const needsAnotherFile = computed(() => !importedTotals.value && !isPreviewing.value && (fileIsEmpty.value || !records.value.length))

const describeTotals = (totals: AccessRulesImportTotals): string => [
  totals.addedRoles && t('tenant_admin.access_rules_transfer.result.added_roles', totals.addedRoles),
  totals.addedRules && t('tenant_admin.access_rules_transfer.result.added_rules', totals.addedRules),
  totals.removedRules && t('tenant_admin.access_rules_transfer.result.removed_rules', totals.removedRules),
].filter(Boolean).join(', ')

const notice = computed(() => {
  if (importedTotals.value) {
    return {
      title: t('tenant_admin.access_rules_transfer.imported', { tenant: props.tenantName }),
      text: describeTotals(importedTotals.value),
    }
  }
  if (fileIsEmpty.value) {
    return {
      title: t('tenant_admin.access_rules_transfer.empty_file'),
      text: t('tenant_admin.access_rules_transfer.nothing_changed', { tenant: props.tenantName }),
    }
  }
  return isPreviewing.value && !records.value.length
    ? { title: t('tenant_admin.access_rules_transfer.reading'), text: '' }
    : null
})

const exportFile = async () => {
  try {
    await exportAccessRules(props.tenantId)
  }
  catch (error) {
    toast.add({ severity: 'error', summary: describeError(error, t('tenant_admin.access_rules_transfer.export_error')), life: 5000 })
  }
}

const readFile = async (event: Event) => {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  reset()
  fileName.value = file.name
  content.value = await file.text()
  dialogOpen.value = true
  await loadPreview()
}

// Closing the dialog can leave a preview in flight; only the latest request may fill it.
let previewRequest = 0

const loadPreview = async () => {
  const request = ++previewRequest
  errorMessage.value = null
  try {
    const preview = await previewAccessRulesImport({ tenantId: props.tenantId, content: content.value })
    if (request !== previewRequest) return
    sourceTenantName.value = preview.source_tenant_name ?? null
    records.value = preview.records ?? []
    previewFingerprint.value = preview.fingerprint ?? null
  }
  catch (error) {
    if (request !== previewRequest) return
    records.value = []
    errorMessage.value = describeError(error, t('tenant_admin.access_rules_transfer.preview_error'))
  }
}

const applyImport = async () => {
  const totals = draft.value.totals
  try {
    await importAccessRules({
      tenantId: props.tenantId,
      data: { content: content.value, ...draft.value.request, preview_fingerprint: previewFingerprint.value },
    })
    importedTotals.value = totals
  }
  catch (error) {
    const message = describeError(error, t('tenant_admin.access_rules_transfer.import_error'))
    await loadPreview()
    errorMessage.value = message
  }
}

const reset = () => {
  previewRequest++
  sourceTenantName.value = null
  records.value = []
  previewFingerprint.value = null
  picks.value = {}
  importedTotals.value = null
  errorMessage.value = null
  content.value = ''
}
</script>
