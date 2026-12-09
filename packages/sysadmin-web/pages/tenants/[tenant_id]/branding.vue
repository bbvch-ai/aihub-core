<template>
  <StructuralColumn
    :title="t('tenant_admin.branding.title')"
    :loading="brandingIsLoading"
    size="normal"
  >
    <TenantAdminLoadError
      v-if="brandingError"
      :error="brandingError"
      :tenant-id="tenantId"
    />
    <form
      v-else-if="draft && branding"
      class="flex flex-col gap-6"
      @submit.prevent="saveBranding"
    >
      <div class="grid gap-8 lg:grid-cols-2">
        <TenantAdminBrandingEdit
          v-model="draft"
          :saved="branding"
        />
        <TenantAdminBrandingPreview
          :draft="draft"
          :saved="branding"
        />
      </div>
      <Message
        severity="secondary"
        size="small"
        :closable="false"
      >
        {{ t('tenant_admin.branding.where_it_shows') }}
      </Message>
      <Message
        v-if="saveFailed"
        severity="error"
        :closable="false"
      >
        {{ t('tenant_admin.branding.save_error') }}
      </Message>
      <div class="flex flex-wrap justify-between gap-2">
        <Button
          type="button"
          :label="t('tenant_admin.branding.reset_to_default')"
          icon="pi pi-replay"
          severity="secondary"
          variant="text"
          :disabled="isSaving || brandingDraftIsPlatformDefault(draft, branding)"
          @click="draft = platformDefaultDraft(branding)"
        />
        <div class="flex gap-2">
          <Button
            type="button"
            :label="t('tenant_admin.branding.discard')"
            severity="secondary"
            :disabled="isSaving || !hasChanges"
            @click="draft = brandingDraftFrom(branding)"
          />
          <Button
            type="submit"
            :label="t('tenant_admin.save')"
            icon="pi pi-save"
            :loading="isSaving"
            :disabled="isSaving || !hasChanges || !brandingDraftIsValid(draft)"
          />
        </div>
      </div>
    </form>
  </StructuralColumn>
</template>

<script setup lang="ts">
import type { TenantResponse } from '~/sdk/client'
import type { TenantBrandingDraft } from '~/utils/tenantBrandingDraft'

definePageMeta({ layout: 'sysadmin' })

const route = useRoute()
const router = useRouter()
const localePath = useLocalePath()
const { t } = useI18n()
const toast = useToast()

const tenantId = computed(() => route.params.tenant_id as string)

const { tenants, tenantsAreLoading } = useTenantAdminList()
const { branding, brandingIsLoading, brandingError } = useAdminTenantBranding(tenantId)
const { saveTenantBranding, isSaving } = useSaveTenantBranding()

// An orphaned tenant's branding can be read but not changed, so, like its overview, the page is not offered.
watch([tenants, tenantsAreLoading], ([currentTenants, loading]) => {
  if (loading) return
  const tenant = currentTenants?.find((candidate: TenantResponse) => candidate.id === tenantId.value)
  if (!tenant || tenant.state === 'orphaned') router.push(localePath('/tenants'))
}, { immediate: true })

const draft = ref<TenantBrandingDraft | null>(null)
const saveFailed = ref(false)

// The draft starts from the saved branding once per tenant. A later refetch, including the one after a refused save,
// only moves what the draft is compared with, so nothing typed or chosen is lost.
let draftTenantId: string | undefined
watch(branding, (saved) => {
  if (!saved || draftTenantId === tenantId.value) return
  draft.value = brandingDraftFrom(saved)
  draftTenantId = tenantId.value
  saveFailed.value = false
}, { immediate: true })

const hasChanges = computed(() => Boolean(draft.value && branding.value && brandingDraftDiffers(draft.value, branding.value)))

const saveBranding = async () => {
  if (!draft.value || !hasChanges.value || !brandingDraftIsValid(draft.value) || isSaving.value) return
  saveFailed.value = false
  try {
    draft.value = brandingDraftFrom(await saveTenantBranding({ tenantId: tenantId.value, draft: draft.value }))
    toast.add({
      severity: 'success',
      summary: t('tenant_admin.branding.saved.summary'),
      detail: t('tenant_admin.branding.saved.detail'),
      life: 3000,
    })
  }
  catch {
    saveFailed.value = true
  }
}
</script>
