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
      :header="t('tenant_admin.access_rules_transfer.preview_title', { file: fileName })"
      class="w-full max-w-2xl"
      @hide="reset"
    >
      <div class="flex flex-col gap-4">
        <Message
          v-if="errorMessage"
          severity="error"
          :closable="false"
          data-testid="access-rules-error"
        >
          {{ errorMessage }}
        </Message>

        <template v-if="preview">
          <div
            v-if="preview.overlaps_existing"
            class="flex flex-col gap-2"
          >
            <p class="text-sm">
              {{ t('tenant_admin.access_rules_transfer.mode_question') }}
            </p>
            <SelectButton
              v-model="mode"
              :options="modeOptions"
              option-label="label"
              option-value="value"
              :allow-empty="false"
              @change="loadPreview"
            />
          </div>

          <p
            v-if="!hasChanges"
            class="text-sm text-surface-500"
          >
            {{ t('tenant_admin.access_rules_transfer.no_changes') }}
          </p>

          <TenantAdminAccessRulesChangeRow
            v-if="preview.tenant_rules_added?.length || preview.tenant_rules_removed?.length"
            :label="t('tenant_admin.access_rules_transfer.tenant_rules')"
            :added="preview.tenant_rules_added ?? []"
            :removed="preview.tenant_rules_removed ?? []"
          />
          <TenantAdminAccessRulesChangeRow
            v-for="change in preview.role_changes"
            :key="change.name"
            :label="change.is_new
              ? t('tenant_admin.access_rules_transfer.new_role', { name: change.name })
              : t('tenant_admin.access_rules_transfer.changed_role', { name: change.name })"
            :added="change.rules_added ?? []"
            :removed="change.rules_removed ?? []"
            :description="change.description ?? undefined"
          />

          <p
            v-if="preview.untouched_roles?.length"
            class="text-xs text-surface-500 dark:text-surface-400"
          >
            {{ t('tenant_admin.access_rules_transfer.untouched_roles', { roles: preview.untouched_roles.join(', ') }) }}
          </p>
        </template>
      </div>

      <template #footer>
        <Button
          :label="t('tenant_admin.access_rules_transfer.cancel')"
          severity="secondary"
          text
          data-testid="access-rules-cancel"
          @click="dialogOpen = false"
        />
        <Button
          :label="t('tenant_admin.access_rules_transfer.apply')"
          icon="pi pi-check"
          :loading="isImporting"
          :disabled="!preview || !hasChanges || isPreviewing || preview.mode !== mode"
          data-testid="access-rules-apply"
          @click="applyImport"
        />
      </template>
    </Dialog>
  </div>
</template>

<script setup lang="ts">
import type { AccessRulesImportMode, AccessRulesImportPreview } from '~/sdk/client'

const props = defineProps<{ tenantId: string }>()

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
const mode = ref<AccessRulesImportMode>('add')
const preview = ref<AccessRulesImportPreview | null>(null)
const errorMessage = ref<string | null>(null)

const modeOptions = computed(() => [
  { label: t('tenant_admin.access_rules_transfer.mode_add'), value: 'add' },
  { label: t('tenant_admin.access_rules_transfer.mode_replace'), value: 'replace' },
])

const hasChanges = computed(() => Boolean(
  preview.value?.tenant_rules_added?.length
  || preview.value?.tenant_rules_removed?.length
  || preview.value?.role_changes?.length,
))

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
  fileName.value = file.name
  content.value = await file.text()
  mode.value = 'add'
  dialogOpen.value = true
  await loadPreview()
}

// Switching the mode quickly, or closing the dialog, can leave an older preview in flight; only the latest may land.
let previewRequest = 0

const loadPreview = async () => {
  const request = ++previewRequest
  errorMessage.value = null
  try {
    const result = await previewAccessRulesImport({ tenantId: props.tenantId, data: { content: content.value, mode: mode.value } })
    if (request === previewRequest) preview.value = result
  }
  catch (error) {
    if (request !== previewRequest) return
    preview.value = null
    errorMessage.value = describeError(error, t('tenant_admin.access_rules_transfer.preview_error'))
  }
}

const applyImport = async () => {
  try {
    await importAccessRules({ tenantId: props.tenantId, data: { content: content.value, mode: mode.value } })
    dialogOpen.value = false
    toast.add({ severity: 'success', summary: t('tenant_admin.access_rules_transfer.imported'), life: 3000 })
  }
  catch (error) {
    errorMessage.value = describeError(error, t('tenant_admin.access_rules_transfer.preview_error'))
  }
}

const reset = () => {
  previewRequest++
  preview.value = null
  errorMessage.value = null
  content.value = ''
}
</script>
