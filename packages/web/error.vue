<template>
  <div class="flex min-h-screen w-full flex-col items-center justify-center gap-6 bg-white px-4 text-center dark:bg-surface-900">
    <img
      :src="logoUrl"
      :alt="appTitle"
      class="h-[40px] max-w-[240px] object-contain"
    >
    <p class="text-6xl font-bold text-primary">
      {{ error.statusCode }}
    </p>
    <p class="max-w-md text-muted-color">
      {{ message }}
    </p>
    <Button
      :label="t('http_error.back_to_start')"
      @click="leaveErrorPage"
    />
  </div>
</template>

<script setup lang="ts">
import type { NuxtError } from '#app'

const props = defineProps<{ error: NuxtError }>()

const { t, te, locales } = useI18n()
const localePath = useLocalePath()
const route = useRoute()

// The tenant comes from the address itself, as an address that matches no page has no route params.
const addressTenantId = computed(() => {
  const [first, second] = route.path.split('/').filter(Boolean)
  return locales.value.some(entry => entry.code === first) ? second : first
})
const { tenants } = useTenantMemberships()
const belongsToAddressTenant = computed(() => tenants.value?.some(tenant => tenant.id === addressTenantId.value) ?? false)

// The address's tenant looks as its own pages do, at once from this tab's copy and then as fetched, so an address
// opened directly is branded too. Otherwise the look the user was just seeing; with nothing shown yet, the instance's.
// Without a tenant in the address the query's no-tenant entry is skipped: it may hold another screen's placeholder.
const { tenantBranding: addressTenantBranding } = useTenantBranding({
  tenantId: addressTenantId,
  enabled: belongsToAddressTenant,
})
const lastApplied = useLastAppliedBranding()
const { defaultBranding } = useDefaultBranding()
const { logoUrl, appTitle } = useApplyBranding(
  () => (addressTenantId.value ? addressTenantBranding.value : undefined) ?? lastApplied.value ?? defaultBranding.value,
)

const message = computed(() => {
  const key = `http_error.code.${props.error.statusCode}`
  return te(key) ? t(key) : t('http_error.code.500')
})

// Only a tenant the user belongs to is a start page; for anything else the home redirect picks one.
const startPath = computed(() =>
  belongsToAddressTenant.value ? localePath(`/${addressTenantId.value}/service/openai`) : localePath('/'),
)

function leaveErrorPage() {
  clearError({ redirect: startPath.value })
}
</script>
