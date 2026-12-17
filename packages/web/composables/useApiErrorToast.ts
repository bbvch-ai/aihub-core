// One toast for a failed save or delete: the caller names the action that failed, the API says why.
// The SDK call must spread CALLER_SHOWS_ERRORS, otherwise app.vue's global handler adds a second toast.
// A tenant that is no longer accessible redirects to tenant selection, as the global handler does.
export const useApiErrorToast = () => {
  const toast = useToast()
  const { t, te } = useI18n()
  const localePath = useLocalePath()

  const reasonOf = (error: unknown): string[] => {
    const detail = apiErrorDetailOf(error)
    const messages = apiErrorMessages(detail)
    if (messages.length) {
      return isConfigAccessRefusal(detail) ? [...messages, t('http_error.access_refused_hint')] : messages
    }
    const status = apiErrorStatusOf(error)
    const statusKey = `http_error.code.${status}`
    return [status && te(statusKey) ? t(statusKey) : t('http_error.unknown')]
  }

  const showApiError = async (summary: string, error: unknown): Promise<void> => {
    if (isTenantAccessLost(apiErrorStatusOf(error), apiErrorDetailOf(error))) {
      await navigateTo(localePath('/select-tenant'), { replace: true })
      return
    }
    toast.add({ severity: 'error', summary, detail: reasonOf(error).join('\n'), life: 10_000 })
  }

  return { showApiError }
}
