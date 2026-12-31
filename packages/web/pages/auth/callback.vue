<template>
  <div class="flex min-h-screen items-center justify-center bg-zinc-900 text-white">
    <div
      v-if="loading"
      class="text-center"
    >
      <h1 class="mb-4 text-2xl">
        {{ t('auth.callback.loggingIn') }}
      </h1>
      <div class="mx-auto size-12 animate-spin rounded-full border-y-2 border-white" />
    </div>

    <div
      v-else-if="error"
      class="text-center"
    >
      <h1 class="mb-4 text-2xl text-red-500">
        {{ t('auth.callback.loginError') }}
      </h1>
      <p>{{ error }}</p>
      <p class="mt-4">
        {{ t('auth.callback.redirectingToLogin') }}
      </p>
    </div>
  </div>
</template>

<script setup lang="ts">
const { $auth } = useNuxtApp()
const error = ref(null)
const loading = ref(true)

definePageMeta({
  layout: 'anonymous',
})

const { t, locale } = useI18n()

// Before the await: the composable needs the component's setup context, which an await gives up.
const { defaultBranding } = useDefaultBranding()
useApplyBranding(defaultBranding)

try {
  const user = await $auth.signinRedirectCallback()
  // Keycloak just set its SSO cookie on this top-level login, so the probe in
  // middleware/auth.global.ts has nothing to find out. Probing anyway would
  // loop back to login wherever the hidden iframe cannot see that cookie
  // (Keycloak on another site with third-party cookies blocked).
  markSsoSessionChecked(user.profile.sub)
  navigateTo('/')
}
catch (err) {
  error.value = err.message || t('auth.callback.genericError')
  // A failed exchange (e.g. mismatching_state) leaves the consumed/orphaned state behind; clear it
  // so the retry starts from a clean store instead of tripping over the same stale entry.
  await $auth.clearStaleState()
  setTimeout(() => {
    navigateTo(`/${locale.value}/auth/login`)
  }, 3000)
}
finally {
  loading.value = false
}
</script>
