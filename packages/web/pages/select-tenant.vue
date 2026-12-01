<template>
  <div class="flex h-screen items-center justify-center">
    <div class="w-full max-w-2xl px-4">
      <h1 class="mb-2 text-center text-2xl font-bold">
        {{ t('tenant.select_title') }}
      </h1>
      <p class="mb-8 text-center text-muted-color">
        {{ t('tenant.select_description') }}
      </p>

      <div
        v-if="tenantsAreLoading"
        class="flex justify-center"
      >
        <AppLoader :size="48" />
      </div>

      <div
        v-else
        class="grid grid-cols-1 gap-4 md:grid-cols-2"
      >
        <Card
          v-for="tenant in tenants"
          :key="tenant.id"
          class="cursor-pointer border border-transparent hover:border-primary-200 dark:hover:border-primary-700"
          @click="selectTenant(tenant)"
        >
          <template #title>
            {{ tenant.name }}
          </template>
          <template #content>
            <p class="text-sm text-muted-color">
              {{ tenant.description }}
            </p>
          </template>
        </Card>

        <Card
          v-if="isSysAdmin"
          class="cursor-pointer border border-dashed border-surface-300 hover:border-primary-200 dark:border-surface-600 dark:hover:border-primary-700"
          @click="enterSysAdmin"
        >
          <template #title>
            <div class="flex items-center gap-2">
              <i class="pi pi-cog text-primary" />
              {{ t('tenant.administration_title') }}
            </div>
          </template>
          <template #content>
            <p class="text-sm text-muted-color">
              {{ t('tenant.administration_description') }}
            </p>
          </template>
        </Card>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { setMyActiveTenant } from '@core/sdk/client'

import type { TenantMembershipDto } from '@core/sdk/client'

definePageMeta({ layout: 'anonymous' })

// No tenant is chosen yet, so the page shows the instance's own branding, as the login page does.
const { defaultBranding } = useDefaultBranding()
useApplyBranding(defaultBranding)

const { t } = useI18n()
const localePath = useLocalePath()
const { tenants, tenantsAreLoading, isSysAdmin } = useTenantMemberships()
const { enterSysadmin: enterSysAdmin } = useSysadminNavigation()

async function selectTenant(tenant: TenantMembershipDto) {
  await setMyActiveTenant({ composable: '$fetch', body: { tenant_id: tenant.id } })
  await navigateTo(localePath(`/${tenant.id}/service/openai`), { replace: true })
}
</script>
