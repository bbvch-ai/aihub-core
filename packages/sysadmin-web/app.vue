<template>
  <NuxtLayout>
    <NuxtPage />
    <Toast />
    <ConfirmDialog />
  </NuxtLayout>
</template>

<script setup lang="ts">
import 'primeicons/primeicons.css'

import { client } from './sdk/client/client.gen'

const { t } = useI18n()
const toast = useToast()

client.setConfig({
  onResponseError: async ({ response }) => {
    console.error('Sysadmin API error', response.status, response._data?.detail)

    // Route middleware handles role gating; response errors only show a toast.
    const rawDetail = response._data?.detail
    const message = typeof rawDetail === 'object' && rawDetail?.message
      ? rawDetail.message
      : rawDetail
    toast.add({
      severity: 'error',
      summary: t(`http_error.code.${response.status}`),
      detail: message,
      life: 10_000,
    })
  },
})
</script>
