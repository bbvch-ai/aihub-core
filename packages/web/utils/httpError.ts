import type { NuxtError } from '#app'

// Structural supertype of the app's vue-i18n instance (`useNuxtApp().$i18n`): callers pass it in, so these helpers
// need no Nuxt app instance.
type Translator = {
  t: (key: string) => string
  te: (key: string) => boolean
}

// An ofetch FetchError carries the HTTP status; anything else (a network failure, the HTML guard's 2xx) reports 500.
export function httpStatusOf(error: unknown): number {
  const status = (error as { status?: unknown } | null)?.status
  return typeof status === 'number' && status >= 400 ? status : 500
}

// A route middleware that refuses a page hands this to abortNavigation(): fatal, so error.vue replaces the whole app.
export function httpErrorFor(statusCode: number, i18n: Translator): NuxtError {
  const key = `http_error.code.${statusCode}`
  return createError({
    statusCode,
    statusMessage: i18n.t(i18n.te(key) ? key : 'http_error.code.500'),
    fatal: true,
  })
}
