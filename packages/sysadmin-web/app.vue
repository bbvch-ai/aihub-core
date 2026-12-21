<template>
  <NuxtLayout>
    <NuxtPage />
    <Toast>
      <template #message="{ message }">
        <AppToastMessage :message="message" />
      </template>
    </Toast>
    <ConfirmDialog />
  </NuxtLayout>
</template>

<script setup lang="ts">
import 'primeicons/primeicons.css'

import { client } from './sdk/client/client.gen'

const { t, te } = useI18n()
const toast = useToast()

client.setConfig({
  onResponseError: async ({ response }) => {
    console.error('Sysadmin API error', response.status, response._data?.detail)

    // Route middleware handles role gating; response errors only show a toast.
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
