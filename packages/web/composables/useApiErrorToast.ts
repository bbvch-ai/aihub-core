// One toast for a failed save or delete: the caller names the action that failed, the API says why.
// The SDK call must spread CALLER_SHOWS_ERRORS, otherwise app.vue's global handler adds a second toast.
// A tenant that is no longer accessible redirects to tenant selection, as the global handler does.
export const useApiErrorToast = () => {
  const toast = useToast()
  const { t, te } = useI18n()
  const localePath = useLocalePath()

  const showApiError = async (summary: string, error: unknown): Promise<void> => {
    if (isTenantAccessLost(apiErrorStatusOf(error), apiErrorDetailOf(error))) {
      await navigateTo(localePath('/select-tenant'), { replace: true })
      return
    }
    toast.add({ severity: 'error', summary, detail: apiErrorToastDetailOf(error, { t, te }), life: 10_000 })
  }

  return { showApiError }
}
