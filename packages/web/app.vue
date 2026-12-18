<template>
  <NuxtLayout>
    <NuxtPage />
    <Toast>
      <template #message="{ message }">
        <AppToastMessage :message="message" />
      </template>
    </Toast>
    <ConfirmDialog />
    <div
      v-if="homeResolving"
      class="fixed inset-0 z-50 flex items-center justify-center bg-white dark:bg-surface-900"
    >
      <ProgressSpinner />
    </div>
  </NuxtLayout>
</template>

<script setup lang="ts">
import 'primeicons/primeicons.css'
import 'gridstack/dist/gridstack.min.css'
import { client } from './sdk/client/client.gen'

const { getToken } = useAuth()
const { t, te, locale } = useI18n()
const localePath = useLocalePath()
const route = useRoute()
const toast = useToast()
useNotificationPoller()

// Overlay lives at the root, not the page: the home-redirect middleware
// redirects before any page mounts, so the page can't show it.
const homeResolving = useHomeResolving()
client.setConfig({
  baseURL: '/api/v1',
  auth: async () => {
    return await getToken()
  },
  onRequest: ({ options }) => {
    options.headers.set('lang', locale.value)
  },
  onResponseError: async ({ response }) => {
    console.error('API error', response.status, response._data?.detail)

    // Invalid or inaccessible tenant → redirect to tenant selection
    if (isTenantAccessLost(response.status, response._data?.detail)) {
      await navigateTo(localePath('/select-tenant'), { replace: true })
      return
    }

    // Suppress error toasts on pages without tenant context (login, select-tenant, callback)
    if (!route.params.tenant) return

    const statusKey = `http_error.code.${response.status}`
    toast.add({
      severity: 'error',
      summary: te(statusKey) ? t(statusKey) : t('http_error.unknown'),
      detail: apiErrorToastDetail(response._data?.detail, response.status, { t, te }),
      life: 10_000,
    })
  },
})
</script>
